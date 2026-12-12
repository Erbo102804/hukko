"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { JobCard } from "@/components/JobCard";
import { ErrorNote, Shell } from "@/components/Shell";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Job, Style } from "@/lib/types";
import { uploadFile } from "@/lib/upload";

const LANGS = [["", "Определить сам"], ["ru", "Русский"], ["kk", "Қазақша"], ["en", "English"], ["uk", "Українська"],
  ["ky", "Кыргызча"], ["uz", "Oʻzbekcha"], ["es", "Español"], ["de", "Deutsch"], ["fr", "Français"], ["tr", "Türkçe"]];

function UploadForm({ styles, onQueued }: { styles: Style[]; onQueued: () => void }) {
  const { reload } = useAuth();
  const [files, setFiles] = useState<File[]>([]);
  const [style, setStyle] = useState("classic");
  const [lang, setLang] = useState("");
  const [broll, setBroll] = useState(true);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!files.length) return setError("Выберите видеофайл");
    setError(null);
    const total = files.reduce((s, f) => s + f.size, 0);
    let done = 0;
    try {
      setProgress(0);
      const ids: string[] = [];
      for (const f of files) {
        ids.push(await uploadFile(f, (sent) => setProgress(Math.round(((done + sent) / total) * 100))));
        done += f.size;
      }
      const form = new FormData();
      form.set("uploads", JSON.stringify(ids));
      form.set("edit_style", style);
      form.set("language", lang);
      form.set("broll", String(broll));
      await api("/api/videos", { method: "POST", body: form });
      setFiles([]);
      onQueued();
      reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не получилось загрузить");
    } finally {
      setProgress(null);
    }
  }

  return (
    <form onSubmit={submit} className="card space-y-5">
      <h2 className="text-2xl font-semibold">Новый ролик</h2>
      <button
        type="button"
        onClick={() => input.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => { e.preventDefault(); setFiles(Array.from(e.dataTransfer.files).slice(0, 10)); }}
        className="grid w-full place-items-center rounded-3xl border border-dashed border-white/20 px-6 py-10 text-center hover:border-accent"
      >
        {files.length ? (
          <span>{files.length === 1 ? files[0].name : `${files.length} дубля: ${files.map((f) => f.name).join(", ")}`}</span>
        ) : (
          <span className="text-muted">Перетащите видео сюда или нажмите, чтобы выбрать.<br />
            Можно несколько дублей, до 10, они склеятся по порядку.</span>
        )}
      </button>
      <input ref={input} type="file" accept="video/*" multiple hidden
             onChange={(e) => setFiles(Array.from(e.target.files ?? []).slice(0, 10))} />
      <div>
        <span className="label">Стиль монтажа</span>
        <div className="grid gap-2 sm:grid-cols-3">
          {styles.map((s) => (
            <button key={s.id} type="button" onClick={() => setStyle(s.id)}
                    className={`rounded-2xl border p-3 text-left transition ${style === s.id ? "border-accent bg-accent/10" : "border-line hover:border-white/30"}`}>
              <b className="block text-sm">{s.name}</b>
              <span className="text-xs text-muted">{s.tagline}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label className="label" htmlFor="lang">Язык речи</label>
          <select id="lang" className="field" value={lang} onChange={(e) => setLang(e.target.value)}>
            {LANGS.map(([v, n]) => <option key={v} value={v}>{n}</option>)}
          </select>
        </div>
        <label className="flex items-center gap-3 self-end pb-3 text-sm">
          <input type="checkbox" checked={broll} onChange={(e) => setBroll(e.target.checked)} className="size-4 accent-[#d8ff3e]" />
          Перебивки из стоков
        </label>
      </div>
      <ErrorNote message={error} />
      {progress !== null && (
        <div className="h-2 overflow-hidden rounded-full bg-white/10" aria-label={`Загрузка ${progress}%`}>
          <div className="h-full bg-accent transition-all" style={{ width: `${progress}%` }} />
        </div>
      )}
      <button className="btn btn-primary w-full" disabled={progress !== null}>
        {progress !== null ? `Загружаю… ${progress}%` : "Смонтировать"}
      </button>
    </form>
  );
}

export default function StudioPage() {
  const [styles, setStyles] = useState<Style[]>([]);
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const load = useCallback(() => api<Job[]>("/api/videos").then(setJobs).catch(() => setJobs([])), []);

  useEffect(() => {
    api<Style[]>("/api/styles").then(setStyles).catch(() => {});
    load();
  }, [load]);

  const busy = jobs?.some((j) => j.status === "queued" || j.status === "processing");
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [busy, load]);

  return (
    <Shell>
      <div className="grid gap-8 lg:grid-cols-[1.1fr_1fr]">
        <UploadForm styles={styles} onQueued={load} />
        <section className="space-y-3">
          <h2 className="text-2xl font-semibold">Мои ролики</h2>
          {jobs === null && <p className="text-muted">Загрузка…</p>}
          {jobs?.length === 0 && <p className="text-muted">Пока пусто. Загрузите первое видео.</p>}
          {jobs?.map((j) => <JobCard key={j.id} job={j} />)}
        </section>
      </div>
    </Shell>
  );
}
