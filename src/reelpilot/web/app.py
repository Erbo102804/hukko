"""HTTP API + static pages for the Hukko web cabinet."""
from __future__ import annotations

import hashlib
import html
import json
import logging
import shutil
import re
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from reelpilot.engine.styles import STYLES
from reelpilot.engine.hook import HookPicker
from reelpilot.engine.pipeline import ALLOWED_SUFFIXES
from reelpilot.engine.transcribe import Transcriber

from . import auth, billing, social
from .config import Settings
from .db import Database
from .jobs import Worker
from .publisher import Publisher
from .trends import REGIONS, Trends
from .viral import NICHES, REGIONS as VIRAL_REGIONS, ViralError, YouTubeTrends
from . import billing_routes, profile_routes, storyboard, strategy_routes, twofa, upload_routes
from .tokens import TokenBox
from .platforms import Platform, Tokens

STATIC = Path(__file__).parent / "static"
COOKIE = "rp_session"
LANGS = {"ru", "en", "uk", "kk", "ky", "uz", "es", "de", "fr", "tr"}
CHUNK = 1024 * 1024
report_log = logging.getLogger("hukko.client")
MAX_PARTS = 10


class Credentials(BaseModel):
    email: str
    password: str
    birth_date: str | None = None   # sign-up only
    code: str | None = None         # sign-in with two-factor on


def _hints(raw: str) -> list[str]:
    """Stock queries from the storyboard: ';'-separated, short, plain words only."""
    out = []
    for part in raw.split(";"):
        q = re.sub(r"[^\w \-]", "", part).strip()[:60]
        if q and q not in out:
            out.append(q)
    return out[:8]


class RateLimiter:
    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self._hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str) -> None:
        now, q = time.time(), self._hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            raise HTTPException(429, "Слишком много попыток, подождите минуту")
        q.append(now)


def _display_name(name: str | None) -> str:
    stem = Path(name or "video").name
    return re.sub(r"[^\w.\- ()]+", "_", stem)[:120] or "video"


class ReEdit(BaseModel):
    edit_style: str = ""      # empty = keep the style the reel was made with


def job_view(job: dict, posts: list[dict] = ()) -> dict:
    result = json.loads(job["result"]) if job["result"] else None
    if result:
        result.pop("output", None)  # never leak server paths
    return {
        "id": job["id"], "status": job["status"], "stage": job["stage"],
        "edit_style": job["edit_style"], "style_name": STYLES[job["edit_style"]].name,
        "source_name": job["source_name"], "error": job["error"],
        "created_at": job["created_at"], "result": result,
        "posts": [social.post_view(p) for p in posts],
    }


def create_app(settings: Settings, transcriber: Transcriber,
               hook_picker: HookPicker | None = None, start_worker: bool = True,
               platforms: list[Platform] = (),
               director=None, viral: YouTubeTrends | None = None, coach=None,
               strategist=None, stock=None, storyboarder=None, auditor=None, reviewer=None, moderator=None) -> FastAPI:
    db = Database(settings.data_dir / "reelpilot.db")
    worker = Worker(db, transcriber, hook_picker, director, stock, reviewer, moderator)
    box = TokenBox(settings.secret_key)
    by_key = {p.key: p for p in platforms}
    publisher = Publisher(db, box, by_key, settings.secret_key)
    uploads = settings.data_dir / "uploads"
    auth_limit = RateLimiter(per_minute=10)
    app = FastAPI(title="Hukko", docs_url=None, redoc_url=None)
    app.state.db, app.state.worker, app.state.publisher = db, worker, publisher

    if start_worker:
        @app.on_event("startup")
        def _start() -> None:
            worker.start()
            publisher.start()

    def current_user(request: Request) -> dict:
        uid = auth.read_session(settings.secret_key, request.cookies.get(COOKIE))
        user = db.user(uid) if uid else None
        if user is None:
            raise HTTPException(401, "Нужно войти")
        return user

    def set_session(resp: Response, user_id: int) -> None:
        resp.set_cookie(COOKIE, auth.make_session(settings.secret_key, user_id),
                        max_age=auth.SESSION_DAYS * 86400, httponly=True,
                        samesite="lax", secure=settings.secure_cookies)

    def me_view(user: dict) -> dict:
        return {"email": user["email"], **billing.usage(db, user),
                **upgrade_options()}

    def upgrade_options() -> dict:
        """Which paid plans and billing periods can be bought right now."""
        if not settings.paddle_client_token:
            return {"can_upgrade": [], "periods": {}}
        plans = sorted({k.split("_")[0] for k in settings.plan_prices})
        return {"can_upgrade": plans,
                "periods": {p: [per for per in billing.PERIODS if billing.price_key(p, per) in settings.plan_prices]
                            for p in plans}}

    trends = Trends()

    @app.get("/api/trends")
    def regional_trends(region: str = "US", user: dict = Depends(current_user)):
        if region not in REGIONS:
            raise HTTPException(400, "Неизвестная страна")
        try:
            return trends.get(region)
        except RuntimeError as exc:
            raise HTTPException(503, str(exc)) from exc

    @app.get("/api/viral/options")
    def viral_options(user: dict = Depends(current_user)):
        return {"available": viral is not None, "ai": coach is not None,
                "niches": [{"id": k, "name": v[0]} for k, v in NICHES.items()],
                "regions": list(VIRAL_REGIONS)}

    @app.get("/api/viral")
    def viral_clips(niche: str = "business", region: str = "KZ", q: str = "",
                    user: dict = Depends(current_user)):
        if viral is None:
            raise HTTPException(404, "Анализ трендов ещё не настроен на сервере")
        try:
            topic = q.strip() or (NICHES[niche][0] if niche in NICHES else "")
            analyze = (lambda clips, lang: coach(clips, lang, topic)) if coach else None
            return viral.get(niche, region, q, analyze=analyze)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except ViralError as exc:
            raise HTTPException(503, str(exc)) from exc

    # --- pages ---
    def render_page(name: str) -> HTMLResponse:
        """Serve a page with ?v=<content hash> on its scripts and styles, so a new release is never
        stuck behind a browser's cached copy of an old file."""
        def versioned(m: re.Match) -> str:
            path = STATIC / m.group(2)
            digest = hashlib.sha1(path.read_bytes()).hexdigest()[:10] if path.is_file() else "0"
            return f'{m.group(1)}/static/{m.group(2)}?v={digest}"'
        text = (STATIC / name).read_text()
        return HTMLResponse(re.sub(r'((?:src|href)=")/static/([\w./-]+\.(?:js|css))"', versioned, text))

    @app.get("/", include_in_schema=False)
    def landing():
        return render_page("index.html")

    @app.get("/app", include_in_schema=False)
    def cabinet():
        return render_page("app.html")

    contact = settings.support_email or "support@" + (urlsplit(settings.public_url).hostname or "localhost")
    legal_values = {"OPERATOR": settings.operator_name, "EMAIL": contact,
                    "SITE": settings.public_url.rstrip("/"), "UPDATED": "25 ноября 2026"}

    def legal_page(page: str):
        def view():
            text = (STATIC / "legal" / f"{page}.html").read_text()
            for key, value in legal_values.items():
                text = text.replace("{{" + key + "}}", html.escape(value))
            return HTMLResponse(text)
        return view

    for page in ("privacy", "terms", "data-deletion", "refund"):
        app.add_api_route(f"/{page}", legal_page(page), methods=["GET"], include_in_schema=False)

    @app.post("/api/client-report", include_in_schema=False)
    async def client_report(request: Request):
        """Diagnostics from the upload page (file count/types, browser): no names, no contents."""
        raw = (await request.body())[:8000]
        try:
            data = json.loads(raw)
        except ValueError:
            return {"ok": False}
        if isinstance(data, dict):
            report_log.info("client report: %s", json.dumps(data, ensure_ascii=False)[:2000])
        return {"ok": True}

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return FileResponse(STATIC / "favicon.ico", media_type="image/x-icon")

    @app.get("/health")
    def health():
        return {"ok": True}

    # --- auth ---
    @app.post("/api/signup")
    def signup(creds: Credentials, request: Request, response: Response):
        auth_limit.check(request.client.host if request.client else "?")
        try:
            email = auth.normalize_email(creds.email)
            password = auth.check_password(creds.password)
            born = auth.check_birth_date(creds.birth_date)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        if db.user_by_email(email):
            raise HTTPException(409, "Такой email уже зарегистрирован")
        uid = db.create_user(email, auth.hash_password(password), born)
        set_session(response, uid)
        return me_view(db.user(uid))

    @app.post("/api/login")
    def login(creds: Credentials, request: Request, response: Response):
        auth_limit.check(request.client.host if request.client else "?")
        try:
            email = auth.normalize_email(creds.email)
        except ValueError:
            raise HTTPException(401, "Неверный email или пароль")
        user = db.user_by_email(email)
        if not user or not auth.verify_password(creds.password, user["pw_hash"]):
            raise HTTPException(401, "Неверный email или пароль")
        twofa.check_login(db, box, user, creds.code)
        set_session(response, user["id"])
        return me_view(user)

    @app.post("/api/logout")
    def logout(response: Response):
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.delete("/api/me")
    def delete_me(response: Response, user: dict = Depends(current_user)):
        for acc in db.query("SELECT platform, access_token, refresh_token, expires_at FROM accounts"
                            " WHERE user_id = ?", (user["id"],)):
            platform = by_key.get(acc["platform"])
            if platform is not None:
                try:
                    platform.revoke(Tokens(box.open(acc["access_token"]), box.open(acc["refresh_token"]),
                                           acc["expires_at"] or 0))
                except Exception:  # never block deletion on a third-party API
                    pass
        shutil.rmtree(uploads / str(user["id"]), ignore_errors=True)
        db.delete_user(user["id"])
        db.log_event(None, "user_deleted", {})
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/me")
    def me(user: dict = Depends(current_user)):
        return me_view(user)

    # --- videos ---
    @app.post("/api/videos", status_code=201)
    def upload(file: UploadFile | None = File(None), files: list[UploadFile] | None = File(None),
               language: str = Form(""), edit_style: str = Form("classic"),
               broll: bool = Form(True), broll_hints: str = Form(""), upload_list: str = Form("", alias="uploads"),
               user: dict = Depends(current_user)):
        """One file, or several clips (`files`, in order) that are joined into one reel.

        Big phone videos come as `uploads`: ids of files already sent in pieces (upload_routes).
        """
        try:
            upload_ids = [str(x) for x in json.loads(upload_list)] if upload_list.strip() else []
        except ValueError:
            raise HTTPException(400, "Неверный список загрузок") from None
        incoming = [f for f in (files or []) if f.filename] or ([file] if file and file.filename else [])
        if not incoming and not upload_ids:
            raise HTTPException(400, "Выберите видеофайл")
        if max(len(incoming), len(upload_ids)) > MAX_PARTS:
            raise HTTPException(400, f"Можно загрузить до {MAX_PARTS} файлов за раз")
        if billing.usage(db, user)["left"] <= 0:
            raise HTTPException(402, "Лимит видео на этот месяц исчерпан — повысьте тариф")
        if edit_style not in STYLES:
            raise HTTPException(400, "Выберите один из доступных стилей монтажа")
        pieces = upload_routes.claim(uploads, user["id"], upload_ids) if upload_ids else []
        filenames = [name for _p, name in pieces] or [f.filename or "" for f in incoming]
        suffixes = [Path(n).suffix.lower() for n in filenames]
        if any(s not in ALLOWED_SUFFIXES for s in suffixes):
            raise HTTPException(400, f"Формат не поддерживается. Можно: {', '.join(sorted(ALLOWED_SUFFIXES))}")
        lang = language.strip().lower() or None
        if lang is not None and lang not in LANGS:
            raise HTTPException(400, "Неизвестный язык")

        job_id = uuid.uuid4().hex
        folder = uploads / str(user["id"]) / job_id  # server-chosen path, no user input
        folder.mkdir(parents=True)
        limit, size = settings.max_upload_mb * CHUNK, 0   # the limit covers all clips together
        saved: list[Path] = []
        count = len(filenames)
        for n, suffix in enumerate(suffixes):
            target = folder / (f"source{suffix}" if count == 1 else f"part_{n:02d}{suffix}")
            if pieces:
                size += pieces[n][0].stat().st_size
                if size > limit:
                    shutil.rmtree(folder, ignore_errors=True)
                    raise HTTPException(413, f"Файлы больше {settings.max_upload_mb} МБ вместе")
                shutil.move(str(pieces[n][0]), target)
            else:
                with target.open("wb") as out:
                    while chunk := incoming[n].file.read(CHUNK):
                        size += len(chunk)
                        if size > limit:
                            out.close()
                            shutil.rmtree(folder, ignore_errors=True)
                            raise HTTPException(413, f"Файлы больше {settings.max_upload_mb} МБ вместе")
                        out.write(chunk)
            saved.append(target)
        if upload_ids:
            upload_routes.release(uploads, user["id"], upload_ids)

        names = [_display_name(n) for n in filenames]
        source_name = names[0] if len(names) == 1 else f"{len(names)} файла: " + ", ".join(names)
        db.create_job({"id": job_id, "user_id": user["id"], "source_name": source_name[:200],
                       "input_path": str(saved[0] if len(saved) == 1 else folder / "source.mp4"),
                       "parts": [str(p) for p in saved] if len(saved) > 1 else [],
                       "output_path": str(folder / "reel.mp4"),
                       "language": lang, "edit_style": edit_style,
                       "broll": {"on": broll, "hints": _hints(broll_hints)}})
        worker.submit(job_id)
        return job_view(db.job(job_id))

    @app.get("/api/videos")
    def list_videos(user: dict = Depends(current_user)):
        return [job_view(j, db.posts_for_job(j["id"])) for j in db.jobs_for(user["id"])]

    def own_job(job_id: str, user: dict) -> dict:
        job = db.job(job_id, user["id"]) if re.fullmatch(r"[0-9a-f]{32}", job_id) else None
        if job is None:
            raise HTTPException(404, "Видео не найдено")
        return job

    @app.get("/api/videos/{job_id}")
    def get_video(job_id: str, user: dict = Depends(current_user)):
        job = own_job(job_id, user)
        return job_view(job, db.posts_for_job(job["id"]))

    @app.post("/api/videos/{job_id}/reedit")
    def reedit(job_id: str, body: ReEdit, user: dict = Depends(current_user)):
        """Edit the same upload again with the current editor (optionally another style).

        Free: it is the same video, so it does not use the plan's monthly quota.
        """
        job = own_job(job_id, user)
        if job["status"] in ("queued", "processing"):
            raise HTTPException(409, "Ролик ещё монтируется")
        style = body.edit_style or job["edit_style"]
        if style not in STYLES:
            raise HTTPException(400, "Выберите один из доступных стилей монтажа")
        if not Path(job["input_path"]).exists():
            raise HTTPException(410, "Исходник этого ролика уже удалён — загрузите видео заново")
        db.update_job(job_id, status="queued", stage=None, error=None, result=None, edit_style=style)
        db.log_event(user["id"], "reedit", {"job": job_id, "style": style})
        worker.submit(job_id)
        return job_view(db.job(job_id))

    @app.delete("/api/videos/{job_id}")
    def delete_video(job_id: str, user: dict = Depends(current_user)):
        """Erase the files and hide the reel. It still counts toward this month's plan."""
        job = own_job(job_id, user)
        if job["status"] in ("queued", "processing"):
            raise HTTPException(409, "Ролик ещё монтируется — удалите его, когда он будет готов")
        folder = (uploads / str(user["id"]) / job["id"]).resolve()
        if folder.parent.parent == uploads.resolve() and folder.is_dir():   # never outside uploads
            shutil.rmtree(folder, ignore_errors=True)
        db.mark_job_deleted(job["id"])
        db.log_event(user["id"], "video_deleted", {"job": job["id"]})
        return {"ok": True}

    @app.get("/api/videos/{job_id}/file")
    def video_file(job_id: str, download: bool = False, user: dict = Depends(current_user)):
        job = own_job(job_id, user)
        path = Path(job["output_path"])
        if job["status"] != "done" or not path.is_file():
            raise HTTPException(409, "Ролик ещё не готов")
        name = f"{Path(job['source_name']).stem}_reel.mp4" if download else None
        return FileResponse(path, media_type="video/mp4", filename=name)

    storyboard.register(app, storyboarder=storyboarder, stock=stock, current_user=current_user)
    strategy_routes.register(app, db=db, viral=viral, strategist=strategist, platforms=by_key,
                             publisher=publisher, current_user=current_user)
    profile_routes.register(app, db=db, viral=viral, auditor=auditor, platforms=by_key,
                            publisher=publisher, current_user=current_user)
    social.register(app, secret_key=settings.secret_key, db=db, box=box, publisher=publisher,
                    platforms=by_key, current_user=current_user, own_job=own_job)

    # --- billing ---
    @app.get("/api/styles")
    def styles():
        def asset(key: str, ext: str) -> str | None:   # a style may ship before its preview reel
            path = STATIC / "styles" / f"{key}.{ext}"
            # the file's mtime in the URL: a re-rendered preview gets a new address, so the CDN can't serve a stale copy
            return f"/static/styles/{key}.{ext}?v={int(path.stat().st_mtime)}" if path.is_file() else None
        out = [{"id": key, "name": st.name, "tagline": st.tagline,
                "video": asset(key, "mp4"), "poster": asset(key, "webp")}
               for key, st in STYLES.items()]
        return sorted(out, key=lambda s: s["video"] is None)    # reels with a preview come first

    @app.get("/api/plans")
    def plans():
        return [{**vars(p), "year_discount": billing.year_discount(p)} for p in billing.PLANS.values()]

    billing_routes.register(app, db=db, settings=settings, current_user=current_user)
    twofa.register(app, db=db, box=box, current_user=current_user, limiter=auth_limit)
    upload_routes.register(app, root=uploads, max_mb=settings.max_upload_mb, current_user=current_user)

    @app.middleware("http")
    async def revalidate_code(request: Request, call_next):
        """Scripts and styles change with every release: make browsers re-check them (cheap 304)."""
        response = await call_next(request)
        if request.url.path.startswith("/static/") and request.url.path.endswith((".js", ".css")):
            response.headers["Cache-Control"] = "no-cache"
        return response

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
