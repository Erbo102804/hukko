"""Paddle checkout page and subscription webhook."""
from __future__ import annotations

import html
import json
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse

from . import billing
from .config import Settings
from .db import Database

PADDLE_JS = "https://cdn.paddle.com/paddle/v2/paddle.js"

PAGE = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Оплата тарифа {name} — Hukko</title><link rel="stylesheet" href="/static/style.css"></head>
<body><main class="container" style="padding:48px 16px;text-align:center">
<h1>Тариф «{name}» — ${price} {per}</h1>
<p class="muted" id="msg">Открываю безопасную оплату Paddle…</p>
<p><a class="btn ghost" href="/app">Вернуться в кабинет</a></p></main>
<script src="{paddle_js}"></script>
<script>
const cfg = {cfg};
try {{
  if (cfg.env === "sandbox") Paddle.Environment.set("sandbox");
  Paddle.Initialize({{ token: cfg.token }});
  Paddle.Checkout.open({{
    items: [{{ priceId: cfg.price, quantity: 1 }}],
    customer: {{ email: cfg.email }},
    customData: {{ user_id: cfg.user }},
    settings: {{ successUrl: cfg.success, locale: "ru", displayMode: "overlay" }},
  }});
}} catch (e) {{
  document.getElementById("msg").textContent = "Не удалось открыть оплату. Обновите страницу или напишите в поддержку.";
}}
</script></body></html>"""


def register(app: FastAPI, *, db: Database, settings: Settings, current_user: Callable) -> None:
    # every Paddle price (monthly or yearly) grants its base plan
    price_plans = {price: key.split("_")[0] for key, price in settings.plan_prices.items()}

    @app.get("/billing/checkout/{plan}", include_in_schema=False, response_class=HTMLResponse)
    def checkout(plan: str, period: str = "month", user: dict = Depends(current_user)):
        price = settings.plan_prices.get(billing.price_key(plan, period)) if period in billing.PERIODS else None
        if not price or not settings.paddle_client_token or plan not in billing.PLANS:
            raise HTTPException(404, "Оплата этого тарифа пока не подключена")
        cfg = {"token": settings.paddle_client_token, "price": price, "email": user["email"],
               "user": str(user["id"]), "env": billing.paddle_environment(settings.paddle_client_token),
               "success": f"{settings.public_url.rstrip('/')}/app?paid={plan}"}
        p = billing.PLANS[plan]
        yearly = period == "year"
        # JSON inside <script>: escape "<" so no value can close the tag
        return PAGE.format(name=html.escape(p.name), price=p.price_year_usd if yearly else p.price_usd,
                           per="в год" if yearly else "в месяц", paddle_js=PADDLE_JS,
                           cfg=json.dumps(cfg).replace("<", "\\u003c"))

    @app.post("/api/billing/webhook")
    async def webhook(request: Request):
        body = await request.body()
        if not billing.verify_signature(body, request.headers.get("Paddle-Signature"), settings.webhook_secret):
            raise HTTPException(401, "Bad signature")
        try:
            payload = json.loads(body)
        except ValueError:
            raise HTTPException(400, "Bad JSON")
        return {"result": billing.apply_webhook(db, payload, price_plans)}
