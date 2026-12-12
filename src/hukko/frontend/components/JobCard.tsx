import Link from "next/link";

import type { Job } from "@/lib/types";

export const STATUS: Record<Job["status"], string> = {
  queued: "В очереди", processing: "Монтируется", done: "Готово", failed: "Ошибка",
};

export function JobCard({ job }: { job: Job }) {
  const busy = job.status === "queued" || job.status === "processing";
  return (
    <Link href={`/videos/${job.id}`} className="card flex items-center justify-between gap-4 p-5 transition hover:border-white/30">
      <div className="min-w-0">
        <b className="block truncate">{job.source_name}</b>
        <span className="text-sm text-muted">{job.style_name} · {new Date(job.created_at).toLocaleString("ru")}</span>
        {busy && job.stage && <span className="block text-sm text-accent">{job.stage}</span>}
        {job.status === "failed" && <span className="block truncate text-sm text-bad">{job.error}</span>}
      </div>
      <span className={`shrink-0 rounded-full px-3 py-1 text-xs ${job.status === "done" ? "bg-accent text-accent-ink" : job.status === "failed" ? "bg-bad/15 text-bad" : "bg-white/10"}`}>
        {STATUS[job.status]}
      </span>
    </Link>
  );
}
