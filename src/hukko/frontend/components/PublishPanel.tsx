"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { Accounts, Job, Post } from "@/lib/types";

import { ErrorNote } from "./Shell";

const LABEL = { youtube: "YouTube Shorts", instagram: "Instagram Reels", tiktok: "TikTok" } as const;
const POST_STATUS: Record<Post["status"], string> = {
  queued: "в очереди", uploading: "загружается…", published: "опубликовано", failed: "ошибка", unknown: "проверьте в приложении",
};
type Key = keyof typeof LABEL;
type Creator = { name: string; username: string; privacy: Record<string, string>; max_seconds: number; disabled: string[] };

function TikTokFields({ creator, form, set }: {
  creator: Creator; form: Record<string, string | boolean>; set: (k: string, v: string | boolean) => void;
}) {
  const commercial = Boolean(form.commercial);
  const paidAllowed = ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS"].includes(String(form.privacy));
  return (
    <>
      <p className="text-sm text-muted">Аккаунт: <b className="text-ink">{creator.name}</b></p>
      <select className="field" value={String(form.privacy ?? "")} onChange={(e) => set("privacy", e.target.value)}>
        <option value="">Выберите видимость</option>
        {Object.entries(creator.privacy).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select>
      <div className="flex flex-wrap gap-4 text-sm">
        {(["comment", "duet", "stitch"] as const).map((k) => (
          <label key={k} className="flex items-center gap-2">
            <input type="checkbox" disabled={creator.disabled.includes(k)} checked={Boolean(form[k])}
                   onChange={(e) => set(k, e.target.checked)} />
            {{ comment: "Комментарии", duet: "Дуэты", stitch: "Стичи" }[k]}
          </label>
        ))}
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={commercial} onChange={(e) => set("commercial", e.target.checked)} />
        Ролик рекламирует бренд, товар или услугу
      </label>
      {commercial && (
        <div className="flex flex-wrap gap-4 pl-6 text-sm">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={Boolean(form.brand_organic_toggle)}
                   onChange={(e) => set("brand_organic_toggle", e.target.checked)} /> Мой бренд
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" disabled={!paidAllowed} checked={Boolean(form.brand_content_toggle) && paidAllowed}
                   onChange={(e) => set("brand_content_toggle", e.target.checked)} /> Платное партнёрство
          </label>
        </div>
      )}
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={Boolean(form.tiktok_consent)}
               onChange={(e) => set("tiktok_consent", e.target.checked)} />
        Я подтверждаю отправку ролика и принимаю условия TikTok.
      </label>
    </>
  );
}

function PlatformForm({ platform, job, onSent }: { platform: Key; job: Job; onSent: () => void }) {
  const hook = job.result?.hook;
  const caption = [hook?.caption, hook?.hashtags?.join(" ")].filter(Boolean).join("\n\n");
  const [form, setForm] = useState<Record<string, string | boolean>>({
    title: (hook?.title ?? job.source_name).slice(0, 100), description: caption,
    privacy: platform === "youtube" ? "public" : platform === "instagram" ? "public" : "",
    share_to_feed: true,
  });
  const [creator, setCreator] = useState<Creator | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: string | boolean) => setForm((f) => ({ ...f, [k]: v }));

  useEffect(() => {
    if (platform === "tiktok") api<Creator>("/api/accounts/tiktok/creator").then(setCreator).catch((e) => setError(e.message));
  }, [platform]);

  async function send() {
    setBusy(true);
    setError(null);
    try {
      const body = { ...form, platform };
      if (!form.commercial) Object.assign(body, { brand_content_toggle: false, brand_organic_toggle: false });
      await api(`/api/videos/${job.id}/publish`, { method: "POST", body });
      onSent();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Ошибка");
    } finally {
      setBusy(false);
    }
  }

  const ready = platform !== "tiktok" || (creator && form.privacy && form.tiktok_consent);
  return (
    <div className="space-y-3 rounded-2xl border border-line p-4">
      <b>{LABEL[platform]}</b>
      {platform === "youtube" && (
        <>
          <input className="field" maxLength={100} value={String(form.title)} onChange={(e) => set("title", e.target.value)}
                 placeholder="Название" />
          <select className="field" value={String(form.privacy)} onChange={(e) => set("privacy", e.target.value)}>
            <option value="public">Для всех</option><option value="unlisted">По ссылке</option><option value="private">Только я</option>
          </select>
        </>
      )}
      <textarea className="field min-h-28" value={String(form.description)} placeholder="Подпись"
                onChange={(e) => set("description", e.target.value)} />
      {platform === "instagram" && (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={Boolean(form.share_to_feed)} onChange={(e) => set("share_to_feed", e.target.checked)} />
          Показать и в ленте профиля
        </label>
      )}
      {platform === "tiktok" && creator && <TikTokFields creator={creator} form={form} set={set} />}
      <ErrorNote message={error} />
      <button className="btn btn-primary" disabled={busy || !ready} onClick={send}>
        {busy ? "Отправляю…" : `Опубликовать в ${LABEL[platform]}`}
      </button>
    </div>
  );
}

export function PublishPanel({ job, onChange }: { job: Job; onChange: () => void }) {
  const [accounts, setAccounts] = useState<Accounts | null>(null);
  useEffect(() => {
    api<Accounts>("/api/accounts").then(setAccounts).catch(() => {});
  }, []);

  const pending = job.posts.some((p) => p.status === "queued" || p.status === "uploading");
  useEffect(() => {
    if (!pending) return;
    const t = setInterval(onChange, 4000);
    return () => clearInterval(t);
  }, [pending, onChange]);

  const sentTo = new Set(job.posts.filter((p) => p.status !== "failed").map((p) => p.platform));
  const ready = accounts ? (Object.keys(LABEL) as Key[]).filter((k) => accounts[k].available && accounts[k].connected) : [];

  return (
    <div className="card space-y-4">
      <h3 className="text-lg font-semibold">Публикация</h3>
      {job.posts.map((p) => (
        <p key={p.id} className="text-sm">
          {LABEL[p.platform]}: {p.url ? <a className="text-accent underline" href={p.url} target="_blank" rel="noreferrer">{POST_STATUS[p.status]}</a>
            : POST_STATUS[p.status]}
          {p.error && <span className="block text-bad">{p.error}</span>}
        </p>
      ))}
      {accounts && !ready.length && (
        <p className="text-sm text-muted">Подключите соцсети в <Link className="text-accent underline" href="/settings">настройках</Link>, чтобы публиковать отсюда.</p>
      )}
      {ready.filter((k) => !sentTo.has(k)).map((k) => <PlatformForm key={k} platform={k} job={job} onSent={onChange} />)}
    </div>
  );
}
