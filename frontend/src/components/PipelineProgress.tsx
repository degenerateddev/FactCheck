import type { Job } from "../api";

export const STEPS = [
  { key: "download", label: "Download", active: "Downloading audio", icon: DownloadIcon },
  { key: "transcribe", label: "Transcribe", active: "Transcribing speech", icon: WaveIcon },
  { key: "extract", label: "Extract claims", active: "Finding claims", icon: ListIcon },
] as const;

const RUNNING_STATUS: Record<string, number> = { downloading: 0, transcribing: 1, extracting: 2 };

export type StepState = "done" | "active" | "error" | "pending";

/** Where a job stands: per-step state, overall fraction 0..1, and the index of the running/failed step. */
export function pipelineState(job: Job) {
  const completed = job.step ? STEPS.findIndex((s) => s.key === job.step) + 1 : 0;
  const current = job.status === "done" ? STEPS.length : (RUNNING_STATUS[job.status] ?? completed);
  const states: StepState[] = STEPS.map((_, i) => {
    if (job.status === "done" || i < current) return "done";
    if (i === current) return job.status === "error" ? "error" : "active";
    return "pending";
  });
  const within = job.status === "error" || job.status === "queued" ? 0 : (job.step_progress ?? 0);
  const fraction = job.status === "done" ? 1 : Math.min(1, (current + within) / STEPS.length);
  return { states, current, fraction };
}

export default function PipelineProgress({ job, onRetry }: { job: Job; onRetry?: () => void }) {
  const { states, current, fraction } = pipelineState(job);
  const failed = job.status === "error";
  const running = !failed && job.status !== "done";
  const saved = [
    job.audio_path && states[0] === "done" && "audio",
    states[1] === "done" && "transcript",
  ].filter(Boolean) as string[];

  return (
    <div className="rounded-xl bg-slate-50/80 p-4 ring-1 ring-slate-200/70">
      <ol className="flex items-start">
        {STEPS.map((step, i) => {
          const st = states[i];
          const Icon = step.icon;
          return (
            <li key={step.key} className="flex flex-1 items-start last:flex-none">
              <div className="flex w-20 flex-col items-center text-center sm:w-28">
                <span
                  className={`relative flex h-10 w-10 items-center justify-center rounded-full transition-colors duration-500 ${
                    st === "done"
                      ? "bg-emerald-500 text-white shadow-md shadow-emerald-500/25"
                      : st === "active"
                        ? "bg-white text-sky-600 ring-2 ring-sky-500"
                        : st === "error"
                          ? "bg-red-500 text-white shadow-md shadow-red-500/25"
                          : "bg-white text-slate-400 ring-1 ring-slate-300"
                  }`}
                >
                  {st === "active" && <span className="absolute inset-0 animate-ping rounded-full ring-2 ring-sky-400/60" />}
                  {st === "done" ? <CheckIcon /> : st === "error" ? <CrossIcon /> : <Icon />}
                </span>
                <span
                  className={`mt-2 text-xs font-semibold sm:text-sm ${
                    st === "pending" ? "text-slate-400" : st === "error" ? "text-red-700" : "text-slate-800"
                  }`}
                >
                  {step.label}
                </span>
                <span className="hidden text-[11px] text-slate-500 sm:block">
                  {st === "done" ? "Saved" : st === "active" ? "In progress" : st === "error" ? "Failed" : "Waiting"}
                </span>
              </div>
              {i < STEPS.length - 1 && (
                <div className="mt-5 h-1 flex-1 overflow-hidden rounded-full bg-slate-200">
                  <div
                    className="h-full rounded-full bg-emerald-500 transition-all duration-700"
                    style={{ width: st === "done" ? "100%" : "0%" }}
                  />
                </div>
              )}
            </li>
          );
        })}
      </ol>

      <div className="mt-4">
        <div className="mb-1.5 flex items-baseline justify-between gap-3 text-sm">
          <span className={`truncate ${failed ? "font-medium text-red-700" : "text-slate-600"}`}>
            {failed
              ? `${STEPS[current]?.label ?? "Pipeline"} failed`
              : job.status === "queued"
                ? "Queued, waiting for the worker"
                : running
                  ? job.progress || STEPS[current]?.active
                  : job.progress}
          </span>
          <span className="shrink-0 font-mono text-xs tabular-nums text-slate-500">{Math.round(fraction * 100)}%</span>
        </div>
        <ProgressBar fraction={fraction} tone={failed ? "error" : job.status === "done" ? "done" : "active"} />
      </div>

      {failed && (
        <div className="mt-4 rounded-lg bg-red-50 p-3 text-sm text-red-800 ring-1 ring-red-200">
          <pre className="max-h-40 overflow-auto whitespace-pre-wrap font-sans">{job.error}</pre>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            {onRetry && (
              <button
                onClick={onRetry}
                className="rounded-md bg-red-600 px-3 py-1.5 text-sm font-medium text-white shadow-sm hover:bg-red-700"
              >
                Retry from {STEPS[current]?.label.toLowerCase() ?? "start"}
              </button>
            )}
            {saved.length > 0 && (
              <span className="text-xs text-red-700/80">
                Already saved: {saved.join(" and ")} — they won't be redone.
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

export function ProgressBar({ fraction, tone = "active", thin }: { fraction: number; tone?: "active" | "done" | "error"; thin?: boolean }) {
  const color =
    tone === "error" ? "bg-red-500" : tone === "done" ? "bg-emerald-500" : "bg-gradient-to-r from-sky-500 to-emerald-500";
  return (
    <div className={`${thin ? "h-1" : "h-2"} w-full overflow-hidden rounded-full bg-slate-200`}>
      <div
        className={`relative h-full rounded-full ${color} transition-[width] duration-700 ease-out`}
        style={{ width: `${Math.max(tone === "active" ? 3 : 0, fraction * 100)}%` }}
      >
        {tone === "active" && <span className="progress-shimmer absolute inset-0" />}
      </div>
    </div>
  );
}

/** One-line version for lists: step dots + thin bar. */
export function MiniProgress({ job }: { job: Job }) {
  const { states, fraction, current } = pipelineState(job);
  return (
    <div className="mt-1.5 flex items-center gap-2">
      <div className="flex gap-1">
        {states.map((st, i) => (
          <span
            key={i}
            title={STEPS[i].label}
            className={`h-1.5 w-4 rounded-full ${
              st === "done" ? "bg-emerald-500" : st === "active" ? "animate-pulse bg-sky-500" : st === "error" ? "bg-red-500" : "bg-slate-200"
            }`}
          />
        ))}
      </div>
      <span className={`truncate text-xs ${job.status === "error" ? "text-red-600" : "text-slate-500"}`}>
        {job.status === "error" ? `${STEPS[current]?.label ?? "Pipeline"} failed` : job.progress || "Queued"}
        {job.status !== "error" && ` · ${Math.round(fraction * 100)}%`}
      </span>
    </div>
  );
}

function svg(path: React.ReactNode) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5">
      {path}
    </svg>
  );
}
function DownloadIcon() {
  return svg(<><path d="M12 3v12" /><path d="m7 10 5 5 5-5" /><path d="M5 21h14" /></>);
}
function WaveIcon() {
  return svg(<><path d="M4 10v4" /><path d="M8 6v12" /><path d="M12 3v18" /><path d="M16 7v10" /><path d="M20 10v4" /></>);
}
function ListIcon() {
  return svg(<><path d="M9 6h11" /><path d="M9 12h11" /><path d="M9 18h11" /><path d="m3 6 1 1 2-2" /><path d="m3 12 1 1 2-2" /><path d="m3 18 1 1 2-2" /></>);
}
function CheckIcon() {
  return svg(<path d="m5 12 5 5L20 7" />);
}
function CrossIcon() {
  return svg(<><path d="M18 6 6 18" /><path d="m6 6 12 12" /></>);
}
