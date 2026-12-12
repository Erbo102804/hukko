"""Paddle Billing: what can be bought, checkout settings for Paddle.js, and the subscription webhook.

Plans, prices and signature checks are shared with the FastAPI site (reelpilot.web.billing).
"""
from __future__ import annotations

import json
import os

from django.conf import settings
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.parsers import BaseParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.errors import BadCredentials
from accounts.models import User, log_event
from reelpilot.web import billing


def plan_prices() -> dict[str, str]:
    """{"creator": "pri_…", "creator_year": "pri_…", …} from PADDLE_PRICE_* variables."""
    return {k: pid for k in ("creator", "pro", "creator_year", "pro_year")
            if (pid := os.environ.get(f"PADDLE_PRICE_{k.upper()}"))}


def client_token() -> str | None:
    return os.environ.get("PADDLE_CLIENT_TOKEN")


class OptionsView(APIView):
    def get(self, request):
        prices = plan_prices()
        if not client_token():
            return Response({"can_upgrade": [], "periods": {}})
        plans = sorted({k.split("_")[0] for k in prices})
        return Response({"can_upgrade": plans, "periods": {
            p: [per for per in billing.PERIODS if billing.price_key(p, per) in prices] for p in plans}})


class CheckoutView(APIView):
    """Settings the frontend passes to Paddle.Checkout.open()."""

    def get(self, request, plan: str):
        period = request.query_params.get("period", "month")
        price = plan_prices().get(billing.price_key(plan, period)) if period in billing.PERIODS else None
        token = client_token()
        if not price or not token or plan not in billing.PLANS:
            raise NotFound("Оплата этого тарифа пока не подключена")
        p = billing.PLANS[plan]
        return Response({
            "token": token, "environment": billing.paddle_environment(token), "price": price,
            "email": request.user.email, "custom_data": {"user_id": str(request.user.pk)},
            "success_url": f"{settings.FRONTEND_URL.rstrip('/')}/settings?paid={plan}",
            "plan": {"id": p.id, "name": p.name,
                     "price_usd": p.price_year_usd if period == "year" else p.price_usd, "period": period}})


class RawParser(BaseParser):
    """Keep the exact bytes: the Paddle signature is computed over them."""

    media_type = "*/*"

    def parse(self, stream, media_type=None, parser_context=None):
        return stream.read()


class WebhookView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    parser_classes = [RawParser]

    def post(self, request):
        body = request.data if isinstance(request.data, bytes) else b""
        if not billing.verify_signature(body, request.headers.get("Paddle-Signature"),
                                        os.environ.get("PADDLE_WEBHOOK_SECRET")):
            raise BadCredentials("Bad signature")
        try:
            payload = json.loads(body)
        except ValueError:
            raise ValidationError({"detail": "Bad JSON"}) from None
        return Response({"result": apply_webhook(payload)}, status=status.HTTP_200_OK)


def apply_webhook(payload: dict) -> str:
    """Update the user's plan from a subscription.* event. Returns what happened."""
    event = str(payload.get("event_type", ""))
    if not event.startswith("subscription."):
        return "ignored"
    data = payload.get("data") or {}
    try:
        user = User.objects.get(pk=int((data.get("custom_data") or {}).get("user_id")))
    except (TypeError, ValueError, User.DoesNotExist):
        return "no_user"
    price_plans = {price: key.split("_")[0] for key, price in plan_prices().items()}
    prices = [str(((item or {}).get("price") or {}).get("id", "")) for item in data.get("items") or []]
    plan = next((price_plans[p] for p in prices if p in price_plans), None)
    sub_status = str(data.get("status", ""))
    new_plan = plan if plan and sub_status in billing.PAID_STATUSES else "free"
    User.objects.filter(pk=user.pk).update(plan=new_plan)
    log_event(user, "plan_changed", {"plan": new_plan, "event": event, "status": sub_status, "prices": prices,
                                     "subscription_id": data.get("id"), "customer_id": data.get("customer_id")})
    return new_plan
