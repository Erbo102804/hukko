"""Resumable uploads in pieces (Cloudflare's free plan rejects request bodies over 100 MB).

POST /api/uploads {name, size} opens a file, PUT /api/uploads/<id>?offset=N appends a piece,
and POST /api/videos takes the finished ids in `uploads` instead of the files themselves.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path

from django.conf import settings
from rest_framework import serializers, status
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.parsers import BaseParser
from rest_framework.response import Response
from rest_framework.views import APIView

from reelpilot.engine.pipeline import ALLOWED_SUFFIXES

PIECE = 4 * 1024 * 1024           # small: a dropped connection costs little, proxies never balk
STALE = 24 * 3600                 # unfinished uploads are cleaned up after a day
ID_RE = re.compile(r"^[0-9a-f]{32}$")


class PieceTooLarge(APIException):
    status_code = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE


class RawParser(BaseParser):
    media_type = "*/*"

    def parse(self, stream, media_type=None, parser_context=None):
        return stream.read(PIECE + 1) if stream else b""


def incoming_dir(user_id: int) -> Path:
    return settings.MEDIA_ROOT / str(user_id) / "incoming"     # server-chosen path, no user input


def _meta(folder: Path, upload_id: str) -> dict:
    path = folder / f"{upload_id}.json"
    if not ID_RE.match(upload_id) or not path.is_file():
        raise NotFound("Загрузка не найдена — начните заново")
    return json.loads(path.read_text())


def claim(user_id: int, ids: list[str]) -> list[tuple[Path, str]]:
    """Finished uploads of this user, in order: (data file, original name)."""
    folder = incoming_dir(user_id)
    out = []
    for upload_id in ids:
        meta = _meta(folder, upload_id)
        data = folder / f"{upload_id}.part"
        if not data.is_file() or data.stat().st_size != meta["size"]:
            raise ValidationError({"detail": f"Файл «{meta['name']}» загрузился не до конца — попробуйте ещё раз"})
        out.append((data, meta["name"]))
    return out


def release(user_id: int, ids: list[str]) -> None:
    folder = incoming_dir(user_id)
    for upload_id in ids:
        if ID_RE.match(upload_id):
            (folder / f"{upload_id}.json").unlink(missing_ok=True)
            (folder / f"{upload_id}.part").unlink(missing_ok=True)


class StartSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=500)
    size = serializers.IntegerField(min_value=1)


class UploadStartView(APIView):
    def post(self, request):
        form = StartSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        name, size = form.validated_data["name"], form.validated_data["size"]
        suffix = Path(name).suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            raise ValidationError({"detail": f"Формат не поддерживается. Можно: {', '.join(sorted(ALLOWED_SUFFIXES))}"})
        if size > settings.MAX_UPLOAD_MB * 1024 * 1024:
            raise PieceTooLarge(f"Файл больше {settings.MAX_UPLOAD_MB} МБ")
        folder = incoming_dir(request.user.pk)
        folder.mkdir(parents=True, exist_ok=True)
        now = time.time()
        for old in folder.glob("*.*"):
            if now - old.stat().st_mtime > STALE:
                old.unlink(missing_ok=True)
        upload_id = uuid.uuid4().hex
        (folder / f"{upload_id}.json").write_text(json.dumps(
            {"name": Path(name).name[:200], "size": size, "suffix": suffix}, ensure_ascii=False))
        (folder / f"{upload_id}.part").touch()
        return Response({"id": upload_id, "piece": PIECE}, status=status.HTTP_201_CREATED)


class UploadPieceView(APIView):
    parser_classes = [RawParser]

    def put(self, request, upload_id: str):
        folder = incoming_dir(request.user.pk)
        meta = _meta(folder, upload_id)
        data = folder / f"{upload_id}.part"
        have = data.stat().st_size
        try:
            offset = int(request.query_params.get("offset", "-1"))
        except ValueError:
            offset = -1
        if offset != have:                      # lets the browser resume from where the server is
            return Response({"detail": "Продолжите с другого места", "offset": have}, status=status.HTTP_409_CONFLICT)
        chunk = request.data if isinstance(request.data, bytes) else b""
        if len(chunk) > PIECE or have + len(chunk) > meta["size"]:
            raise PieceTooLarge("Слишком большой кусок файла")
        with data.open("ab") as out:
            out.write(chunk)
        done = have + len(chunk)
        return Response({"offset": done, "done": done == meta["size"]})
