"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { Plans } from "@/components/Plans";
import { ErrorNote, Shell } from "@/components/Shell";
import { TwoFactor } from "@/components/TwoFactor";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Accounts } from "@/lib/types";

const PLATFORMS = [["instagram", "Instagram"], ["tiktok", "TikTok"], ["youtube", "YouTube"]] as const;
const NOTICE: Record<string, string> = {
  connected: "подключён", denied: "доступ не выдан", error: "не получилось подключить", expired: "ссылка устарела, попробуйте ещё раз",
};

function Socials() {
  const params = useSearchParams();
  const [accounts, setAccounts] = useState<Accounts | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () => api<Accounts>("/api/accounts").then(setAccounts).catch(() => {});
  useEffect(() => { load(); }, []);
  const notice = PLATFORMS.map(([k, label]) => params.get(k) && `${label}: ${NOTICE[params.get(k)!] ?? params.get(k)}`).filter(Boolean)[0];

  async function connect(key: string) {
    setError(null);
    try {
      const { url } = await api<{ url: string }>(`/api/accounts/${key}/connect`, { method: "POST" });
      window.location.href = url;
    } catch (e) { setError(e instanceof Error ? e.message : "Ошибка"); }
  }

  async function disconnect(key: string) {
    await api(`/api/accounts/${key}`, { method: "DELETE" }).catch(() => {});
    load();
  }

  return (
    <div className="card space-y-4">
      <h3 className="text-lg font-semibold">Соцсети</h3>
      {notice && <p className="text-sm text-accent">{notice}</p>}
      {accounts && PLATFORMS.map(([key, label]) => {
        const a = accounts[key];
        return (
          <div key={key} className="flex items-center justify-between gap-3 rounded-2xl border border-line p-4">
            <div>
              <b>{label}</b>
              <p className="text-sm text-muted">{!a.available ? "Пока недоступно" : a.connected ? a.name : "Не подключён"}</p>
            </div>
            {a.available && (a.connected
              ? <button className="btn" onClick={() => disconnect(key)}>Отключить</button>
              : <button className="btn btn-primary" onClick={() => connect(key)}>Подключить</button>)}
          </div>
        );
      })}
      <ErrorNote message={error} />
    </div>
  );
}

function DangerZone() {
  const { signOut } = useAuth();
  const router = useRouter();
  async function remove() {
    if (!confirm("Удалить аккаунт, все ролики и подключения? Это нельзя отменить.")) return;
    await api("/api/me", { method: "DELETE" });
    signOut();
    router.replace("/");
  }
  return (
    <div className="card space-y-2">
      <h3 className="text-lg font-semibold">Аккаунт</h3>
      <button className="text-sm text-bad hover:underline" onClick={remove}>Удалить аккаунт и все данные</button>
    </div>
  );
}

export default function SettingsPage() {
  return (
    <Shell>
      <div className="space-y-6">
        <Suspense><Socials /></Suspense>
        <Plans />
        <TwoFactor />
        <DangerZone />
      </div>
    </Shell>
  );
}
