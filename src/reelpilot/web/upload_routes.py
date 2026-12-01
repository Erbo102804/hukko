"""Resumable uploads in pieces.

Proxies in front of the app (Cloudflare's free plan among them) reject request bodies over
100 MB, and phone videos are often bigger. The browser sends each file in 16 MB pieces:
POST /api/uploads opens a file, PUT /api/uploads/{id}?offset=N appends a piece, and
POST /api/videos then takes the finished upload ids instead of the files themselves.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect
from pydantic import BaseModel

from reelpilot.engine.pipeline import ALLOWED_SUFFIXES

PIECE = 4 * 1024 * 1024           # small: a dropped connection costs little, proxies never balk
STALE = 24 * 3600                 # unfinished uploads are cleaned up after a day
ID_RE = re.compile(r"^[0-9a-f]{32}$")


class UploadStart(BaseModel):
    name: str
    size: int


def incoming_dir(root: Path, user_id: int) -> Path:
    return root / str(user_id) / "incoming"     # server-chosen path, no user input


def _meta(folder: Path, upload_id: str) -> dict:
    if not ID_RE.match(upload_id):
        raise HTTPException(404, "Загрузка не найдена")
    path = folder / f"{upload_id}.json"
    if not path.is_file():
        raise HTTPException(404, "Загрузка не найдена — начните заново")
    return json.loads(path.read_text())


def claim(root: Path, user_id: int, ids: list[str]) -> list[tuple[Path, str]]:
    """Finished uploads of this user, in order: (data file, original name)."""
    folder = incoming_dir(root, user_id)
    out = []
    for upload_id in ids:
        meta = _meta(folder, upload_id)
        data = folder / f"{upload_id}.part"
        if not data.is_file() or data.stat().st_size != meta["size"]:
            raise HTTPException(400, f"Файл «{meta['name']}» загрузился не до конца — попробуйте ещё раз")
        out.append((data, meta["name"]))
    return out


def release(root: Path, user_id: int, ids: list[str]) -> None:
    folder = incoming_dir(root, user_id)
    for upload_id in ids:
        if ID_RE.match(upload_id):
            (folder / f"{upload_id}.json").unlink(missing_ok=True)
            (folder / f"{upload_id}.part").unlink(missing_ok=True)


def _sweep(folder: Path, now: float) -> None:
    for path in folder.glob("*.*"):
        if now - path.stat().st_mtime > STALE:
            path.unlink(missing_ok=True)


def register(app: FastAPI, *, root: Path, max_mb: int, current_user: Callable) -> None:

    @app.post("/api/uploads", status_code=201)
    def start(body: UploadStart, user: dict = Depends(current_user)):
        suffix = Path(body.name).suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            raise HTTPException(400, f"Формат не поддерживается. Можно: {', '.join(sorted(ALLOWED_SUFFIXES))}")
        if not 0 < body.size <= max_mb * 1024 * 1024:
            raise HTTPException(413, f"Файл больше {max_mb} МБ")
        folder = incoming_dir(root, user["id"])
        folder.mkdir(parents=True, exist_ok=True)
        _sweep(folder, time.time())
        upload_id = uuid.uuid4().hex
        (folder / f"{upload_id}.json").write_text(json.dumps(
            {"name": Path(body.name).name[:200], "size": body.size, "suffix": suffix}, ensure_ascii=False))
        (folder / f"{upload_id}.part").touch()
        return {"id": upload_id, "piece": PIECE}

    @app.put("/api/uploads/{upload_id}")
    async def piece(upload_id: str, offset: int, request: Request, user: dict = Depends(current_user)):
        folder = incoming_dir(root, user["id"])
        meta = _meta(folder, upload_id)
        data = folder / f"{upload_id}.part"
        have = data.stat().st_size
        if offset != have:                      # lets the browser resume from where the server is
            raise HTTPException(409, json.dumps({"offset": have}))
        written = 0
        with data.open("ab") as out:
            try:
                async for chunk in request.stream():
                    written += len(chunk)
                    if written > PIECE or have + written > meta["size"]:
                        out.truncate(have)
                        raise HTTPException(413, "Слишком большой кусок файла")
                    out.write(chunk)
            except ClientDisconnect:
                out.truncate(have)          # drop the half piece; the browser sends it again
                return JSONResponse({"offset": have, "done": False}, status_code=499)
        return {"offset": have + written, "done": have + written == meta["size"]}

