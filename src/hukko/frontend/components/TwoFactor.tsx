"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/api";

import { ErrorNote } from "./Shell";

type Setup = { secret: string; uri: string; qr: string };

export function TwoFactor() {
  const [state, setState] = useState<{ enabled: boolean; backup_left: number } | null>(null);
  const [setup, setSetup] = useState<Setup | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = () => api<{ enabled: boolean; backup_left: number }>("/api/2fa").then(setState).catch(() => {});
  useEffect(() => { load(); }, []);

  async function run(fn: () => Promise<void>) {
    setError(null);
    try { await fn(); } catch (e) { setError(e instanceof Error ? e.message : "Ошибка"); }
  }

  return (
    <div className="card space-y-4">
      <h3 className="text-lg font-semibold">Двухфакторный вход</h3>
      {codes && (
        <div className="rounded-2xl border border-accent/40 bg-accent/10 p-4">
          <p className="text-sm">Сохраните резервные коды: каждый работает один раз, если телефона нет под рукой. Больше мы их не покажем.</p>
          <pre className="mt-3 grid grid-cols-2 gap-1 font-mono text-sm">{codes.map((c) => <span key={c}>{c}</span>)}</pre>
        </div>
      )}
      {state?.enabled ? (
        <>
          <p className="text-sm text-muted">Включён. Осталось резервных кодов: {state.backup_left}.</p>
          <div className="grid gap-2 sm:grid-cols-[1fr_1fr_auto]">
            <input className="field" type="password" placeholder="Пароль" value={password} onChange={(e) => setPassword(e.target.value)} />
            <input className="field" placeholder="Код" value={code} onChange={(e) => setCode(e.target.value)} />
            <button className="btn" onClick={() => run(async () => {
              await api("/api/2fa/disable", { method: "POST", body: { password, code } });
              setPassword(""); setCode(""); setCodes(null); await load();
            })}>Выключить</button>
          </div>
        </>
      ) : setup ? (
        <>
          <p className="text-sm text-muted">Отсканируйте QR-код в Google Authenticator, 1Password или другом приложении и введите код из него.</p>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={`data:image/svg+xml;utf8,${encodeURIComponent(setup.qr)}`} alt="QR-код для приложения"
               className="size-44 rounded-xl bg-white p-1" />
          <p className="break-all font-mono text-xs text-muted">Ключ вручную: {setup.secret}</p>
          <div className="flex gap-2">
            <input className="field max-w-40 tracking-widest" inputMode="numeric" placeholder="123456" value={code}
                   onChange={(e) => setCode(e.target.value)} />
            <button className="btn btn-primary" onClick={() => run(async () => {
              const res = await api<{ backup_codes: string[] }>("/api/2fa/enable", { method: "POST", body: { code } });
              setCodes(res.backup_codes); setSetup(null); setCode(""); await load();
            })}>Включить</button>
          </div>
        </>
      ) : (
        <>
          <p className="text-sm text-muted">При входе, кроме пароля, понадобится код из приложения на телефоне.</p>
          <button className="btn" onClick={() => run(async () => setSetup(await api<Setup>("/api/2fa/setup", { method: "POST" })))}>
            Настроить
          </button>
        </>
      )}
      <ErrorNote message={error} />
    </div>
  );
}
