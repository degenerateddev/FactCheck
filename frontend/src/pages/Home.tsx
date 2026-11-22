import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, fmtTime, type Job } from "../api";
import { MiniProgress } from "../components/PipelineProgress";
import ModelSelect from "../components/ModelSelect";
import { usePolling, useProviders } from "../hooks";

export const PLATFORM: Record<string, { label: string; cls: string }> = {
  youtube: { label: "YouTube", cls: "bg-red-50 text-red-700 ring-red-200" },
  tiktok: { label: "TikTok", cls: "bg-slate-900 text-white ring-slate-900" },
  instagram: { label: "Instagram", cls: "bg-pink-50 text-pink-700 ring-pink-200" },
  twitter: { label: "X", cls: "bg-slate-100 text-slate-800 ring-slate-300" },
};

export function PlatformBadge({ platform }: { platform: string }) {
  const p = PLATFORM[platform] ?? { label: platform, cls: "bg-slate-100 text-slate-700 ring-slate-200" };
  return <span className={`inline-flex rounded-md px-2 py-0.5 text-[11px] font-semibold ring-1 ${p.cls}`}>{p.label}</span>;
}

const STATUS_LABEL: Record<string, string> = {
  queued: "Queued",
  downloading: "Downloading",
  transcribing: "Transcribing",
  extracting: "Extracting",
  done: "Ready",
  error: "Failed",
};

export function StatusPill({ job }: { job: Job }) {
  const busy = !["done", "error"].includes(job.status);
  const warn = job.status === "done" && !!job.error;
  const cls =
    job.status === "error"
      ? "bg-red-50 text-red-700 ring-red-200"
      : warn
        ? "bg-amber-50 text-amber-800 ring-amber-200"
        : job.status === "done"
          ? "bg-emerald-50 text-emerald-700 ring-emerald-200"
          : "bg-sky-50 text-sky-700 ring-sky-200";
  return (
    <span className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ${cls}`}>
      {busy && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-sky-500" />}
      {STATUS_LABEL[job.status] ?? job.status}
      {warn && " · warning"}
    </span>
  );
}

export default function Home() {
  const [url, setUrl] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const nav = useNavigate();
  const { data: jobs, refresh } = usePolling(
    api.listJobs,
    2000,
    (d) => !!d?.some((j) => !["done", "error"].includes(j.status)),
  );

  const { extractModel, setExtractModel } = useProviders();

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!url.trim()) return;
    setSubmitting(true);
    setErr(null);
    try {
      const job = await api.createJob(url.trim(), extractModel || undefined);
      setUrl("");
      nav(`/jobs/${job.id}`);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-8">
      <section className="text-center">
        <h1 className="text-3xl font-bold tracking-tight text-slate-900 sm:text-4xl">Check what a video actually claims</h1>
        <p className="mx-auto mt-2 max-w-xl text-slate-500">
          Paste a link. FactCheck downloads the audio, transcribes it locally, pulls out the factual claims and lets you verify each against real sources.
        </p>
        <form onSubmit={submit} className="card mx-auto mt-6 flex max-w-2xl flex-col gap-2 p-2 sm:flex-row">
          <div className="relative min-w-0 flex-1">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} className="pointer-events-none absolute left-3 top-1/2 h-5 w-5 -translate-y-1/2 text-slate-400">
              <path d="M10 14a4 4 0 0 0 5.66 0l3-3a4 4 0 0 0-5.66-5.66l-1 1" strokeLinecap="round" />
              <path d="M14 10a4 4 0 0 0-5.66 0l-3 3a4 4 0 0 0 5.66 5.66l1-1" strokeLinecap="round" />
            </svg>
            <input
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="TikTok, Instagram, X or YouTube link"
              className="w-full rounded-xl border-0 bg-transparent py-3 pl-10 pr-3 text-base placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-emerald-500/40"
            />
          </div>
          <button
            disabled={submitting || !url.trim()}
            className="rounded-xl bg-gradient-to-r from-emerald-600 to-sky-600 px-6 py-3 font-semibold text-white shadow-md shadow-emerald-600/20 transition hover:brightness-110 disabled:opacity-50 disabled:shadow-none"
          >
            {submitting ? "Starting…" : "Analyze"}
          </button>
        </form>
        <label className="mx-auto mt-2 flex max-w-2xl flex-wrap items-center justify-center gap-2 text-sm text-slate-500">
          Extract claims with
          <ModelSelect value={extractModel} onChange={setExtractModel} className="max-w-xs" />
        </label>
        {err && <p className="mt-3 text-sm text-red-600">{err}</p>}
      </section>

      <section>
        <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-slate-500">Your videos</h2>
        {!jobs ? (
          <div className="space-y-2">
            {[0, 1, 2].map((i) => (
              <div key={i} className="card h-[72px] animate-pulse" />
            ))}
          </div>
        ) : !jobs.length ? (
          <div className="card border-dashed p-10 text-center text-sm text-slate-500">
            No videos analyzed yet. Paste a link above to start.
          </div>
        ) : (
          <ul className="space-y-2">
            {jobs.map((j) => {
              const busy = !["done", "error"].includes(j.status);
              return (
                <li key={j.id} className="card group flex items-center gap-4 px-4 py-3 transition hover:border-slate-300 hover:shadow-md">
                  <PlatformBadge platform={j.platform} />
                  <Link to={`/jobs/${j.id}`} className="min-w-0 flex-1">
                    <div className="truncate font-medium text-slate-900 group-hover:text-emerald-700">{j.title || j.url}</div>
                    {busy || j.status === "error" ? (
                      <MiniProgress job={j} />
                    ) : (
                      <div className="mt-0.5 truncate text-xs text-slate-500">
                        {[j.uploader, fmtTime(j.duration), j.language?.toUpperCase(), `${j.claim_count} claims`].filter(Boolean).join(" · ")}
                      </div>
                    )}
                  </Link>
                  <StatusPill job={j} />
                  <button
                    onClick={() => confirm("Delete this video and its claims?") && api.deleteJob(j.id).then(refresh)}
                    title="Delete"
                    className="rounded-md p-1.5 text-slate-300 opacity-0 transition hover:bg-red-50 hover:text-red-600 group-hover:opacity-100 focus:opacity-100"
                  >
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" className="h-4 w-4">
                      <path d="M4 7h16" /><path d="M10 11v6" /><path d="M14 11v6" /><path d="M6 7l1 13h10l1-13" /><path d="M9 7V4h6v3" />
                    </svg>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
