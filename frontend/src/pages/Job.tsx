import { useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, finalVerdict, fmtTime, TOPIC_LABEL, TOPICS, type JobDetail, type Segment, type Topic, type VerdictValue } from "../api";
import ClaimCard from "../components/ClaimCard";
import ModelSelect from "../components/ModelSelect";
import VerdictBadge, { VERDICT_STYLE } from "../components/VerdictBadge";
import { usePolling, useProviders } from "../hooks";
import PipelineProgress from "../components/PipelineProgress";
import { PlatformBadge, StatusPill } from "./Home";

const SPEAKER_COLORS = [
  "bg-sky-400/15 text-sky-300",
  "bg-violet-400/15 text-violet-300",
  "bg-amber-400/15 text-amber-300",
  "bg-rose-400/15 text-rose-300",
  "bg-teal-400/15 text-teal-300",
  "bg-indigo-400/15 text-indigo-300",
];

type Filter = "all" | "checkable" | "checked" | "unchecked";

function isBusy(d: JobDetail | null) {
  if (!d) return true;
  if (!["done", "error"].includes(d.job.status)) return true;
  return d.claims.some((c) => c.checks.some((k) => [k.status, k.defense?.status].some((x) => x === "pending" || x === "running")));
}

/** Merge consecutive segments of the same speaker into paragraphs. */
function paragraphs(segments: Segment[]) {
  const out: { speaker: string | null; start: number; text: string }[] = [];
  for (const s of segments) {
    const last = out[out.length - 1];
    if (last && last.speaker === s.speaker && s.start - last.start < 60) last.text += (s.speaker === "POST" ? "\n" : " ") + s.text;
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
  const { providers, extractModel: defaultExtractModel, checkModel, setCheckModel } = useProviders();
  const [filter, setFilter] = useState<Filter>("checkable");
  const [showHidden, setShowHidden] = useState(false);
  /** Selected topic tags; empty = all claims. A claim matches if it has any selected topic. */
  const [topics, setTopics] = useState<Topic[]>([]);
  const [extractModel, setExtractModel] = useState("");
  const [whisperModel, setWhisperModel] = useState("");
  const [redoError, setRedoError] = useState("");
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
    s === "CAPTION" ? "bg-line text-ink" : s ? SPEAKER_COLORS[speakers.indexOf(s) % SPEAKER_COLORS.length] : "bg-raised";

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
        <mark className="rounded bg-amber-300/30 px-0.5 text-amber-100">{text.slice(range[0], range[1])}</mark>
        {text.slice(range[1])}
      </>
    );
  };
  const paraClass = (para: number) =>
    `-mx-2 rounded-lg px-2 py-1 transition-colors duration-500 ${focus?.para === para ? "bg-amber-400/10 ring-1 ring-amber-400/30" : ""}`;

  if (error && !data) return <p className="text-red-300">{error}</p>;
  if (!data)
    return (
      <div className="space-y-5" aria-busy="true" aria-label="Loading video">
        <div className="card h-28 animate-pulse" />
        <div className="grid gap-5 lg:grid-cols-5">
          <div className="card h-96 animate-pulse lg:col-span-3" />
          <div className="card h-96 animate-pulse lg:col-span-2" />
        </div>
      </div>
    );
  const { job, segments, claims } = data;
  const isPost = !job.audio_path && (!!job.step || segments.length > 0);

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
    const l = latest(c);
    const v = l && finalVerdict(l);
    if (v && !c.hidden) acc[v] = (acc[v] ?? 0) + 1;
    return acc;
  }, {});

  const redoExtractModel = extractModel || job.extraction_model || defaultExtractModel;
  const redo = async (step: "download" | "transcribe" | "extract") => {
    const checks = claims.reduce((n, c) => n + c.checks.length, 0);
    if (checks && !confirm(`This replaces all claims and deletes their ${checks} check(s). Continue?`)) return;
    try {
      await api.redoStep(id, step, {
        transcription_model: whisperModel.trim() || undefined,
        extraction_model: redoExtractModel || undefined,
      });
      setRedoError("");
      setWhisperModel("");
    } catch (e) {
      setRedoError((e as Error).message);
    }
    refresh();
  };
  const redoButton = (step: "download" | "transcribe" | "extract", label: string, enabled = true) => (
    <button
      onClick={() => redo(step)}
      disabled={!enabled}
      className="btn btn-ghost"
    >
      {label}
    </button>
  );

  return (
    <div className="space-y-5">
      <div>
        <Link to="/" className="mb-3 inline-block text-sm text-muted hover:text-ink hover:underline">Back to all checks</Link>
        <div className="flex flex-wrap items-start gap-3">
          <div className="min-w-0 flex-1">
            <div className="mb-1.5 flex items-center gap-2">
              <PlatformBadge platform={job.platform} />
              {job.url && (
                <a href={job.url} target="_blank" rel="noreferrer" className="truncate text-sm text-faint hover:text-ink hover:underline">
                  {job.url}
                </a>
              )}
            </div>
            <h1 className="text-xl font-semibold leading-tight sm:text-2xl">{job.title || "Untitled"}</h1>
            <div className="mt-1 text-sm text-muted">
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
          <div className="mt-4 flex flex-wrap items-start gap-3 rounded-lg bg-amber-400/10 p-3 text-sm text-amber-300 ring-1 ring-amber-400/30">
            <pre className="min-w-0 flex-1 basis-64 whitespace-pre-wrap break-words font-sans">{job.error}</pre>
            <button
              onClick={() => api.retryJob(id).then(refresh)}
              title={`${isPost ? "Reads the saved post" : "Re-runs transcription with the saved audio"}, then extracts claims again`}
              className="btn btn-ghost"
            >
              {isPost ? "Read again" : "Re-transcribe"}
            </button>
          </div>
        )}
        {(job.status === "done" || job.status === "error") && (
          <details className="mt-4 text-sm text-muted open:rounded-xl open:border open:border-line open:bg-surface open:p-4">
            <summary className="cursor-pointer font-medium">Redo a step</summary>
            <p className="mt-2 text-muted">
              The steps after it run again too, with the models chosen here. New claims replace the current claims and their checks.
            </p>
            <div className="mt-3 grid items-center gap-2 sm:grid-cols-[10rem_minmax(0,20rem)]">
              {redoButton("download", "Download")}
              <span className="text-faint">{job.platform === "recording" ? "Converts the recording again" : "Fetches the link again"}</span>
              {redoButton("transcribe", isPost ? "Read post" : "Transcribe", !!job.audio_path || !!job.step)}
              {isPost ? <span className="text-faint">Reads the text and images again</span> : <input
                list="whisper-models"
                aria-label="Whisper model"
                value={whisperModel}
                onChange={(e) => setWhisperModel(e.target.value)}
                placeholder={job.transcription_model || providers?.transcription}
                title="Pick a Whisper model or enter a Hugging Face repo in faster-whisper format. Empty keeps the model shown."
                className="field min-w-0"
              />}
              <datalist id="whisper-models">
                {providers?.transcription_models.map((m) => <option key={m} value={m} />)}
              </datalist>
              {redoButton("extract", "Extract claims", segments.length > 0 || job.step === "transcribe" || job.step === "extract")}
              <ModelSelect value={redoExtractModel} onChange={setExtractModel} />
            </div>
            {redoError && <p role="alert" className="mt-2 text-red-300">{redoError}</p>}
          </details>
        )}
        {Object.keys(summary).length > 0 && (
          <div className="mt-4 flex flex-wrap gap-x-4 gap-y-2">
            {(Object.keys(VERDICT_STYLE) as VerdictValue[])
              .filter((v) => summary[v])
              .map((v) => (
                <span key={v} className="flex items-center gap-1 text-sm text-muted">
                  <VerdictBadge verdict={v} /> × {summary[v]}
                </span>
              ))}
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-5">
        <section className="lg:col-span-3">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
            <h2 className="text-lg font-semibold">Claims ({claims.filter((c) => !c.hidden).length})</h2>
            <label className="flex min-w-0 max-w-full items-center gap-2 text-sm text-muted">
              <span className="shrink-0">Check with</span>
              <ModelSelect value={checkModel} onChange={setCheckModel} className="max-w-80" />
            </label>
          </div>
          <div className="mb-3 flex flex-wrap items-center gap-2">
            {(["checkable", "unchecked", "checked", "all"] as Filter[]).map((f) => (
              <button
                key={f}
                onClick={() => setFilter(f)}
                aria-pressed={filter === f}
                className={`chip capitalize ${filter === f ? "chip-on" : ""}`}
              >
                {f}
              </button>
            ))}
            <label className="ml-1 flex items-center gap-2 text-sm text-muted">
              <input type="checkbox" checked={showHidden} onChange={(e) => setShowHidden(e.target.checked)} /> Show hidden
            </label>
          </div>
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <span className="text-sm text-muted">Topics</span>
            <button
              onClick={() => setTopics([])}
              aria-pressed={topics.length === 0}
              className={`chip ${topics.length === 0 ? "chip-on" : ""}`}
            >
              All
            </button>
            {TOPICS.map((t) => {
              const on = topics.includes(t);
              const n = topicCount(t);
              if (n === 0 && !on) return null;
              return (
                <button
                  key={t}
                  onClick={() => toggleTopic(t)}
                  aria-pressed={on}
                  className={`chip ${on ? "chip-on" : ""}`}
                >
                  {TOPIC_LABEL[t]} <span className="text-xs opacity-60">{n}</span>
                </button>
              );
            })}
          </div>
          <div className="space-y-3">
            {visible.map((c) => (
              <ClaimCard key={c.id} claim={c} speakerColor={speakerColor} onChange={refresh} onSeek={isPost ? undefined : seek} onLocate={() => locate(c)} />
            ))}
            {job.status !== "done" && job.status !== "error" && claims.length === 0 && (
              <div className="card p-6 text-center text-sm text-muted">Claims will appear here once extraction finishes.</div>
            )}
            {job.status === "done" && visible.length === 0 && (
              <p className="card border-dashed p-6 text-center text-sm text-muted">No claims match these filters. Choose “all” and clear the topics to see everything.</p>
            )}
          </div>
        </section>

        <section className="lg:sticky lg:top-20 lg:col-span-2 lg:self-start">
          <h2 className="mb-3 text-lg font-semibold">{isPost ? "Post" : "Transcript"}</h2>
          <div ref={transcriptRef} className="card max-h-[75vh] scroll-mt-20 space-y-3 overflow-y-auto p-4 text-sm lg:max-h-[calc(100vh-12rem)]">
            {job.description && (
              <div data-para={-2} className={paraClass(-2)}>
                <span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${speakerColor("CAPTION")}`}>CAPTION</span>
                <p className="mt-1 whitespace-pre-line text-muted">{renderText(job.description, -2)}</p>
              </div>
            )}
            {paras.map((p, i) => (
              <div key={i} data-para={i} className={paraClass(i)}>
                <div className="flex items-center gap-2">
                  <span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${speakerColor(p.speaker)}`}>{p.speaker ?? "Speaker"}</span>
                  {!isPost && <button onClick={() => seek(p.start)} className="cursor-pointer text-xs tabular-nums text-faint hover:text-accent-strong">{fmtTime(p.start)}</button>}
                </div>
                <p className="mt-1 whitespace-pre-line leading-relaxed text-ink">{renderText(p.text, i)}</p>
              </div>
            ))}
            {!segments.length && (
              <p className="text-faint">{job.status === "error" ? "No transcript was saved." : "Transcript will appear here after transcription."}</p>
            )}
          </div>
        </section>
      </div>
      {job.audio_path && (
        <div className="sticky bottom-3 z-10 rounded-xl border border-line bg-raised p-2 shadow-lg shadow-black/40">
          <audio ref={audioRef} src={`/api/jobs/${id}/audio`} controls aria-label="Audio" className="h-10 w-full" />
        </div>
      )}
    </div>
  );
}
