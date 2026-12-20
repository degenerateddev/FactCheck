import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, fmtTime, type Job } from "../api";
import { MiniProgress } from "../components/PipelineProgress";
import ModelSelect from "../components/ModelSelect";
import { usePolling, useProviders } from "../hooks";

export const PLATFORM: Record<string, { label: string; cls: string }> = {
  youtube: { label: "YouTube", cls: "bg-red-400/10 text-red-300 ring-red-400/30" },
  tiktok: { label: "TikTok", cls: "bg-raised text-ink ring-line" },
  instagram: { label: "Instagram", cls: "bg-pink-400/10 text-pink-300 ring-pink-400/30" },
  twitter: { label: "X", cls: "bg-raised text-ink ring-line" },
  facebook: { label: "Facebook", cls: "bg-blue-400/10 text-blue-300 ring-blue-400/30" },
  recording: { label: "Recording", cls: "bg-raised text-ink ring-line" },
};

export function PlatformBadge({ platform }: { platform: string }) {
  const p = PLATFORM[platform] ?? { label: platform, cls: "bg-raised text-ink ring-line" };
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
      ? "bg-red-400/10 text-red-300 ring-red-400/30"
      : warn
        ? "bg-amber-400/10 text-amber-300 ring-amber-400/30"
        : job.status === "done"
          ? "bg-emerald-400/10 text-emerald-300 ring-emerald-400/30"
          : "bg-sky-400/10 text-sky-300 ring-sky-400/30";
  return (
    <span className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ${cls}`}>
      {busy && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-sky-300" />}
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
      <section>
        <h1 className="text-2xl font-semibold sm:text-3xl">Check what a video or post actually claims</h1>
        <p className="mt-2 max-w-[65ch] text-muted">
          Paste a link, or use Record for a conversation or call. Speech is transcribed on this computer, then you can check each factual claim against real sources.
        </p>
        <form onSubmit={submit} className="card mt-6 p-3 sm:p-4">
         <div className="flex flex-col gap-2 sm:flex-row">
          <div className="relative min-w-0 flex-1">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} className="pointer-events-none absolute left-3 top-1/2 h-5 w-5 -translate-y-1/2 text-faint">
              <path d="M10 14a4 4 0 0 0 5.66 0l3-3a4 4 0 0 0-5.66-5.66l-1 1" strokeLinecap="round" />
              <path d="M14 10a4 4 0 0 0-5.66 0l-3 3a4 4 0 0 0 5.66 5.66l1-1" strokeLinecap="round" />
            </svg>
            <input
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="TikTok, Instagram, X, YouTube or Facebook link"
              aria-label="Link to a video or post"
              type="url"
              className="field w-full py-3 pl-10 text-base"
            />
          </div>
          <button
            disabled={submitting || !url.trim()}
            className="btn btn-primary px-6 py-3 text-base"
          >
            {submitting ? "Starting…" : "Find claims"}
          </button>
         </div>
          <label className="mt-3 flex flex-wrap items-center gap-2 text-sm text-muted">
            Find claims with
            <ModelSelect value={extractModel} onChange={setExtractModel} className="max-w-full sm:max-w-xs" />
          </label>
          {err && <p role="alert" className="mt-3 text-sm text-red-300">{err}</p>}
        </form>
      </section>

      <section>
        <h2 className="mb-3 text-lg font-semibold">Your checks</h2>
        {!jobs ? (
          <div className="space-y-2">
            {[0, 1, 2].map((i) => (
              <div key={i} className="card h-[72px] animate-pulse" />
            ))}
          </div>
        ) : !jobs.length ? (
          <div className="card border-dashed p-10 text-center text-sm text-muted">
            Nothing here yet. Paste a link above or record a conversation to start.
          </div>
        ) : (
          <ul className="card divide-y divide-line overflow-hidden">
            {jobs.map((j) => {
              const busy = !["done", "error"].includes(j.status);
              return (
                <li key={j.id} className="group flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3.5 transition-colors hover:bg-raised/60 sm:flex-nowrap">
                  <PlatformBadge platform={j.platform} />
                  <Link to={`/jobs/${j.id}`} className="order-first min-w-0 basis-full sm:order-none sm:flex-1 sm:basis-0">
                    <div className="truncate font-medium text-ink group-hover:text-accent-strong">{j.title || j.url}</div>
                    {busy || j.status === "error" ? (
                      <MiniProgress job={j} />
                    ) : (
                      <div className="mt-0.5 truncate text-sm text-muted">
                        {[j.uploader, fmtTime(j.duration), j.language?.toUpperCase(), `${j.claim_count} claims`].filter(Boolean).join(" · ")}
                      </div>
                    )}
                  </Link>
                  <StatusPill job={j} />
                  <button
                    onClick={() => confirm("Delete this entry and its claims?") && api.deleteJob(j.id).then(refresh)}
                    title="Delete"
                    aria-label={`Delete ${j.title || j.url}`}
                    className="ml-auto cursor-pointer rounded-lg p-2 text-faint transition-colors hover:bg-red-400/10 hover:text-red-300 sm:ml-0"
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
