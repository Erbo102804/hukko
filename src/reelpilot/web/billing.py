"""Plans, monthly quota and Lemon Squeezy subscription webhooks."""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime, timezone

from .db import Database


@dataclass(frozen=True)
class Plan:
    id: str
    name: str
    price_usd: int
    videos_per_month: int


PLANS = {
    "free": Plan("free", "Старт", 0, 3),
    "creator": Plan("creator", "Креатор", 19, 30),
    "pro": Plan("pro", "Про", 49, 100),
}

# Subscription statuses that still grant the paid plan (cancelled = paid until period end).
PAID_STATUSES = {"active", "on_trial", "past_due", "cancelled"}


def month_start(now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()


def usage(db: Database, user: dict) -> dict:
    plan = PLANS.get(user["plan"], PLANS["free"])
    used = db.count_jobs_since(user["id"], month_start())
    return {"plan": plan.id, "plan_name": plan.name, "used": used,
            "limit": plan.videos_per_month, "left": max(0, plan.videos_per_month - used)}


def verify_signature(body: bytes, signature: str | None, secret: str | None) -> bool:
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def apply_webhook(db: Database, payload: dict, variant_plans: dict[str, str]) -> str:
    """Update the user's plan from a subscription_* event. Returns what happened."""
    meta = payload.get("meta") or {}
    event = str(meta.get("event_name", ""))
    if not event.startswith("subscription_"):
        return "ignored"
    custom = meta.get("custom_data") or {}
    try:
        user_id = int(custom.get("user_id"))
    except (TypeError, ValueError):
        return "no_user"
    if db.user(user_id) is None:
        return "no_user"
    attrs = (payload.get("data") or {}).get("attributes") or {}
    plan = variant_plans.get(str(attrs.get("variant_id")))
    status = str(attrs.get("status", ""))
    new_plan = plan if plan and status in PAID_STATUSES else "free"
    db.set_plan(user_id, new_plan, {"event": event, "status": status,
                                    "variant_id": attrs.get("variant_id")})
    return new_plan
