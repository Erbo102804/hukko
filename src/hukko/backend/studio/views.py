"""Upload takes → queue a Celery editing job → poll progress → watch, re-edit or delete the reel."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.http import FileResponse
from rest_framework import status
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import log_event
from reelpilot.engine.pipeline import ALLOWED_SUFFIXES
from reelpilot.engine.styles import STYLES
from reelpilot.web.billing import PLANS, year_discount

from .models import Job
from .plans import usage
from .serializers import JobSerializer, ReEditSerializer, UploadSerializer
from .tasks import edit_job
from .uploads import claim, release

MAX_PARTS = 10
CHUNK = 1024 * 1024


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT


class QuotaExceeded(APIException):
    status_code = status.HTTP_402_PAYMENT_REQUIRED
    default_detail = "Лимит видео на этот месяц исчерпан — повысьте тариф"


class Gone(APIException):
    status_code = status.HTTP_410_GONE


class TooLarge(APIException):
    status_code = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE


def display_name(name: str | None) -> str:
    stem = Path(name or "video").name
    return re.sub(r"[^\w.\- ()]+", "_", stem)[:120] or "video"


def stock_hints(raw: str) -> list[str]:
    """Stock queries from the storyboard: ';'-separated, short, plain words only."""
    out: list[str] = []
    for part in raw.split(";"):
        q = re.sub(r"[^\w \-]", "", part).strip()[:60]
        if q and q not in out:
            out.append(q)
    return out[:8]


def queue(job: Job) -> None:
    transaction.on_commit(lambda: edit_job.delay(job.id))


def own_job(request, job_id: str) -> Job:
    job = None
    if re.fullmatch(r"[0-9a-f]{32}", job_id):
        job = Job.objects.prefetch_related("posts").filter(pk=job_id, user=request.user, deleted=False).first()
    if job is None:
        raise NotFound("Видео не найдено")
    return job


class VideoListView(APIView):
    parser_classes = [MultiPartParser, FormParser]
    throttle_scope = "upload"

    def get_throttles(self):
        return super().get_throttles() if self.request.method == "POST" else []

    def get(self, request):
        jobs = Job.objects.filter(user=request.user, deleted=False).prefetch_related("posts")[:50]
        return Response(JobSerializer(jobs, many=True).data)

    def post(self, request):
        """One file (`file`) or several clips (`files`, in order) joined into one reel."""
        form = UploadSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        opts = form.validated_data
        upload_ids = opts["uploads"]
        incoming = [f for f in request.FILES.getlist("files") if f.name] or \
                   [f for f in request.FILES.getlist("file") if f.name]
        if not incoming and not upload_ids:
            raise ValidationError({"detail": "Выберите видеофайл"})
        if max(len(incoming), len(upload_ids)) > MAX_PARTS:
            raise ValidationError({"detail": f"Можно загрузить до {MAX_PARTS} файлов за раз"})
        if usage(request.user)["left"] <= 0:
            raise QuotaExceeded()
        pieces = claim(request.user.pk, upload_ids) if upload_ids else []
        filenames = [name for _p, name in pieces] or [f.name for f in incoming]
        suffixes = [Path(n).suffix.lower() for n in filenames]
        if any(s not in ALLOWED_SUFFIXES for s in suffixes):
            raise ValidationError({"detail": f"Формат не поддерживается. Можно: {', '.join(sorted(ALLOWED_SUFFIXES))}"})
        total = sum(p.stat().st_size for p, _n in pieces) if pieces else sum(f.size for f in incoming)
        if total > settings.MAX_UPLOAD_MB * CHUNK:
            raise TooLarge(f"Файлы больше {settings.MAX_UPLOAD_MB} МБ вместе")

        job = Job(user=request.user)
        folder = settings.MEDIA_ROOT / str(request.user.pk) / job.id   # server-chosen path, no user input
        folder.mkdir(parents=True)
        saved = []
        count = len(filenames)
        for n, suffix in enumerate(suffixes):
            target = folder / (f"source{suffix}" if count == 1 else f"part_{n:02d}{suffix}")
            if pieces:
                shutil.move(str(pieces[n][0]), target)
            else:
                with target.open("wb") as out:
                    for chunk in incoming[n].chunks(CHUNK):
                        out.write(chunk)
            saved.append(target)
        if upload_ids:
            release(request.user.pk, upload_ids)
        names = [display_name(n) for n in filenames]
        job.source_name = (names[0] if len(names) == 1 else f"{len(names)} файла: " + ", ".join(names))[:200]
        job.input_path = str(saved[0] if len(saved) == 1 else folder / "source.mp4")
        job.parts = [str(p) for p in saved] if len(saved) > 1 else []
        job.output_path = str(folder / "reel.mp4")
        job.language = opts["language"] or None
        job.edit_style = opts["edit_style"]
        job.broll = {"on": opts["broll"], "hints": stock_hints(opts["broll_hints"])}
        job.save()
        queue(job)
        return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


class VideoDetailView(APIView):
    def get(self, request, job_id: str):
        return Response(JobSerializer(own_job(request, job_id)).data)

    def delete(self, request, job_id: str):
        """Erase the files and hide the reel. It still counts toward this month's plan."""
        job = own_job(request, job_id)
        if job.status in ("queued", "processing"):
            raise Conflict("Ролик ещё монтируется — удалите его, когда он будет готов")
        root = settings.MEDIA_ROOT.resolve()
        folder = (root / str(request.user.pk) / job.id).resolve()
        if folder.parent.parent == root and folder.is_dir():   # never outside the media folder
            shutil.rmtree(folder, ignore_errors=True)
        Job.objects.filter(pk=job.pk).update(deleted=True, result=None)
        log_event(request.user, "video_deleted", {"job": job.id})
        return Response({"ok": True})


class ReEditView(APIView):
    def post(self, request, job_id: str):
        """Edit the same upload again (optionally in another style). Free: no quota used."""
        job = own_job(request, job_id)
        body = ReEditSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        if job.status in ("queued", "processing"):
            raise Conflict("Ролик ещё монтируется")
        style = body.validated_data["edit_style"] or job.edit_style
        if style not in STYLES:
            raise ValidationError({"detail": "Выберите один из доступных стилей монтажа"})
        if not Path(job.input_path).exists():
            raise Gone("Исходник этого ролика уже удалён — загрузите видео заново")
        job.status, job.stage, job.error, job.result, job.edit_style = "queued", None, None, None, style
        job.save(update_fields=["status", "stage", "error", "result", "edit_style", "updated_at"])
        log_event(request.user, "reedit", {"job": job.id, "style": style})
        queue(job)
        return Response(JobSerializer(job).data)


class VideoFileView(APIView):
    def get(self, request, job_id: str):
        job = own_job(request, job_id)
        path = Path(job.output_path)
        if job.status != "done" or not path.is_file():
            raise Conflict("Ролик ещё не готов")
        download = request.query_params.get("download") in ("1", "true")
        name = f"{Path(job.source_name).stem}_reel.mp4"
        return FileResponse(path.open("rb"), content_type="video/mp4", as_attachment=download, filename=name)


class StylesView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        from hukko_api.legacy import style_asset

        out = [{"id": key, "name": st.name, "tagline": st.tagline,
                "video": style_asset(key, "mp4"), "poster": style_asset(key, "webp")} for key, st in STYLES.items()]
        return Response(sorted(out, key=lambda s: s["video"] is None))   # styles with a preview reel first


class PlansView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response([{**vars(p), "year_discount": year_discount(p)} for p in PLANS.values()])


class UsageView(APIView):
    def get(self, request):
        return Response(usage(request.user))
