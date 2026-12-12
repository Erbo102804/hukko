"use client";

import { useEffect, useState } from "react";

import { ErrorNote, Shell } from "@/components/Shell";
import { api } from "@/lib/api";

type StrategyState = { available: boolean; connected: string | null; instagram: string | null; reels: number;
  latest: { data: Record<string, unknown>; created_at: string } | null };
type Shot = { seconds: number; say: string; on_screen: string; cutaway: string; previews: { url?: string }[] };
type Board = { title: string; shots: Shot[]; tips: string[] };
type ViralOptions = { available: boolean; niches: { id: string; name: string }[]; regions: string[] };

function Json({ data }: { data: unknown }) {
  // Strategy answers vary in shape; show ideas nicely when present, otherwise the raw text.
  const ideas = (data as { ideas?: { title?: string; hook?: string; why?: string }[] })?.ideas;
  if (Array.isArray(ideas)) {
    return (
      <ol className="space-y-3">
        {ideas.map((i, n) => (
          <li key={n} className="rounded-2xl border border-line p-4">
            <b>{i.title}</b>
            {i.hook && <p className="mt-1 text-sm">«{i.hook}»</p>}
            {i.why && <p className="mt-1 text-sm text-muted">{i.why}</p>}
          </li>
        ))}
      </ol>
    );
  }
  return <pre className="whitespace-pre-wrap text-sm text-muted">{JSON.stringify(data, null, 2)}</pre>;
}

function Strategy() {
  const [state, setState] = useState<StrategyState | null>(null);
  const [channel, setChannel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = () => api<StrategyState>("/api/strategy").then(setState).catch(() => {});
  useEffect(() => { load(); }, []);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      await api("/api/strategy", { method: "POST", body: { channel } });
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Ошибка"); } finally { setBusy(false); }
  }

  if (!state) return null;
  return (
    <div className="card space-y-4">
      <h3 className="text-lg font-semibold">Что снять дальше</h3>
      {!state.available ? <p className="text-sm text-muted">Анализ включится, когда на сервере подключат Claude.</p> : (
        <>
          <p className="text-sm text-muted">
            Claude разберёт ваши ролики в Hukko ({state.reels}){state.connected && `, YouTube «${state.connected}»`}
            {state.instagram && `, Instagram ${state.instagram}`} и предложит идеи.
          </p>
          {!state.connected && (
            <input className="field" placeholder="Ссылка или @handle YouTube-канала (необязательно)" value={channel}
                   onChange={(e) => setChannel(e.target.value)} />
          )}
          <button className="btn btn-primary" disabled={busy} onClick={run}>{busy ? "Анализирую… до минуты" : "Получить идеи"}</button>
        </>
      )}
      <ErrorNote message={error} />
      {state.latest && <Json data={state.latest.data} />}
    </div>
  );
}

function Storyboard() {
  const [title, setTitle] = useState("");
  const [board, setBoard] = useState<Board | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function make(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try { setBoard(await api<Board>("/api/storyboard", { method: "POST", body: { title } })); }
    catch (err) { setError(err instanceof Error ? err.message : "Ошибка"); } finally { setBusy(false); }
  }

  return (
    <form onSubmit={make} className="card space-y-4">
      <h3 className="text-lg font-semibold">Раскадровка</h3>
      <div className="flex gap-2">
        <input className="field" required maxLength={200} placeholder="Идея ролика, например «3 ошибки при запуске кофейни»"
               value={title} onChange={(e) => setTitle(e.target.value)} />
        <button className="btn btn-primary shrink-0" disabled={busy}>{busy ? "Пишу…" : "Расписать"}</button>
      </div>
      <ErrorNote message={error} />
      {board && (
        <ol className="space-y-3">
          {board.shots.map((s, i) => (
            <li key={i} className="rounded-2xl border border-line p-4 text-sm">
              <span className="text-accent">{i + 1} · {s.seconds} с</span>
              <p className="mt-1">«{s.say}»</p>
              {s.on_screen && <p className="text-muted">Текст на экране: {s.on_screen}</p>}
              {s.cutaway && <p className="text-muted">Перебивка: {s.cutaway}</p>}
            </li>
          ))}
          {board.tips.map((t) => <li key={t} className="text-sm text-muted">💡 {t}</li>)}
        </ol>
      )}
    </form>
  );
}

function Viral() {
  const [options, setOptions] = useState<ViralOptions | null>(null);
  const [niche, setNiche] = useState("business");
  const [region, setRegion] = useState("KZ");
  const [items, setItems] = useState<{ title?: string; url?: string; views?: number }[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api<ViralOptions>("/api/viral/options").then(setOptions).catch(() => {}); }, []);

  async function load() {
    setError(null);
    try {
      const data = await api<{ items?: typeof items }>(`/api/viral?niche=${niche}&region=${region}`);
      setItems(data.items ?? []);
    } catch (e) { setError(e instanceof Error ? e.message : "Ошибка"); }
  }

  if (!options?.available) return null;
  return (
    <div className="card space-y-4">
      <h3 className="text-lg font-semibold">Что сейчас набирает просмотры</h3>
      <div className="flex flex-wrap gap-2">
        <select className="field max-w-xs" value={niche} onChange={(e) => setNiche(e.target.value)}>
          {options.niches.map((n) => <option key={n.id} value={n.id}>{n.name}</option>)}
        </select>
        <select className="field max-w-28" value={region} onChange={(e) => setRegion(e.target.value)}>
          {options.regions.map((r) => <option key={r}>{r}</option>)}
        </select>
        <button className="btn" onClick={load}>Показать</button>
      </div>
      <ErrorNote message={error} />
      {items?.map((v, i) => (
        <a key={i} href={v.url} target="_blank" rel="noreferrer" className="block rounded-2xl border border-line p-3 text-sm hover:border-white/30">
          {v.title} {v.views ? <span className="text-muted">· {v.views.toLocaleString("ru")} просмотров</span> : null}
        </a>
      ))}
    </div>
  );
}

export default function GrowthPage() {
  return (
    <Shell>
      <div className="space-y-6">
        <Strategy />
        <Storyboard />
        <Viral />
      </div>
    </Shell>
  );
}
