import { useMemo, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { api, fmtTime, TOPIC_LABEL, TOPIC_STYLE, TOPICS, type JobDetail, type Segment, type Topic, type VerdictValue } from "../api";
import ClaimCard from "../components/ClaimCard";
import ModelSelect from "../components/ModelSelect";
import VerdictBadge, { VERDICT_STYLE } from "../components/VerdictBadge";
import { usePolling, useProviders } from "../hooks";
import PipelineProgress from "../components/PipelineProgress";
import { PlatformBadge, StatusPill } from "./Home";

const SPEAKER_COLORS = [
  "bg-sky-100 text-sky-800",
  "bg-violet-100 text-violet-800",
  "bg-amber-100 text-amber-800",
  "bg-rose-100 text-rose-800",
  "bg-teal-100 text-teal-800",
  "bg-indigo-100 text-indigo-800",
];

type Filter = "all" | "checkable" | "checked" | "unchecked";

function isBusy(d: JobDetail | null) {
  if (!d) return true;
  if (!["done", "error"].includes(d.job.status)) return true;
  return d.claims.some((c) => c.checks.some((k) => k.status === "pending" || k.status === "running"));
}

/** Merge consecutive segments of the same speaker into paragraphs. */
function paragraphs(segments: Segment[]) {
  const out: { speaker: string | null; start: number; text: string }[] = [];
  for (const s of segments) {
    const last = out[out.length - 1];
    if (last && last.speaker === s.speaker && s.start - last.start < 60) last.text += " " + s.text;
    else out.push({ speaker: s.speaker, start: s.start, text: s.text });
  }
  return out;
}

const norm = (s: string) => s.toLowerCase().replace(/[“”"„«»…]/g, "").replace(/\s+/g, " ").trim();

/** Locate a claim's quote inside a paragraph: [start, end) char range in the raw text, or null. */
function findQuote(text: string, quote: string): [number, number] | null {
  const q = norm(quote).replace(/^[\s.,;:!?-]+|[\s.,;:!?-]+$/g, "");
  if (q.length < 8) return null;
  const lower = text.toLowerCase();
  let i = lower.indexOf(q);
  if (i >= 0) return [i, i + q.length];
  // Quotes are often trimmed or lightly reworded: fall back to the first few words.
  const head = q.split(" ").slice(0, 6).join(" ");
  if (head.length < 12) return null;
  i = lower.indexOf(head);
  return i >= 0 ? [i, i + head.length] : null;
}

/** Pick the transcript paragraph a claim came from: quote match (nearest to timestamp), else timestamp. */
function locateClaim(paras: { start: number; text: string }[], quote: string, ts: number | null) {
  const hits = quote ? paras.map((p, i) => (findQuote(p.text, quote) ? i : -1)).filter((i) => i >= 0) : [];
  if (hits.length) {
    if (ts == null) return hits[0];
    return hits.reduce((a, b) => (Math.abs(paras[b].start - ts) < Math.abs(paras[a].start - ts) ? b : a));
  }
  if (ts == null) return -1;
  let idx = -1;
  paras.forEach((p, i) => {
    if (p.start <= ts + 0.5) idx = i;
  });
  return idx === -1 && paras.length ? 0 : idx;
}

export default function JobPage() {
  const id = Number(useParams().id);
  const { data, error, refresh } = usePolling(() => api.getJob(id), 2000, isBusy, [id]);
  const { extractModel: defaultExtractModel } = useProviders();
  const [filter, setFilter] = useState<Filter>("checkable");
  const [showHidden, setShowHidden] = useState(false);
  /** Selected topic tags; empty = all claims. A claim matches if it has any selected topic. */
  const [topics, setTopics] = useState<Topic[]>([]);
  const [extractModel, setExtractModel] = useState("");
  const audioRef = useRef<HTMLAudioElement>(null);
  const transcriptRef = useRef<HTMLDivElement>(null);
  /** Highlighted transcript paragraph (-2 = caption/description) plus the quote to mark in it. */
  const [focus, setFocus] = useState<{ para: number; quote: string } | null>(null);
  const paras = useMemo(() => paragraphs(data?.segments ?? []), [data?.segments]);

  const speakers = useMemo(() => {
    const set = new Set<string>();
    data?.segments.forEach((s) => s.speaker && set.add(s.speaker));
    data?.claims.forEach((c) => c.speaker && set.add(c.speaker));
    return [...set];
  }, [data]);
  const speakerColor = (s: string | null) =>
    s === "CAPTION" ? "bg-slate-200 text-slate-700" : s ? SPEAKER_COLORS[speakers.indexOf(s) % SPEAKER_COLORS.length] : "bg-slate-100";

  const seek = (t: number) => {
    if (audioRef.current) {
      audioRef.current.currentTime = t;
      audioRef.current.play();
    }
  };

  const locate = (c: { speaker: string | null; quote: string; text: string; timestamp: number | null }) => {
    const box = transcriptRef.current;
    if (!box) return;
    const fromCaption = c.speaker === "CAPTION" && !!data?.job.description;
    const para = fromCaption ? -2 : locateClaim(paras, c.quote || c.text, c.timestamp);
    if (para === -1) return;
    setFocus({ para, quote: c.quote || c.text });
    const el = box.querySelector<HTMLElement>(`[data-para="${para}"]`);
    if (!el) return;
    // Bring the transcript panel on screen (stacked layout on small screens), then scroll inside it.
    const r = box.getBoundingClientRect();
    if (r.bottom < 0 || r.top > window.innerHeight) box.scrollIntoView({ behavior: "smooth", block: "start" });
    const top = el.getBoundingClientRect().top - r.top + box.scrollTop - box.clientHeight / 4;
    box.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
  };

  const renderText = (text: string, para: number) => {
    const range = focus?.para === para ? findQuote(text, focus.quote) : null;
    if (!range) return text;
    return (
      <>
        {text.slice(0, range[0])}
        <mark className="rounded bg-amber-200/80 px-0.5 text-slate-900">{text.slice(range[0], range[1])}</mark>
        {text.slice(range[1])}
      </>
    );
  };
  const paraClass = (para: number) =>
    `-mx-2 rounded-lg px-2 py-1 transition-colors duration-500 ${focus?.para === para ? "bg-amber-50 ring-1 ring-amber-200" : ""}`;

  if (error && !data) return <p className="text-red-600">{error}</p>;
  if (!data) return <p className="text-slate-500">Loading…</p>;
  const { job, segments, claims } = data;

  const latest = (c: (typeof claims)[number]) => c.checks.find((k) => k.status === "done");
  const topicCount = (t: Topic) => claims.filter((c) => !c.hidden && (c.topics ?? []).includes(t)).length;
  const toggleTopic = (t: Topic) => setTopics((cur) => (cur.includes(t) ? cur.filter((x) => x !== t) : [...cur, t]));
  const visible = claims.filter((c) => {
    if (c.hidden && !showHidden) return false;
    if (topics.length && !topics.some((t) => (c.topics ?? []).includes(t))) return false;
    if (filter === "checkable") return c.checkable;
    if (filter === "checked") return !!latest(c);
    if (filter === "unchecked") return c.checkable && !latest(c);
    return true;
  });
  const summary = claims.reduce<Partial<Record<VerdictValue, number>>>((acc, c) => {
    const v = latest(c)?.verdict;
    if (v && !c.hidden) acc[v] = (acc[v] ?? 0) + 1;
    return acc;
  }, {});

  const reextract = async () => {
    await api.reextract(id, extractModel || undefined);
    refresh();
  };

  return (
    <div className="space-y-5">
      <div className="card p-5 sm:p-6">
        <div className="flex flex-wrap items-start gap-3">
          <div className="min-w-0 flex-1">
            <div className="mb-1.5 flex items-center gap-2">
              <PlatformBadge platform={job.platform} />
              <a href={job.url} target="_blank" rel="noreferrer" className="truncate text-xs text-slate-400 hover:text-sky-700 hover:underline">
                {job.url}
              </a>
            </div>
            <h1 className="text-xl font-semibold leading-tight sm:text-2xl">{job.title || "Untitled"}</h1>
            <div className="mt-1 text-sm text-slate-500">
              {[job.uploader, fmtTime(job.duration), job.language?.toUpperCase()].filter(Boolean).join(" · ")}
            </div>
          </div>
          <StatusPill job={job} />
        </div>
        {job.status !== "done" && (
          <div className="mt-5">
            <PipelineProgress job={job} onRetry={() => api.retryJob(id).then(refresh)} />
          </div>
        )}
        {job.status === "done" && job.error && (
          <div className="mt-4 flex flex-wrap items-start gap-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900 ring-1 ring-amber-200">
            <pre className="min-w-0 flex-1 whitespace-pre-wrap font-sans">{job.error}</pre>
            <button
              onClick={() => api.retryJob(id).then(refresh)}
              title="Re-runs transcription with the saved audio, then extracts claims again"
              className="rounded-md bg-amber-600 px-3 py-1.5 font-medium text-white shadow-sm hover:bg-amber-700"
            >
              Re-transcribe
            </button>
          </div>
        )}
        {job.audio_path && <audio ref={audioRef} src={`/api/jobs/${id}/audio`} controls className="mt-4 h-10 w-full" />}
        {Object.keys(summary).length > 0 && (
          <div className="mt-4 flex flex-wrap gap-2 border-t border-slate-100 pt-4">
            {(Object.keys(VERDICT_STYLE) as VerdictValue[])
              .filter((v) => summary[v])
              .map((v) => (
                <span key={v} className="flex items-center gap-1 text-sm text-slate-600">
                  <VerdictBadge verdict={v} /> × {summary[v]}
                </span>
              ))}
          </div>
        )}
      </div>

      <div className="grid gap-5 lg:grid-cols-5">
        <section className="lg:col-span-3">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <h2 className="mr-auto text-lg font-semibold">Claims ({claims.filter((c) => !c.hidden).length})</h2>
            {(["checkable", "unchecked", "checked", "all"] as Filter[]).map((f) => (
              <button
                key={f}
                onClick={() => setFilter(f)}
                className={`rounded-lg px-2.5 py-1 text-sm capitalize transition ${filter === f ? "bg-slate-900 text-white shadow-sm" : "bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-50"}`}
              >
                {f}
              </button>
            ))}
            <label className="flex items-center gap-1 text-sm text-slate-500">
              <input type="checkbox" checked={showHidden} onChange={(e) => setShowHidden(e.target.checked)} /> hidden
            </label>
          </div>
          <div className="mb-3 flex flex-wrap items-center gap-1.5 text-sm">
            <span className="mr-1 text-xs font-medium uppercase tracking-wide text-slate-400">Topics</span>
            <button
              onClick={() => setTopics([])}
              className={`rounded-full px-2.5 py-0.5 transition ${topics.length === 0 ? "bg-slate-900 text-white shadow-sm" : "bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-50"}`}
            >
              All
            </button>
            {TOPICS.map((t) => {
              const on = topics.includes(t);
              const n = topicCount(t);
              return (
                <button
                  key={t}
                  onClick={() => toggleTopic(t)}
                  disabled={n === 0 && !on}
                  className={`rounded-full px-2.5 py-0.5 transition disabled:cursor-default disabled:opacity-40 ${on ? `${TOPIC_STYLE[t]} ring-2 ring-current` : "bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-50"}`}
                >
                  {TOPIC_LABEL[t]} <span className="text-xs opacity-60">{n}</span>
                </button>
              );
            })}
          </div>
          <div className="space-y-3">
            {visible.map((c) => (
              <ClaimCard key={c.id} claim={c} speakerColor={speakerColor} onChange={refresh} onSeek={seek} onLocate={() => locate(c)} />
            ))}
            {job.status !== "done" && job.status !== "error" && claims.length === 0 && (
              <div className="card p-6 text-center text-sm text-slate-500">Claims will appear here once extraction finishes.</div>
            )}
            {job.status === "done" && visible.length === 0 && (
              <p className="card border-dashed p-6 text-center text-sm text-slate-500">No claims match this filter.</p>
            )}
          </div>
          {(job.status === "done" || job.status === "error") && (job.step === "transcribe" || job.step === "extract") && (
            <div className="mt-4 flex flex-wrap items-center gap-2 text-sm text-slate-500">
              Re-extract claims with
              <ModelSelect value={extractModel || job.extraction_model || defaultExtractModel} onChange={setExtractModel} className="max-w-56" />
              <button onClick={reextract} className="rounded-lg bg-white px-3 py-1.5 ring-1 ring-slate-300 hover:bg-slate-100">
                Re-extract (replaces claims)
              </button>
            </div>
          )}
        </section>

        <section className="lg:col-span-2">
          <h2 className="mb-3 text-lg font-semibold">Transcript</h2>
          <div ref={transcriptRef} className="card max-h-[75vh] scroll-mt-20 space-y-3 overflow-y-auto p-4 text-sm lg:sticky lg:top-20">
            {job.description && (
              <div data-para={-2} className={paraClass(-2)}>
                <span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${speakerColor("CAPTION")}`}>CAPTION</span>
                <p className="mt-1 whitespace-pre-line text-slate-600">{renderText(job.description, -2)}</p>
              </div>
            )}
            {paras.map((p, i) => (
              <div key={i} data-para={i} className={paraClass(i)}>
                <div className="flex items-center gap-2">
                  <span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${speakerColor(p.speaker)}`}>{p.speaker ?? "Speaker"}</span>
                  <button onClick={() => seek(p.start)} className="font-mono text-xs text-slate-400 hover:text-sky-700">{fmtTime(p.start)}</button>
                </div>
                <p className="mt-1 leading-relaxed text-slate-700">{renderText(p.text, i)}</p>
              </div>
            ))}
            {!segments.length && (
              <p className="text-slate-400">{job.status === "error" ? "No transcript was saved." : "Transcript will appear here after transcription."}</p>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
