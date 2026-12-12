"""Monthly quota per plan (plan list shared with the FastAPI site)."""
from __future__ import annotations

from datetime import datetime, timezone

from reelpilot.web.billing import PLANS

from .models import Job


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def usage(user) -> dict:
    plan = PLANS.get(user.plan, PLANS["free"])
    used = Job.objects.filter(user=user, created_at__gte=month_start()).exclude(status="failed").count()
    return {"plan": plan.id, "plan_name": plan.name, "used": used,
            "limit": plan.videos_per_month, "left": max(0, plan.videos_per_month - used)}
