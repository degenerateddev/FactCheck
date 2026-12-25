import { useState } from "react";
import { api, DEFENSIBLE, finalVerdict, fmtTime, TOPIC_LABEL, TOPIC_STYLE, TOPICS, type Check, type Claim, type Defense, type Source, type Tier, type Topic } from "../api";
import { TIER_STYLE } from "./CheckSettings";
import { useProviders } from "../hooks";
import CheckChat from "./CheckChat";
import VerdictBadge, { VERDICT_ACCENT } from "./VerdictBadge";

function SourceList({ sources }: { sources: Source[] }) {
  if (!sources.length) return null;
  return (
    <ol className="space-y-2.5 text-sm">
      {sources.map((s, i) => (
        <li key={i} className="flex gap-2">
          <span className={`mt-0.5 shrink-0 self-start rounded px-1 text-[11px] font-semibold uppercase ${s.kind === "factcheck" ? "bg-violet-400/15 text-violet-300" : "bg-sky-400/15 text-sky-300"}`}>
            {s.kind === "factcheck" ? "fact-check" : "web"}
          </span>
          <div className="min-w-0">
            <a href={s.url} target="_blank" rel="noreferrer" className="break-words font-medium text-sky-300 hover:underline">
              {s.title || s.url}
            </a>
            {s.rating && <span className="ml-1 text-xs text-violet-300">({s.publisher}: {s.rating})</span>}
            <CredBadge s={s} />
            {s.quote && <p className="text-xs text-muted">“{s.quote}”</p>}
          </div>
        </li>
      ))}
    </ol>
  );
}

/** The speaker's lawyer and the judge's final ruling. */
function DefenseResult({ defense, original }: { defense: Defense; original: Check["verdict"] }) {
  if (defense.status === "pending" || defense.status === "running") {
    return (
      <div className="flex items-center gap-2 text-sm text-muted">
        <span className="h-3 w-3 animate-spin rounded-full border-2 border-line border-t-ink" />
        Defense ({defense.model}): {defense.progress || "Waiting"}…
      </div>
    );
  }
  if (defense.status === "error") {
    return (
      <div className="rounded-md bg-red-400/10 p-2 text-sm text-red-300">
        <span className="font-medium">Defense ({defense.model}) failed:</span> {defense.error}
      </div>
    );
  }
  const sources = defense.sources ?? [];
  return (
    <div className="space-y-3 rounded-lg bg-raised/50 p-3 ring-1 ring-line">
      <h4 className="text-sm font-semibold">Defense <span className="font-normal text-muted">· the speaker's lawyer, {defense.model}</span></h4>
      <p className="max-w-[75ch] whitespace-pre-line text-sm leading-relaxed text-ink">{defense.argument}</p>
      <SourceList sources={sources.filter((s) => !s.uncited)} />
      <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
        <span className="text-sm font-semibold">Final verdict</span>
        {original && <VerdictBadge verdict={original} />}
        <span aria-label="becomes" className="text-muted">→</span>
        {defense.verdict && <VerdictBadge verdict={defense.verdict} confidence={defense.confidence} />}
      </div>
      <p className="max-w-[75ch] whitespace-pre-line text-sm leading-relaxed text-ink">{defense.reasoning}</p>
    </div>
  );
}

function CheckResult({ check, onDelete }: { check: Check; onDelete: () => void }) {
  const [showAll, setShowAll] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  if (check.status === "pending" || check.status === "running") {
    return (
      <div className="flex items-center gap-2 text-sm text-muted">
        <span className="h-3 w-3 animate-spin rounded-full border-2 border-line border-t-ink" />
        {check.model}: {check.progress || "Waiting"}…
      </div>
    );
  }
  if (check.status === "error") {
    return (
      <div className="rounded-md bg-red-400/10 p-2 text-sm text-red-300">
        <span className="font-medium">{check.model} failed:</span> {check.error}
        <button onClick={onDelete} className="ml-2 underline">dismiss</button>
      </div>
    );
  }
  const cited = check.sources.filter((s) => !s.uncited);
  const uncited = check.sources.filter((s) => s.uncited);
  return (
    <div className="space-y-3 border-t border-line pt-4">
      <div className="flex flex-wrap items-center gap-2">
        {check.verdict && <VerdictBadge verdict={check.verdict} confidence={check.confidence} />}
        <span className="text-xs text-muted">{check.model}</span>
        <button onClick={onDelete} className="ml-auto text-xs text-faint hover:text-red-300">Remove check</button>
      </div>
      <p className="max-w-[75ch] whitespace-pre-line text-sm leading-relaxed text-ink">{check.reasoning}</p>
      <SourceList sources={cited} />
      {(uncited.length > 0 || check.queries.length > 0) && (
        <button onClick={() => setShowAll(!showAll)} className="mr-3 cursor-pointer text-xs text-muted underline hover:text-ink">
          {showAll ? "Hide" : "Show"} search queries & {uncited.length} other retrieved sources
        </button>
      )}
      {showAll && (
        <div className="space-y-1 text-xs text-muted">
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
      {check.defense && <DefenseResult defense={check.defense} original={check.verdict} />}
      <button
        onClick={() => setChatOpen(!chatOpen)}
        className="btn btn-ghost"
      >
        {chatOpen ? "Hide chat" : "Discuss this check"}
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
  /** Missing for posts, which have no timeline */
  onSeek?: (t: number) => void;
  /** Scroll the transcript to where this claim was made. */
  onLocate?: () => void;
}) {
  const { checkModel } = useProviders();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(claim.text);
  const [topics, setTopics] = useState<Topic[]>(claim.topics ?? []);
  const [err, setErr] = useState<string | null>(null);
  const running = claim.checks.some((c) => c.status === "pending" || c.status === "running");
  const latest = claim.checks.find((c) => c.status === "done");
  const verdict = latest && finalVerdict(latest);
  const defending = latest?.defense?.status === "pending" || latest?.defense?.status === "running";

  const run = async () => {
    setErr(null);
    try {
      await api.checkClaim(claim.id, checkModel);
      onChange();
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  const defend = async () => {
    if (!latest) return;
    setErr(null);
    try {
      await api.defendCheck(latest.id, checkModel);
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
      className={`card border-l-4 p-4 sm:p-5 ${claim.hidden ? "opacity-50" : ""} ${
        !claim.checkable ? "border-dashed" : ""
      } ${verdict ? VERDICT_ACCENT[verdict] : "border-l-line"}`}
    >
      {editing ? (
        <div className="mb-2 space-y-2">
          <div className="flex gap-2">
            <textarea value={text} onChange={(e) => setText(e.target.value)} aria-label="Claim text" className="field flex-1" rows={3} />
            <button onClick={save} className="btn btn-primary self-start">Save</button>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-muted">Topics:</span>
            {TOPICS.map((t) => {
              const on = topics.includes(t);
              return (
                <button
                  key={t}
                  type="button"
                  onClick={() => setTopics(on ? topics.filter((x) => x !== t) : [...topics, t])}
                  className={`rounded px-1.5 py-0.5 font-medium transition ${on ? TOPIC_STYLE[t] : "text-faint ring-1 ring-line hover:text-ink"}`}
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
          className="block w-full cursor-pointer text-left text-base font-medium leading-relaxed decoration-faint underline-offset-4 hover:underline"
        >
          {claim.text}
        </button>
      )}
      {claim.context && <p className="mt-1.5 max-w-[75ch] text-sm leading-relaxed text-muted">{claim.context}</p>}
      {claim.quote && claim.quote !== claim.text && (
        <p className="mt-1.5 max-w-[75ch] text-sm italic text-faint">“{claim.quote}”</p>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
        {claim.speaker && (
          <span className={`rounded px-1.5 py-0.5 font-semibold ${speakerColor(claim.speaker)}`}>{claim.speaker}</span>
        )}
        {onSeek && claim.timestamp != null && (
          <button onClick={() => onSeek(claim.timestamp!)} className="font-mono text-muted hover:text-sky-300">
            {fmtTime(claim.timestamp)}
          </button>
        )}
        <span className="rounded bg-raised px-1.5 py-0.5 text-muted">{claim.category}</span>
        {!editing &&
          (claim.topics ?? []).map((t) => (
            <span key={t} className={`rounded px-1.5 py-0.5 font-medium ${TOPIC_STYLE[t] ?? "bg-raised text-muted"}`}>
              {TOPIC_LABEL[t] ?? t}
            </span>
          ))}
        {!claim.checkable && <span className="rounded bg-raised px-1.5 py-0.5 italic text-muted">opinion / not checkable</span>}
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <button
          onClick={run}
          disabled={running}
          title={`Check with ${checkModel}`}
          className={`btn ${claim.checks.length ? "btn-ghost" : "btn-primary"}`}
        >
          {running ? "Checking…" : claim.checks.length ? "Check again" : "Check claim"}
        </button>
        {latest?.verdict && DEFENSIBLE.includes(latest.verdict) && (
          <button
            onClick={defend}
            disabled={defending || running}
            title={`A lawyer (${checkModel}) argues for the speaker with its own search; a judge then weighs the check against the defense`}
            className="btn btn-ghost"
          >
            {defending ? "Defending…" : latest.defense ? "Defend again" : "Defend claim"}
          </button>
        )}
        <button className="btn btn-quiet" onClick={() => { if (!editing) { setText(claim.text); setTopics(claim.topics ?? []); } setEditing(!editing); }}>
          {editing ? "Cancel" : "Edit"}
        </button>
        <button className="btn btn-quiet" onClick={() => api.patchClaim(claim.id, { hidden: !claim.hidden }).then(onChange)}>
          {claim.hidden ? "Unhide" : "Hide"}
        </button>
        {err && <span role="alert" className="text-sm text-red-300">{err}</span>}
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

const AUTHOR_SUPPORT = {
  yes: ["linked by post · backs the claim", "bg-emerald-400/10 text-emerald-300"],
  partly: ["linked by post · only partly backs it", "bg-amber-400/10 text-amber-300"],
  no: ["linked by post · does not say this", "bg-red-400/10 text-red-300"],
  unclear: ["linked by post · unclear", "bg-white/5 text-muted"],
} as const;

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
      {s.author_support && (
        <span className={`rounded px-1 text-[11px] font-semibold uppercase ${(AUTHOR_SUPPORT[s.author_support] ?? AUTHOR_SUPPORT.unclear)[1]}`}>
          {(AUTHOR_SUPPORT[s.author_support] ?? AUTHOR_SUPPORT.unclear)[0]}
        </span>
      )}
      {(tier !== "unknown" || s.copies) ? (
        <span title={s.credibility_reason} className={`rounded px-1 text-[11px] font-semibold uppercase ${TIER_STYLE[tier]}`}>
          {tier === "low" ? "propaganda / unreliable" : tier === "high" ? "trusted" : "unrated"}
          {s.copies ? ` · +${s.copies} copies` : ""}
        </span>
      ) : null}
      {flagged ? (
        <span className="text-[11px] text-faint">saved, applies to the next check</span>
      ) : open ? (
        <>
          {tier !== "low" && <button onClick={() => flag("low")} className="rounded bg-red-400/10 px-1 text-[11px] font-medium text-red-300 hover:bg-red-400/15">flag {domain} as propaganda</button>}
          {tier !== "high" && <button onClick={() => flag("high")} className="rounded bg-emerald-400/10 px-1 text-[11px] font-medium text-emerald-300 hover:bg-emerald-400/15">mark trusted</button>}
          <button onClick={() => setOpen(false)} className="text-[11px] text-faint">cancel</button>
        </>
      ) : (
        <button onClick={() => setOpen(true)} title="Rate this source" className="text-[11px] text-faint hover:text-ink">rate source</button>
      )}
      {err && <span className="text-[11px] text-red-300">{err}</span>}
    </span>
  );
}
