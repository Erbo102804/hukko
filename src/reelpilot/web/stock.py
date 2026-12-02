"""Free stock footage for cutaways and storyboard previews: Pixabay or Pexels.

Both are free for commercial use and ask apps to credit them next to search results, which
the cabinet does. Searches are cached for 24 hours (Pixabay's API terms), downloads are
cached by video id and limited in size. Clips are cropped to 9:16 at render time, so a
horizontal 4K clip still gives a sharp vertical cutaway.
"""
from __future__ import annotations

import re
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

MAX_BYTES = 120 * 1024 * 1024
CACHE_LIMIT = 3 * 1024 ** 3
SEARCH_TTL = 24 * 3600
CHROMA_LIMIT = .06          # a cutaway with more flat key-green/blue than this is a green-screen plate


class StockError(Exception):
    pass


STOP = {"a", "an", "the", "of", "on", "in", "at", "with", "and", "to", "for", "by"}


def relevance(query: str, tags: list[str]) -> float:
    """Share of the query's words found in the clip's tags (prefix match: 'counting' ~ 'count')."""
    words = [w for w in re.findall(r"[a-z]+", query.lower()) if w not in STOP]
    if not words:
        return 0.0
    tag_words = set(re.findall(r"[a-z]+", " ".join(tags).lower()))
    hit = sum(any(t.startswith(w[:5]) or w.startswith(t[:5]) for t in tag_words if len(t) >= 3) for w in words)
    return hit / len(words)


# Stock that looks cheap in a reel: chroma-key plates, mock-ups, templates, cut-outs on flat colour
JUNK = re.compile(r"green\s*screen|greenscreen|chroma|blue\s*screen|mock\s*-?up|template|isolated|"
                  r"alpha\s*channel|transparent|cut\s*out|placeholder", re.I)


def junk(video: dict) -> bool:
    return bool(JUNK.search(" ".join(video.get("tags", [])) + " " + str(video.get("url", ""))))


def chroma_share(path: Path, samples: int = 3) -> float:
    """Largest share of a sampled frame that is flat chroma-key green or blue (0..1).
    Catches green-screen plates whose tags never say so (a phone with a green screen)."""
    import subprocess

    import numpy as np

    worst = 0.0
    for k in range(samples):
        proc = subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", str(.5 + k * 1.5), "-i", str(path), "-frames:v", "1",
             "-vf", "scale=96:96", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
        if len(proc.stdout) != 96 * 96 * 3:
            continue
        px = np.frombuffer(proc.stdout, np.uint8).reshape(-1, 3).astype(int)
        r, g, b = px[:, 0], px[:, 1], px[:, 2]
        # key colours are far more saturated than grass or sky: (0, 255, 0)-ish, (0, 70, 255)-ish
        green = (g > 170) & (r < 110) & (b < 110) & (g - np.maximum(r, b) > 100)
        blue = (b > 170) & (r < 90) & (g < 140) & (b - np.maximum(r, g) > 90)
        worst = max(worst, float(green.mean()), float(blue.mean()))
    return worst


def relevant(videos: list[dict], query: str, need: float = .5) -> list[dict]:
    """Keep clips that match at least half the query, best match first (popularity breaks ties).
    Green-screen plates, mock-ups and other junk never make it into a reel."""
    videos = [v for v in videos if not junk(v)]
    scored = [(relevance(query, v.get("tags", [])), i, v) for i, v in enumerate(videos)]
    return [v for score, _i, v in sorted(scored, key=lambda x: (-x[0], x[1])) if score >= need]


def best_file(video: dict, height: int = 1920) -> dict | None:
    """Vertical: the one closest to full HD. Horizontal: tall enough that a 9:16 crop stays sharp."""
    files = [f for f in video["files"] if f.get("width") and f.get("height") and f.get("link")
             and (f.get("size") or 0) <= MAX_BYTES]
    if not files:
        return None
    vertical = [f for f in files if f["height"] >= f["width"]]
    if vertical:
        fitting = [f for f in vertical if f["height"] <= height * 1.15]
        return max(fitting, key=lambda f: f["height"]) if fitting else min(vertical, key=lambda f: f["height"])
    sharp = [f for f in files if f["height"] >= height]        # 4K: crop is ~1215x2160
    return min(sharp, key=lambda f: f["height"]) if sharp else max(files, key=lambda f: f["height"])


def smallest_file(video: dict) -> dict | None:
    files = [f for f in video["files"] if f.get("link")]
    return min(files, key=lambda f: f.get("height") or 9999) if files else None


class Stock:
    """Search, preview and download; providers only describe their API."""

    name = "stock"
    site = ""
    hosts: tuple[str, ...] = ()

    def __init__(self, api_key: str, cache_dir: Path, http: httpx.Client | None = None) -> None:
        self.api_key = api_key
        self.cache = cache_dir
        self.cache.mkdir(parents=True, exist_ok=True)
        self.http = http or httpx.Client(timeout=httpx.Timeout(20.0, read=60.0), follow_redirects=True)
        self._lock = threading.Lock()
        self._searches: dict[str, tuple[float, list[dict]]] = {}

    # --- provider hooks ---
    def _request(self, query: str, per_page: int) -> httpx.Response:
        raise NotImplementedError

    def _normalize(self, item: dict) -> dict:
        raise NotImplementedError

    # --- shared ---
    def _trusted(self, url: str) -> bool:
        parts = urlsplit(url)
        host = parts.hostname or ""
        return parts.scheme == "https" and any(host == h or host.endswith("." + h) for h in self.hosts)

    def search(self, query: str, per_page: int = 10) -> list[dict]:
        query = " ".join(query.split())[:80]
        if not query:
            return []
        key = f"{query.lower()}|{per_page}"
        saved = self._searches.get(key)
        if saved and time.time() - saved[0] < SEARCH_TTL:
            return saved[1]
        try:
            resp = self._request(query, per_page)
        except httpx.HTTPError as exc:
            raise StockError(f"{self.site} не отвечает") from exc
        if resp.status_code == 429:
            raise StockError(f"Лимит {self.site} исчерпан, попробуйте через минуту")
        if resp.status_code >= 400:
            raise StockError(f"{self.site} ответил {resp.status_code}")
        videos = []
        for item in resp.json().get("hits" if self.name == "pixabay" else "videos", []):
            v = self._normalize(item)
            v["files"] = [f for f in v["files"] if self._trusted(f.get("link", ""))]
            if v["files"]:
                videos.append(v)
        self._searches[key] = (time.time(), videos)
        return videos

    def previews(self, query: str, n: int = 3) -> list[dict]:
        """Light cards for the storyboard: poster, small mp4, author credit."""
        out = []
        for v in relevant(self.search(query), query):
            small = smallest_file(v)
            if small:
                out.append({"id": v["id"], "image": v["image"], "video": small["link"], "seconds": v["duration"],
                            "author": v["author"], "url": v["url"], "site": self.site})
            if len(out) == n:
                break
        return out

    def download(self, video: dict) -> Path:
        f = best_file(video)
        if f is None:
            raise StockError("У ролика нет подходящей версии")
        target = self.cache / f"{self.name}_{int(video['id'])}_{f['height']}.mp4"
        if target.is_file():
            return target
        part = target.with_suffix(".part")
        size = 0
        with self.http.stream("GET", f["link"]) as resp:
            if resp.status_code >= 400:
                raise StockError(f"{self.site} ответил {resp.status_code}")
            with part.open("wb") as out:
                for chunk in resp.iter_bytes(1 << 20):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        out.close()
                        part.unlink(missing_ok=True)
                        raise StockError("Ролик со стока слишком большой")
                    out.write(chunk)
        part.replace(target)
        self._trim_cache()
        return target

    def _trim_cache(self) -> None:
        with self._lock:
            files = sorted(self.cache.glob("*.mp4"), key=lambda p: p.stat().st_mtime)
            total = sum(p.stat().st_size for p in files)
            while files and total > CACHE_LIMIT:
                old = files.pop(0)
                total -= old.stat().st_size
                old.unlink(missing_ok=True)

    def for_edit(self):
        """A `stock(query, seconds, folder)` callable for one edit: no clip is used twice."""
        used: set[int] = set()

        def fetch(query: str, seconds: float, folder: Path) -> Path | None:
            videos = [v for v in relevant(self.search(query), query) if v["id"] not in used and best_file(v)]
            if not videos:
                return None
            long_enough = [v for v in videos if v["duration"] >= seconds]
            for video in (long_enough or videos)[:4]:
                used.add(video["id"])
                path = self.download(video)
                if chroma_share(path) > CHROMA_LIMIT:      # a green-screen plate: try the next clip
                    continue
                clip = folder / f"broll_{len(used)}.mp4"
                shutil.copyfile(path, clip)
                return clip
            return None
        return fetch


class Pixabay(Stock):
    name, site, hosts = "pixabay", "Pixabay", ("cdn.pixabay.com",)

    def _request(self, query: str, per_page: int) -> httpx.Response:
        return self.http.get("https://pixabay.com/api/videos/", params={
            "key": self.api_key, "q": query, "video_type": "film", "safesearch": "true",
            "per_page": max(3, per_page * 2)})

    def _normalize(self, item: dict) -> dict:
        sizes = item.get("videos") or {}
        files = [{"width": s.get("width"), "height": s.get("height"), "link": s.get("url"), "size": s.get("size")}
                 for s in sizes.values() if isinstance(s, dict) and s.get("url")]
        thumb = next((s.get("thumbnail") for k in ("small", "tiny", "medium")
                      if (s := sizes.get(k)) and s.get("thumbnail")), "")
        return {"id": item["id"], "duration": item.get("duration", 0), "image": thumb,
                "url": item.get("pageURL", ""), "author": item.get("user", ""), "files": files,
                "tags": [t.strip() for t in str(item.get("tags", "")).split(",") if t.strip()]}


class Pexels(Stock):
    name, site, hosts = "pexels", "Pexels", ("pexels.com",)

    def _request(self, query: str, per_page: int) -> httpx.Response:
        return self.http.get("https://api.pexels.com/videos/search", headers={"Authorization": self.api_key},
                             params={"query": query, "orientation": "portrait", "size": "medium",
                                     "per_page": per_page})

    def _normalize(self, item: dict) -> dict:
        files = [{"width": f.get("width"), "height": f.get("height"), "link": f.get("link"), "size": None}
                 for f in item.get("video_files", []) if f.get("file_type") == "video/mp4"]
        slug = urlsplit(item.get("url", "")).path.rstrip("/").split("/")[-1]   # /video/woman-typing-laptop-123/
        return {"id": item["id"], "duration": item.get("duration", 0), "image": item.get("image", ""),
                "url": item.get("url", ""), "author": (item.get("user") or {}).get("name", ""), "files": files,
                "tags": slug.replace("-", " ").split()}
