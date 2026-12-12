"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { ErrorNote, Logo } from "@/components/Shell";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";

type Tokens = { access: string; refresh: string };

function LoginForm() {
  const params = useSearchParams();
  const router = useRouter();
  const { user, signIn } = useAuth();
  const [tab, setTab] = useState<"login" | "signup">(params.get("tab") === "signup" ? "signup" : "login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [birth, setBirth] = useState("");
  const [code, setCode] = useState("");
  const [needCode, setNeedCode] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const next = params.get("next")?.startsWith("/") ? params.get("next")! : "/studio";

  useEffect(() => {
    if (user) router.replace(next);
  }, [user, router, next]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const data = tab === "signup"
        ? await api<Tokens>("/api/auth/signup", { method: "POST", body: { email, password, birth_date: birth } })
        : await api<Tokens>("/api/auth/login", { method: "POST", body: { email, password, code } });
      await signIn(data.access, data.refresh);
    } catch (err) {
      if (err instanceof ApiError && err.need2fa) setNeedCode(true);
      setError(err instanceof Error ? err.message : "Не получилось, попробуйте ещё раз");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto grid min-h-screen max-w-md content-center px-5 py-10">
      <div className="mb-8 text-center"><Logo /></div>
      <form onSubmit={submit} className="card space-y-4">
        <div role="tablist" className="flex gap-1 rounded-full border border-line bg-white/5 p-1">
          {(["login", "signup"] as const).map((t) => (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={tab === t}
              onClick={() => { setTab(t); setError(null); }}
              className={`flex-1 rounded-full py-2 text-sm ${tab === t ? "bg-accent font-semibold text-accent-ink" : "text-muted"}`}
            >
              {t === "login" ? "Вход" : "Регистрация"}
            </button>
          ))}
        </div>
        <div>
          <label className="label" htmlFor="email">Email</label>
          <input id="email" className="field" type="email" autoComplete="email" required
                 value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div>
          <label className="label" htmlFor="password">Пароль</label>
          <input id="password" className="field" type="password" minLength={8} required
                 autoComplete={tab === "signup" ? "new-password" : "current-password"}
                 value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        {tab === "signup" && (
          <div>
            <label className="label" htmlFor="birth">Дата рождения</label>
            <input id="birth" className="field" type="date" required value={birth}
                   onChange={(e) => setBirth(e.target.value)} />
            <p className="mt-1.5 text-xs text-muted">Hukko только для взрослых: регистрация с 18 лет.</p>
          </div>
        )}
        {tab === "login" && needCode && (
          <div>
            <label className="label" htmlFor="code">Код из приложения-аутентификатора</label>
            <input id="code" className="field tracking-widest" inputMode="numeric" autoComplete="one-time-code"
                   autoFocus value={code} onChange={(e) => setCode(e.target.value)} />
            <p className="mt-1.5 text-xs text-muted">Нет телефона под рукой? Введите один из резервных кодов.</p>
          </div>
        )}
        <ErrorNote message={error} />
        <button className="btn btn-primary w-full" disabled={busy}>
          {busy ? "Секунду…" : tab === "login" ? "Войти" : "Создать аккаунт"}
        </button>
        {tab === "signup" && (
          <p className="text-center text-xs text-muted">
            Регистрируясь, вы принимаете <a className="underline" href="/legal/terms.html">условия</a> и{" "}
            <a className="underline" href="/legal/privacy.html">политику конфиденциальности</a>.
          </p>
        )}
      </form>
    </div>
  );
}

export default function LoginPage() {
  return <Suspense><LoginForm /></Suspense>;
}
