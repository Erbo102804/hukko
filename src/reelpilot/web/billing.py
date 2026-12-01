"""Plans, monthly quota and Paddle Billing subscription webhooks."""
from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from .db import Database


@dataclass(frozen=True)
class Plan:
    id: str
    name: str
    price_usd: int
    videos_per_month: int
    price_year_usd: int = 0     # paid once a year: two months free


PLANS = {
    "free": Plan("free", "Старт", 0, 3),
    "creator": Plan("creator", "Креатор", 19, 30, 190),
    "pro": Plan("pro", "Про", 49, 100, 490),
}
PERIODS = ("month", "year")


def price_key(plan: str, period: str) -> str:
    """Settings.plan_prices keys: "creator" (monthly) and "creator_year"."""
    return plan if period == "month" else f"{plan}_{period}"


def year_discount(plan: Plan) -> int:
    """Percent saved by paying yearly, e.g. 17 for $190 instead of 12 x $19."""
    full = plan.price_usd * 12
    return round(100 * (full - plan.price_year_usd) / full) if full and plan.price_year_usd else 0

# Paddle subscription statuses that still grant the paid plan. A cancellation scheduled for the
# period end keeps the status "active" until then; "canceled" and "paused" mean no access.
PAID_STATUSES = {"active", "trialing", "past_due"}
SIGNATURE_TOLERANCE = 300   # seconds: reject replays of old webhook deliveries


def month_start(now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()


def usage(db: Database, user: dict) -> dict:
    plan = PLANS.get(user["plan"], PLANS["free"])
    used = db.count_jobs_since(user["id"], month_start())
    return {"plan": plan.id, "plan_name": plan.name, "used": used,
            "limit": plan.videos_per_month, "left": max(0, plan.videos_per_month - used)}


def paddle_environment(client_token: str) -> str:
    """Paddle client-side tokens start with test_ (sandbox) or live_ (production)."""
    return "sandbox" if client_token.startswith("test_") else "production"


def verify_signature(body: bytes, header: str | None, secret: str | None,
                     now: float | None = None) -> bool:
    """Check a Paddle-Signature header: "ts=<unix>;h1=<hex hmac-sha256 of 'ts:body'>"."""
    if not secret or not header:
        return False
    parts: dict[str, list[str]] = {}
    for item in header.split(";"):
        key, _, value = item.partition("=")
        parts.setdefault(key.strip(), []).append(value.strip())
    ts = (parts.get("ts") or [""])[0]
    if not ts.isdigit() or abs((now or time.time()) - int(ts)) > SIGNATURE_TOLERANCE:
        return False
    expected = hmac.new(secret.encode(), ts.encode() + b":" + body, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, h1) for h1 in parts.get("h1", []))


def apply_webhook(db: Database, payload: dict, price_plans: dict[str, str]) -> str:
    """Update the user's plan from a subscription.* event. Returns what happened."""
    event = str(payload.get("event_type", ""))
    if not event.startswith("subscription."):
        return "ignored"
    data = payload.get("data") or {}
    custom = data.get("custom_data") or {}
    try:
        user_id = int(custom.get("user_id"))
    except (TypeError, ValueError):
        return "no_user"
    if db.user(user_id) is None:
        return "no_user"
    prices = [str(((item or {}).get("price") or {}).get("id", "")) for item in data.get("items") or []]
    plan = next((price_plans[p] for p in prices if p in price_plans), None)
    status = str(data.get("status", ""))
    new_plan = plan if plan and status in PAID_STATUSES else "free"
    db.set_plan(user_id, new_plan, {"event": event, "status": status, "prices": prices,
                                    "subscription_id": data.get("id"),
                                    "customer_id": data.get("customer_id")})
    return new_plan
