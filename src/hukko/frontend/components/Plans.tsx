"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";

import { ErrorNote } from "./Shell";

type Plan = { id: string; name: string; price_usd: number; price_year_usd: number; videos_per_month: number; year_discount: number };
type Options = { can_upgrade: string[]; periods: Record<string, string[]> };
type Checkout = { token: string; environment: string; price: string; email: string;
  custom_data: Record<string, string>; success_url: string };

declare global {
  interface Window {
    Paddle?: {
      Environment: { set: (env: string) => void };
      Initialize: (o: { token: string }) => void;
      Checkout: { open: (o: unknown) => void };
    };
  }
}

function loadPaddle(): Promise<NonNullable<Window["Paddle"]>> {
  if (window.Paddle) return Promise.resolve(window.Paddle);
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = "https://cdn.paddle.com/paddle/v2/paddle.js";
    s.onload = () => (window.Paddle ? resolve(window.Paddle) : reject(new Error("Paddle не загрузился")));
    s.onerror = () => reject(new Error("Не удалось открыть оплату"));
    document.head.appendChild(s);
  });
}

export function Plans() {
  const { user } = useAuth();
  const [plans, setPlans] = useState<Plan[]>([]);
  const [options, setOptions] = useState<Options | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Plan[]>("/api/plans").then(setPlans).catch(() => {});
    api<Options>("/api/billing/options").then(setOptions).catch(() => {});
  }, []);

  async function buy(plan: string, period: string) {
    setError(null);
    try {
      const cfg = await api<Checkout>(`/api/billing/checkout/${plan}?period=${period}`);
      const paddle = await loadPaddle();
      if (cfg.environment === "sandbox") paddle.Environment.set("sandbox");
      paddle.Initialize({ token: cfg.token });
      paddle.Checkout.open({
        items: [{ priceId: cfg.price, quantity: 1 }], customer: { email: cfg.email }, customData: cfg.custom_data,
        settings: { successUrl: cfg.success_url, locale: "ru", displayMode: "overlay" },
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Ошибка");
    }
  }

  return (
    <div className="card space-y-4">
      <h3 className="text-lg font-semibold">Тариф</h3>
      <p className="text-sm text-muted">Сейчас: <b className="text-ink">{user?.plan_name}</b>, использовано {user?.used} из {user?.limit} видео в этом месяце.</p>
      <div className="grid gap-3 sm:grid-cols-3">
        {plans.map((p) => (
          <div key={p.id} className={`rounded-2xl border p-4 ${user?.plan === p.id ? "border-accent" : "border-line"}`}>
            <b>{p.name}</b>
            <p className="mt-1 text-2xl font-semibold">${p.price_usd}<span className="text-sm text-muted"> / мес</span></p>
            <p className="text-sm text-muted">{p.videos_per_month} видео в месяц</p>
            {user?.plan !== p.id && options?.can_upgrade.includes(p.id) && (
              <div className="mt-3 flex flex-col gap-2">
                {options.periods[p.id]?.map((per) => (
                  <button key={per} className="btn btn-primary" onClick={() => buy(p.id, per)}>
                    {per === "year" ? `$${p.price_year_usd} в год (−${p.year_discount}%)` : "Оплатить помесячно"}
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
      <ErrorNote message={error} />
    </div>
  );
}
