import { useState } from "react";
import { api, fmtTime, TOPIC_LABEL, TOPIC_STYLE, TOPICS, type Check, type Claim, type Source, type Tier, type Topic } from "../api";
import { TIER_STYLE } from "./CheckSettings";
import { useProviders } from "../hooks";
import CheckChat from "./CheckChat";
import ModelSelect from "./ModelSelect";
import VerdictBadge, { VERDICT_ACCENT } from "./VerdictBadge";

function CheckResult({ check, onDelete }: { check: Check; onDelete: () => void }) {
  const [showAll, setShowAll] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  if (check.status === "pending" || check.status === "running") {
    return (
      <div className="flex items-center gap-2 text-sm text-slate-500">
        <span className="h-3 w-3 animate-spin rounded-full border-2 border-slate-300 border-t-slate-600" />
        {check.model}: {check.progress || "Waiting"}…
      </div>
    );
  }
  if (check.status === "error") {
    return (
      <div className="rounded-md bg-red-50 p-2 text-sm text-red-700">
        <span className="font-medium">{check.model} failed:</span> {check.error}
        <button onClick={onDelete} className="ml-2 underline">dismiss</button>
      </div>
    );
  }
  const cited = check.sources.filter((s) => !s.uncited);
  const uncited = check.sources.filter((s) => s.uncited);
  return (
    <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
      <div className="flex flex-wrap items-center gap-2">
        {check.verdict && <VerdictBadge verdict={check.verdict} confidence={check.confidence} />}
        <span className="text-xs text-slate-500">{check.model}</span>
        <button onClick={onDelete} className="ml-auto text-xs text-slate-400 hover:text-red-600">remove</button>
      </div>
      <p className="whitespace-pre-line text-sm text-slate-700">{check.reasoning}</p>
      {cited.length > 0 && (
        <ol className="space-y-1 text-sm">
          {cited.map((s, i) => (
            <li key={i} className="flex gap-2">
              <span className={`mt-0.5 shrink-0 rounded px-1 text-[10px] font-semibold uppercase ${s.kind === "factcheck" ? "bg-violet-100 text-violet-700" : "bg-sky-100 text-sky-700"}`}>
                {s.kind === "factcheck" ? "fact-check" : "web"}
              </span>
              <div className="min-w-0">
                <a href={s.url} target="_blank" rel="noreferrer" className="break-words font-medium text-sky-700 hover:underline">
                  {s.title || s.url}
                </a>
                {s.rating && <span className="ml-1 text-xs text-violet-700">({s.publisher}: {s.rating})</span>}
                <CredBadge s={s} />
                {s.quote && <p className="text-xs text-slate-500">“{s.quote}”</p>}
              </div>
            </li>
          ))}
        </ol>
      )}
      {(uncited.length > 0 || check.queries.length > 0) && (
        <button onClick={() => setShowAll(!showAll)} className="text-xs text-slate-500 underline">
          {showAll ? "hide" : "show"} search queries & {uncited.length} other retrieved sources
        </button>
      )}
      {showAll && (
        <div className="space-y-1 text-xs text-slate-500">
          <div>Queries: {check.queries.map((q) => `“${q}”`).join(", ")}</div>
          <ul className="list-disc pl-4">
            {uncited.map((s, i) => (
              <li key={i}>
                <a href={s.url} target="_blank" rel="noreferrer" className="hover:underline">{s.title || s.url}</a>
                <CredBadge s={s} />
              </li>
            ))}
          </ul>
        </div>
      )}
      <button
        onClick={() => setChatOpen(!chatOpen)}
        className="text-xs font-medium text-sky-700 hover:underline"
      >
        {chatOpen ? "hide chat" : "Discuss this check"}
      </button>
      {chatOpen && <CheckChat checkId={check.id} model={check.model} />}
    </div>
  );
}

export default function ClaimCard({
  claim,
  speakerColor,
  onChange,
  onSeek,
  onLocate,
}: {
  claim: Claim;
  speakerColor: (s: string | null) => string;
  onChange: () => void;
  onSeek: (t: number) => void;
  /** Scroll the transcript to where this claim was made. */
  onLocate?: () => void;
}) {
  const { checkModel, setCheckModel } = useProviders();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(claim.text);
  const [topics, setTopics] = useState<Topic[]>(claim.topics ?? []);
  const [err, setErr] = useState<string | null>(null);
  const running = claim.checks.some((c) => c.status === "pending" || c.status === "running");
  const verdict = claim.checks.find((c) => c.status === "done")?.verdict;

  const run = async () => {
    setErr(null);
    try {
      await api.checkClaim(claim.id, checkModel);
      onChange();
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  const save = async () => {
    await api.patchClaim(claim.id, { text, topics });
    setEditing(false);
    onChange();
  };

  return (
    <div
      className={`card border-l-4 p-4 transition hover:shadow-md ${claim.hidden ? "opacity-50" : ""} ${
        !claim.checkable ? "border-dashed" : ""
      } ${verdict ? VERDICT_ACCENT[verdict] : "border-l-slate-200"}`}
    >
      <div className="mb-2 flex flex-wrap items-center gap-2 text-xs">
        {claim.speaker && (
          <span className={`rounded px-1.5 py-0.5 font-semibold ${speakerColor(claim.speaker)}`}>{claim.speaker}</span>
        )}
        {claim.timestamp != null && (
          <button onClick={() => onSeek(claim.timestamp!)} className="font-mono text-slate-500 hover:text-sky-700">
            {fmtTime(claim.timestamp)}
          </button>
        )}
        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">{claim.category}</span>
        {!editing &&
          (claim.topics ?? []).map((t) => (
            <span key={t} className={`rounded px-1.5 py-0.5 font-medium ${TOPIC_STYLE[t] ?? "bg-slate-100 text-slate-600"}`}>
              {TOPIC_LABEL[t] ?? t}
            </span>
          ))}
        {!claim.checkable && <span className="rounded bg-slate-100 px-1.5 py-0.5 italic text-slate-500">opinion / not checkable</span>}
        <div className="ml-auto flex gap-2 text-slate-400">
          <button className="hover:text-slate-700" onClick={() => { if (!editing) { setText(claim.text); setTopics(claim.topics ?? []); } setEditing(!editing); }}>edit</button>
          <button className="hover:text-slate-700" onClick={() => api.patchClaim(claim.id, { hidden: !claim.hidden }).then(onChange)}>
            {claim.hidden ? "unhide" : "hide"}
          </button>
        </div>
      </div>

      {editing ? (
        <div className="mb-2 space-y-2">
          <div className="flex gap-2">
            <textarea value={text} onChange={(e) => setText(e.target.value)} className="flex-1 rounded border border-slate-300 p-2 text-sm" rows={2} />
            <button onClick={save} className="self-start rounded bg-slate-900 px-3 py-1.5 text-sm text-white">Save</button>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-slate-500">Topics:</span>
            {TOPICS.map((t) => {
              const on = topics.includes(t);
              return (
                <button
                  key={t}
                  type="button"
                  onClick={() => setTopics(on ? topics.filter((x) => x !== t) : [...topics, t])}
                  className={`rounded px-1.5 py-0.5 font-medium transition ${on ? TOPIC_STYLE[t] : "bg-white text-slate-400 ring-1 ring-slate-200 hover:text-slate-600"}`}
                >
                  {TOPIC_LABEL[t]}
                </button>
              );
            })}
          </div>
        </div>
      ) : (
        <button
          type="button"
          onClick={onLocate}
          title="Show in transcript"
          className="block w-full cursor-pointer text-left font-medium leading-snug decoration-slate-300 underline-offset-4 hover:text-sky-800 hover:underline"
        >
          {claim.text}
        </button>
      )}
      {claim.quote && claim.quote !== claim.text && (
        <p className="mt-1 text-sm italic text-slate-500">“{claim.quote}”</p>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <ModelSelect value={checkModel} onChange={setCheckModel} className="max-w-xs" />
        <button
          onClick={run}
          disabled={running}
          className="rounded-lg bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white shadow-sm shadow-emerald-600/20 hover:bg-emerald-700 disabled:opacity-50"
        >
          {claim.checks.length ? "Check again" : "Check claim"}
        </button>
        {err && <span className="text-sm text-red-600">{err}</span>}
      </div>

      {claim.checks.length > 0 && (
        <div className="mt-3 space-y-2">
          {claim.checks.map((c) => (
            <CheckResult key={c.id} check={c} onDelete={() => api.deleteCheck(c.id).then(onChange)} />
          ))}
        </div>
      )}
    </div>
  );
}

function domainOf(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

/** Reliability badge + inline control to put the source's domain on the user's source list. */
function CredBadge({ s }: { s: Source }) {
  const [open, setOpen] = useState(false);
  const [flagged, setFlagged] = useState<Tier | null>(null);
  const [err, setErr] = useState("");
  const tier: Tier = flagged ?? s.credibility ?? "unknown";
  const domain = domainOf(s.url);
  if (s.kind === "factcheck" || !domain) return null;

  const flag = async (t: Tier) => {
    setErr("");
    try {
      await api.addSource(domain, t, t === "low" ? "flagged from a check" : "marked trusted from a check");
      setFlagged(t);
      setOpen(false);
    } catch (e) {
      setErr(String((e as Error).message || e));
    }
  };

  return (
    <span className="ml-1 inline-flex flex-wrap items-center gap-1 align-middle">
      {(tier !== "unknown" || s.copies) ? (
        <span title={s.credibility_reason} className={`rounded px-1 text-[10px] font-semibold uppercase ${TIER_STYLE[tier]}`}>
          {tier === "low" ? "propaganda / unreliable" : tier === "high" ? "trusted" : "unrated"}
          {s.copies ? ` · +${s.copies} copies` : ""}
        </span>
      ) : null}
      {flagged ? (
        <span className="text-[10px] text-slate-400">saved, applies to the next check</span>
      ) : open ? (
        <>
          {tier !== "low" && <button onClick={() => flag("low")} className="rounded bg-red-50 px-1 text-[10px] font-medium text-red-700 hover:bg-red-100">flag {domain} as propaganda</button>}
          {tier !== "high" && <button onClick={() => flag("high")} className="rounded bg-emerald-50 px-1 text-[10px] font-medium text-emerald-700 hover:bg-emerald-100">mark trusted</button>}
          <button onClick={() => setOpen(false)} className="text-[10px] text-slate-400">cancel</button>
        </>
      ) : (
        <button onClick={() => setOpen(true)} title="Rate this source" className="text-[10px] text-slate-400 hover:text-slate-700">rate source</button>
      )}
      {err && <span className="text-[10px] text-red-600">{err}</span>}
    </span>
  );
}
