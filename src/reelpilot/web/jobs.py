"""Background worker: runs the editing engine one video at a time."""
from __future__ import annotations

import json
import logging
import queue
import threading
from pathlib import Path

from reelpilot.engine.clips import join_clips
from reelpilot.engine.director import Director
from reelpilot.engine.hook import HookPicker
from reelpilot.engine.styles import STYLES
from reelpilot.engine.pipeline import edit_video
from reelpilot.engine.transcribe import Transcriber

from .db import Database
from .moderation import REFUSAL

log = logging.getLogger("reelpilot.jobs")


class QueueWorker:
    """One background thread draining a queue of ids; unfinished ids resume on restart."""

    name = "worker"

    def __init__(self) -> None:
        self._queue: queue.Queue[str] = queue.Queue()

    def pending(self) -> list[str]:
        return []

    def start(self) -> None:
        for item in self.pending():
            self._queue.put(item)
        threading.Thread(target=self._loop, name=f"reelpilot-{self.name}", daemon=True).start()

    def submit(self, item_id: str) -> None:
        self._queue.put(item_id)

    def _loop(self) -> None:
        while True:
            self.process(self._queue.get())

    def process(self, item_id: str) -> None:
        raise NotImplementedError


class Worker(QueueWorker):
    name = "editor"

    def __init__(self, db: Database, transcriber: Transcriber,
                 hook_picker: HookPicker | None = None, director: Director | None = None,
                 stock=None, reviewer=None, moderator=None) -> None:
        super().__init__()
        self.reviewer = reviewer  # web.review.ClaudeReviewer or None
        self.moderator = moderator  # web.moderation.ClaudeModerator or None
        self.db = db
        self.transcriber = transcriber
        self.hook_picker = hook_picker
        self.director = director
        self.stock = stock        # web.stock.Pexels or None

    def pending(self) -> list[str]:
        return [j["id"] for j in self.db.jobs_with_status("queued", "processing")]

    def allowed(self, job: dict, parts: list[Path]) -> bool:
        """Refuse 18+ uploads before editing; their source files are erased."""
        sources = parts or [Path(job["input_path"])]
        if self.moderator is None or not all(p.exists() for p in sources):
            return True
        self.db.update_job(job["id"], stage="Проверяю видео…")
        try:
            reason = self.moderator(sources)
        except Exception:  # the check must not take the service down; log and let it through
            log.warning("moderation of job %s failed", job["id"], exc_info=True)
            return True
        if reason is None:
            return True
        for p in sources:
            p.unlink(missing_ok=True)
        self.db.update_job(job["id"], status="failed", stage=None, error=REFUSAL)
        self.db.log_event(job["user_id"], "upload_refused_adult", {"job": job["id"], "reason": reason})
        return False

    def process(self, job_id: str) -> None:
        job = self.db.job(job_id)
        if job is None or job["status"] == "done":
            return
        self.db.update_job(job_id, status="processing", stage="Начинаю…", error=None)
        parts = [Path(p) for p in json.loads(job.get("parts") or "[]")]
        if not self.allowed(job, parts):
            return
        try:
            if parts and not Path(job["input_path"]).exists():
                join_clips(parts, Path(job["input_path"]), log=lambda m: self.db.update_job(job_id, stage=m))
            broll = json.loads(job.get("broll") or "{}")
            use_stock = self.stock is not None and broll.get("on", True)
            result = edit_video(
                Path(job["input_path"]),
                Path(job["output_path"]),
                STYLES[job["edit_style"]].options(job["language"]),
                transcriber=self.transcriber,
                hook_picker=self.hook_picker,
                log=lambda m: self.db.update_job(job_id, stage=m),
                director=self.director,
                stock=self.stock.for_edit() if use_stock else None,
                broll_hints=broll.get("hints", []) if use_stock else [],
            )
        except Exception as exc:  # report any failure to the user instead of crashing the worker
            log.exception("job %s failed", job_id)
            self.db.update_job(job_id, status="failed", stage=None, error=str(exc)[:500])
            return
        data = result.to_json()
        if self.reviewer is not None:
            self.db.update_job(job_id, stage="Проверяю готовый ролик…")
            try:
                data["review"] = self.reviewer(Path(job["output_path"]), data)
            except Exception:  # the check is advice, the reel is already done
                log.warning("review of job %s failed", job_id, exc_info=True)
        self.db.update_job(job_id, status="done", stage=None, result=json.dumps(data, ensure_ascii=False))
