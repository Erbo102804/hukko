"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { STATUS } from "@/components/JobCard";
import { PublishPanel } from "@/components/PublishPanel";
import { ErrorNote, Shell } from "@/components/Shell";
import { api, videoUrl } from "@/lib/api";
import type { Job, Style } from "@/lib/types";

export default function VideoPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [job, setJob] = useState<Job | null>(null);
  const [src, setSrc] = useState<string | null>(null);
  const [styles, setStyles] = useState<Style[]>([]);
  const [style, setStyle] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => api<Job>(`/api/videos/${id}`).then(setJob)
    .catch((e) => setError(e.message)), [id]);

  useEffect(() => {
    load();
    api<Style[]>("/api/styles").then(setStyles).catch(() => {});
  }, [load]);

  const busy = job?.status === "queued" || job?.status === "processing";
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [busy, load]);

  useEffect(() => {
    if (job?.status !== "done") return;
    let url: string | null = null;
    videoUrl(job.id).then((u) => { url = u; setSrc(u); }).catch(() => setError("Не получилось загрузить ролик"));
    return () => { if (url) URL.revokeObjectURL(url); };
  }, [job?.status, job?.id, job?.result]);

  async function reedit() {
    setError(null);
    try {
      setSrc(null);
      setJob(await api<Job>(`/api/videos/${id}/reedit`, { method: "POST", body: { edit_style: style } }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Ошибка");
    }
  }

  async function remove() {
    if (!confirm("Удалить ролик и исходники? Это нельзя отменить.")) return;
    try {
      await api(`/api/videos/${id}`, { method: "DELETE" });
      router.replace("/studio");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Ошибка");
    }
  }

  const hook = job?.result?.hook;
  return (
    <Shell>
      <Link href="/studio" className="text-sm text-muted hover:text-ink">← Все ролики</Link>
      {!job ? <div className="mt-6"><ErrorNote message={error} />{!error && <p className="text-muted">Загрузка…</p>}</div> : (
        <div className="mt-6 grid gap-8 lg:grid-cols-[360px_1fr]">
          <div>
            <div className="grid aspect-[9/16] place-items-center overflow-hidden rounded-3xl border border-line bg-panel">
              {src ? <video src={src} controls playsInline className="h-full w-full object-contain" /> : (
                <p className="px-6 text-center text-muted">
                  {busy ? job.stage ?? STATUS[job.status] : job.status === "failed" ? "Монтаж не удался" : "Загрузка…"}
                </p>
              )}
            </div>
            {src && (
              <a className="btn mt-3 w-full" href={src} download={`${job.source_name.replace(/\.[^.]+$/, "")}_reel.mp4`}>
                Скачать
              </a>
            )}
          </div>
          <div className="space-y-6">
            <div>
              <h1 className="break-words text-3xl font-semibold">{job.source_name}</h1>
              <p className="mt-1 text-muted">{job.style_name} · {STATUS[job.status]}</p>
            </div>
            <ErrorNote message={job.status === "failed" ? job.error : error} />
            {hook && (
              <div className="card space-y-2">
                {hook.title && <p><span className="text-muted">Хук: </span>{hook.title}</p>}
                {hook.caption && <p className="whitespace-pre-line text-sm">{hook.caption}</p>}
                {hook.hashtags?.length ? <p className="text-sm text-accent">{hook.hashtags.join(" ")}</p> : null}
              </div>
            )}
            {!busy && (
              <div className="card space-y-3">
                <h3 className="text-lg font-semibold">Перемонтировать</h3>
                <p className="text-sm text-muted">Тот же исходник, бесплатно. Можно выбрать другой стиль.</p>
                <div className="flex flex-wrap gap-2">
                  <select className="field max-w-xs" value={style} onChange={(e) => setStyle(e.target.value)}>
                    <option value="">Тот же стиль</option>
                    {styles.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                  </select>
                  <button className="btn" onClick={reedit}>Перемонтировать</button>
                </div>
              </div>
            )}
            {job.status === "done" && <PublishPanel job={job} onChange={load} />}
            {!busy && <button className="text-sm text-bad hover:underline" onClick={remove}>Удалить ролик</button>}
          </div>
        </div>
      )}
    </Shell>
  );
}
