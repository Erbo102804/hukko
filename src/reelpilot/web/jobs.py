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
                 hook_picker: HookPicker | None = None, director: Director | None = None) -> None:
        super().__init__()
        self.db = db
        self.transcriber = transcriber
        self.hook_picker = hook_picker
        self.director = director

    def pending(self) -> list[str]:
        return [j["id"] for j in self.db.jobs_with_status("queued", "processing")]

    def process(self, job_id: str) -> None:
        job = self.db.job(job_id)
        if job is None or job["status"] == "done":
            return
        self.db.update_job(job_id, status="processing", stage="Начинаю…", error=None)
        try:
            parts = [Path(p) for p in json.loads(job.get("parts") or "[]")]
            if parts and not Path(job["input_path"]).exists():
                join_clips(parts, Path(job["input_path"]), log=lambda m: self.db.update_job(job_id, stage=m))
            result = edit_video(
                Path(job["input_path"]),
                Path(job["output_path"]),
                STYLES[job["edit_style"]].options(job["language"]),
                transcriber=self.transcriber,
                hook_picker=self.hook_picker,
                log=lambda m: self.db.update_job(job_id, stage=m),
                director=self.director,
            )
        except Exception as exc:  # report any failure to the user instead of crashing the worker
            log.exception("job %s failed", job_id)
            self.db.update_job(job_id, status="failed", stage=None, error=str(exc)[:500])
            return
        self.db.update_job(job_id, status="done", stage=None,
                           result=json.dumps(result.to_json(), ensure_ascii=False))
