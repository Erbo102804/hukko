"""Celery tasks: the API only queues a job; editing runs here, one video at a time per worker."""
from __future__ import annotations

import logging
from pathlib import Path

from celery import shared_task

from accounts.models import log_event
from reelpilot.engine.clips import join_clips
from reelpilot.engine.pipeline import edit_video
from reelpilot.engine.styles import STYLES
from reelpilot.web.moderation import REFUSAL

from .engine import Toolkit, toolkit
from .models import Job

log = logging.getLogger("hukko.tasks")


def _update(job_id: str, **fields) -> None:
    Job.objects.filter(pk=job_id).update(**fields)


def allowed(job: Job, sources: list[Path], kit: Toolkit) -> bool:
    """Refuse 18+ uploads before editing; their source files are erased."""
    if kit.moderator is None or not all(p.exists() for p in sources):
        return True
    _update(job.id, stage="Проверяю видео…")
    try:
        reason = kit.moderator(sources)
    except Exception:  # the check must not take the service down; log and let it through
        log.warning("moderation of job %s failed", job.id, exc_info=True)
        return True
    if reason is None:
        return True
    for p in sources:
        p.unlink(missing_ok=True)
    _update(job.id, status="failed", stage=None, error=REFUSAL)
    log_event(job.user, "upload_refused_adult", {"job": job.id, "reason": reason})
    return False


@shared_task(name="studio.edit_job")
def edit_job(job_id: str) -> str:
    job = Job.objects.select_related("user").filter(pk=job_id).first()
    if job is None or job.status == "done" or job.deleted:
        return "skipped"
    kit = toolkit()
    _update(job_id, status="processing", stage="Начинаю…", error=None)
    parts = [Path(p) for p in job.parts or []]
    if not allowed(job, parts or [Path(job.input_path)], kit):
        return "refused"
    stage = lambda m: _update(job_id, stage=str(m)[:200])  # noqa: E731
    try:
        if parts and not Path(job.input_path).exists():
            join_clips(parts, Path(job.input_path), log=stage)
        broll = job.broll or {}
        use_stock = kit.stock is not None and broll.get("on", True)
        result = edit_video(
            Path(job.input_path), Path(job.output_path), STYLES[job.edit_style].options(job.language),
            transcriber=kit.transcriber, hook_picker=kit.hook_picker, log=stage, director=kit.director,
            stock=kit.stock.for_edit() if use_stock else None,
            broll_hints=broll.get("hints", []) if use_stock else [],
        )
    except Exception as exc:  # report any failure to the user instead of crashing the worker
        log.exception("job %s failed", job_id)
        _update(job_id, status="failed", stage=None, error=str(exc)[:500])
        return "failed"
    data = result.to_json()
    if kit.reviewer is not None:
        stage("Проверяю готовый ролик…")
        try:
            data["review"] = kit.reviewer(Path(job.output_path), data)
        except Exception:  # the check is advice, the reel is already done
            log.warning("review of job %s failed", job_id, exc_info=True)
    _update(job_id, status="done", stage=None, result=data)
    return "done"
