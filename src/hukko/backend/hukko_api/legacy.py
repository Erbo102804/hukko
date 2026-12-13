"""The marketing landing, legal pages and their assets, served from the existing site's files.

Next.js proxies "/", "/privacy", "/terms", "/refund", "/data-deletion" and "/static/*" here,
so the landing and legal texts stay one copy for both sites.
"""
from __future__ import annotations

import hashlib
import html
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.http import Http404, HttpResponse
from django.views.static import serve

STATIC = settings.SRC / "reelpilot" / "web" / "static"
LEGAL = ("privacy", "terms", "data-deletion", "refund")
ASSET_RE = re.compile(r'((?:src|href)=")/static/([\w./-]+\.(?:js|css))"')


def _versioned(text: str) -> str:
    """?v=<content hash> on scripts and styles, so a release is never stuck behind a cached copy."""
    def repl(m: re.Match) -> str:
        path = STATIC / m.group(2)
        digest = hashlib.sha1(path.read_bytes()).hexdigest()[:10] if path.is_file() else "0"
        return f'{m.group(1)}/static/{m.group(2)}?v={digest}"'
    return ASSET_RE.sub(repl, text)


def landing(request):
    return HttpResponse(_versioned((STATIC / "index.html").read_text()))


def legal(request, page: str):
    if page not in LEGAL:
        raise Http404
    host = urlsplit(settings.PUBLIC_URL).hostname or "localhost"
    values = {"OPERATOR": os.environ.get("OPERATOR_NAME", "Hukko"),
              "EMAIL": os.environ.get("SUPPORT_EMAIL") or f"support@{host}",
              "SITE": settings.PUBLIC_URL.rstrip("/"), "UPDATED": "25 ноября 2026"}
    text = (STATIC / "legal" / f"{page}.html").read_text()
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", html.escape(value))
    return HttpResponse(text)


def asset(request, path: str):
    response = serve(request, path, document_root=STATIC)
    if path.endswith((".js", ".css")):
        response["Cache-Control"] = "no-cache"      # cheap 304s, never a stale script after a release
    return response


def style_asset(key: str, ext: str) -> str | None:
    """Preview reel / poster of an editing style, with its mtime in the URL (fresh after a re-render)."""
    path: Path = STATIC / "styles" / f"{key}.{ext}"
    return f"/static/styles/{key}.{ext}?v={int(path.stat().st_mtime)}" if path.is_file() else None
