import { useEffect, useMemo, useState } from "react";
import { api, type PromptSetting, type SourcePolicy, type SourcePolicyResponse, type SourceRule, type Tier, type UsedSource } from "../api";

const btnPrimary = "btn btn-primary";
const btnGhost = "btn btn-ghost";
const input = "field";

export const TIER_LABEL: Record<Tier, string> = { low: "propaganda / unreliable", unknown: "neutral (unrated)", high: "trusted" };
export const TIER_STYLE: Record<Tier, string> = {
  low: "bg-red-400/15 text-red-300",
  unknown: "bg-raised text-muted",
  high: "bg-emerald-400/15 text-emerald-300",
};

function Status({ msg }: { msg: { ok: boolean; text: string } | null }) {
  if (!msg) return null;
  return <span className={`text-sm ${msg.ok ? "text-emerald-300" : "text-red-300"}`}>{msg.text}</span>;
}

// ---------------------------------------------------------------- prompts
export function PromptEditor() {
  const [prompts, setPrompts] = useState<PromptSetting[] | null>(null);
  const [active, setActive] = useState("verdict");
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.prompts().then(setPrompts).catch((e) => setMsg({ ok: false, text: String(e.message || e) }));
  }, []);

  const p = prompts?.find((x) => x.name === active);
  const value = draft[active] ?? p?.value ?? "";
  const dirty = p != null && value !== p.value;

  const replace = (np: PromptSetting) => {
    setPrompts((ps) => ps && ps.map((x) => (x.name === np.name ? np : x)));
    setDraft((d) => {
      const { [np.name]: _, ...rest } = d;
      return rest;
    });
  };
  const run = async (f: () => Promise<PromptSetting>, ok: string) => {
    setBusy(true);
    setMsg(null);
    try {
      replace(await f());
      setMsg({ ok: true, text: ok });
    } catch (e) {
      setMsg({ ok: false, text: String((e as Error).message || e) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <section id="prompts" className="card scroll-mt-20 p-5 sm:p-6">
      <h2 className="mb-1 text-lg font-semibold">Prompts</h2>
      <p className="mb-3 text-sm text-muted">
        The instructions sent to the model. Changes apply to the next check or extraction.
        In the verdict prompt, <code>{"{{SOURCE_POLICY}}"}</code> is replaced by the source weighting above.
      </p>
      <div className="mb-3 flex flex-wrap gap-1">
        {prompts?.map((x) => (
          <button
            key={x.name}
            onClick={() => { setActive(x.name); setMsg(null); }}
            className={`chip ${x.name === active ? "chip-on" : ""}`}
          >
            {x.label.split(" (")[0]}
            {x.customized && <span className="ml-1.5 rounded bg-amber-400/15 px-1 text-[10px] font-semibold uppercase text-amber-300">edited</span>}
            {draft[x.name] !== undefined && draft[x.name] !== x.value && " •"}
          </button>
        ))}
      </div>
      {p && (
        <>
          <p className="mb-1 text-xs text-muted">{p.label}</p>
          <textarea
            value={value}
            onChange={(e) => setDraft({ ...draft, [active]: e.target.value })}
            aria-label={p.label}
            spellCheck={false}
            className="field h-96 w-full resize-y font-mono text-xs leading-relaxed"
          />
          {active === "verdict" && !value.includes("{{SOURCE_POLICY}}") && (
            <p className="mt-1 text-xs text-amber-300">No {"{{SOURCE_POLICY}}"} placeholder: the source weighting will be appended at the end.</p>
          )}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <button disabled={!dirty || busy || !value.trim()} onClick={() => run(() => api.savePrompt(active, value), "Saved")} className={btnPrimary}>
              Save
            </button>
            {dirty && <button onClick={() => setDraft({ ...draft, [active]: p.value })} className={btnGhost}>Discard changes</button>}
            {p.customized && (
              <button
                disabled={busy}
                onClick={() => confirm("Restore the built-in default prompt? Your version will be lost.") && run(() => api.resetPrompt(active), "Restored default")}
                className={btnGhost}
              >
                Reset to default
              </button>
            )}
            <Status msg={msg} />
          </div>
        </>
      )}
    </section>
  );
}

// ---------------------------------------------------------------- source policy
function Toggle({ label, hint, checked, onChange }: { label: string; hint: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex cursor-pointer gap-3 py-1.5">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-1 h-4 w-4 accent-accent" />
      <span>
        <span className="text-sm font-medium">{label}</span>
        <span className="block text-xs text-muted">{hint}</span>
      </span>
    </label>
  );
}

export function SourcePolicyEditor() {
  const [data, setData] = useState<SourcePolicyResponse | null>(null);
  const [p, setP] = useState<SourcePolicy | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [showPrompt, setShowPrompt] = useState(false);

  const load = (r: SourcePolicyResponse) => { setData(r); setP(r.policy); };
  useEffect(() => { api.sourcePolicy().then(load).catch((e) => setMsg({ ok: false, text: String(e.message || e) })); }, []);
  if (!p || !data) return <section className="card p-5 sm:p-6"><Status msg={msg} /></section>;

  const dirty = JSON.stringify(p) !== JSON.stringify(data.policy);
  const isDefault = JSON.stringify(data.policy) === JSON.stringify(data.default);
  const set = <K extends keyof SourcePolicy>(k: K, v: SourcePolicy[K]) => setP({ ...p, [k]: v });
  const save = async (f: () => Promise<SourcePolicyResponse>, ok: string) => {
    setMsg(null);
    try { load(await f()); setMsg({ ok: true, text: ok }); } catch (e) { setMsg({ ok: false, text: String((e as Error).message || e) }); }
  };

  return (
    <section id="weighting" className="card scroll-mt-20 p-5 sm:p-6">
      <h2 className="mb-1 text-lg font-semibold">Source weighting</h2>
      <p className="mb-4 text-sm text-muted">
        Every source is rated <b>trusted</b>, <b>neutral</b> or <b>propaganda / unreliable</b> (see the source list below).
        This controls how the model is told to weigh each kind, plus hard rules applied after its verdict.
      </p>

      <div className="space-y-3">
        {(["high", "unknown", "low"] as Tier[]).map((t) => (
          <div key={t}>
            <span className={`rounded px-1.5 py-0.5 text-[11px] font-semibold uppercase ${TIER_STYLE[t]}`}>{TIER_LABEL[t]}</span>
            <textarea
              aria-label={`Guidance for ${TIER_LABEL[t]} sources`}
              value={p.tier_guidance[t]}
              onChange={(e) => set("tier_guidance", { ...p.tier_guidance, [t]: e.target.value })}
              className={`${input} mt-1 h-16 w-full resize-y`}
            />
          </div>
        ))}
        <div>
          <span className="rounded bg-violet-400/15 px-1.5 py-0.5 text-[11px] font-semibold uppercase text-violet-300">existing fact-checks</span>
          <textarea aria-label="Guidance for existing fact-checks" value={p.factcheck_guidance} onChange={(e) => set("factcheck_guidance", e.target.value)} className={`${input} mt-1 h-16 w-full resize-y`} />
        </div>
      </div>

      <div className="mt-4 grid gap-x-6 gap-y-2 sm:grid-cols-2">
        <label className="text-sm">
          <span className="font-medium">Independent sources required for “true”</span>
          <span className="block text-xs text-muted">Non-propaganda sources, unless one trusted source or fact-check confirms it.</span>
          <input type="number" min={1} max={5} value={p.min_independent_sources}
            onChange={(e) => set("min_independent_sources", Number(e.target.value))} className={`${input} mt-1 w-20`} />
        </label>
        <label className="text-sm">
          <span className="font-medium">Confidence cap when too few sources</span>
          <span className="block text-xs text-muted">Max confidence for a “true” verdict that misses the requirement.</span>
          <input type="number" min={0} max={1} step={0.05} value={p.insufficient_sources_confidence_cap}
            onChange={(e) => set("insufficient_sources_confidence_cap", Number(e.target.value))} className={`${input} mt-1 w-20`} />
        </label>
      </div>

      <div className="mt-3 divide-y divide-line">
        <Toggle label="Never “true” on propaganda alone" checked={p.downgrade_low_only} onChange={(v) => set("downgrade_low_only", v)}
          hint="If a true/mostly-true verdict cites only propaganda sources, it is changed to unverifiable." />
        <Toggle label="Copies of propaganda count as propaganda" checked={p.taint_copies_of_low} onChange={(v) => set("taint_copies_of_low", v)}
          hint="An unrated site that republishes a propaganda outlet's text word for word gets the same rating." />
        <Toggle label="Hide propaganda sources from the model" checked={p.exclude_low} onChange={(v) => set("exclude_low", v)}
          hint="Off (recommended): they are shown with a warning label, so the model can say who spreads a claim." />
        <Toggle label="Read propaganda pages in full" checked={p.fetch_low_pages} onChange={(v) => set("fetch_low_pages", v)}
          hint="Off: they only contribute their search snippet; full-page reads go to better sources." />
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <button disabled={!dirty} onClick={() => save(() => api.saveSourcePolicy(p), "Saved")} className={btnPrimary}>Save</button>
        {dirty && <button onClick={() => setP(data.policy)} className={btnGhost}>Discard changes</button>}
        {!isDefault && (
          <button onClick={() => confirm("Restore default source weighting?") && save(api.resetSourcePolicy, "Restored defaults")} className={btnGhost}>
            Reset to default
          </button>
        )}
        <button onClick={() => setShowPrompt(!showPrompt)} className="text-sm text-muted underline">
          {showPrompt ? "Hide" : "Preview"} text sent to the model
        </button>
        <Status msg={msg} />
      </div>
      {showPrompt && <pre className="mt-3 whitespace-pre-wrap rounded-lg bg-canvas p-3 text-xs text-ink">{data.rendered}</pre>}
    </section>
  );
}

// ---------------------------------------------------------------- source list
export function SourceListEditor() {
  const [user, setUser] = useState<SourceRule[]>([]);
  const [builtin, setBuiltin] = useState<SourceRule[]>([]);
  const [used, setUsed] = useState<UsedSource[]>([]);
  const [domain, setDomain] = useState("");
  const [tier, setTier] = useState<Tier>("low");
  const [reason, setReason] = useState("");
  const [filter, setFilter] = useState("");
  const [showBuiltin, setShowBuiltin] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const reload = () => api.sources().then((r) => { setUser(r.user); setBuiltin(r.builtin); setUsed(r.used); }).catch((e) => setMsg({ ok: false, text: String(e.message || e) }));
  useEffect(() => { reload(); }, []);

  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg(null);
    try {
      const r = await api.addSource(domain, tier, reason);
      setMsg({ ok: true, text: `${r.domain} added` });
      setDomain(""); setReason("");
      reload();
    } catch (err) {
      setMsg({ ok: false, text: String((err as Error).message || err) });
    }
  };
  const rank = async (d: string, t: Tier) => {
    setMsg(null);
    try {
      await api.addSource(d, t);
      setMsg({ ok: true, text: `${d} saved, applies to the next check` });
      await reload();
    } catch (err) {
      setMsg({ ok: false, text: String((err as Error).message || err) });
    }
  };
  const remove = async (d: string) => { await api.deleteSource(d); reload(); };

  const f = filter.trim().toLowerCase();
  const match = (r: { domain: string; reason: string }) => !f || r.domain.includes(f) || r.reason.toLowerCase().includes(f);
  const userDomains = useMemo(() => new Set(user.map((u) => u.domain)), [user]);

  return (
    <section id="sources" className="card scroll-mt-20 p-5 sm:p-6">
      <h2 className="mb-1 text-lg font-semibold">Source list</h2>
      <p className="mb-4 text-sm text-muted">
        Known propaganda spreaders and trusted sources. Your entries override the built-in list and apply to the whole
        domain incl. subdomains. You can also flag sources directly from a claim's evidence list.
      </p>

      <form onSubmit={add} className="flex flex-wrap items-center gap-2">
        <input aria-label="Domain or URL" value={domain} onChange={(e) => setDomain(e.target.value)} placeholder="domain or URL, e.g. example-news.ru" className={`${input} min-w-0 flex-1 basis-56`} required />
        <select aria-label="Rating" value={tier} onChange={(e) => setTier(e.target.value as Tier)} className={input}>
          <option value="low">propaganda / unreliable</option>
          <option value="high">trusted</option>
          <option value="unknown">neutral (un-flag a built-in)</option>
        </select>
        <input aria-label="Reason" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="reason (optional, shown to the model)" className={`${input} min-w-0 flex-1 basis-56`} />
        <button className={btnPrimary}>Add</button>
        <Status msg={msg} />
      </form>

      <input value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter sources" placeholder="Filter sources" className={`${input} mt-4 w-full sm:w-64`} />

      <h3 id="used-sources" className="mt-4 scroll-mt-20 text-sm font-semibold">Used in checks ({used.length})</h3>
      <p className="text-xs text-muted">Every site your checks have used as evidence, most used first. Changing a rating adds it to your entries.</p>
      {used.length === 0 ? (
        <p className="text-sm text-faint">None yet. Sites appear here when a check finishes.</p>
      ) : (
        <ul className="mt-2 max-h-96 divide-y divide-line overflow-y-auto">
          {used.filter(match).map((r) => (
            <li key={r.domain} className="flex flex-wrap items-center gap-2 py-1.5 text-sm">
              <span className="font-medium">{r.domain}</span>
              <span className="text-xs text-faint">{r.checks} {r.checks === 1 ? "check" : "checks"}</span>
              <span className="order-last min-w-0 basis-full truncate text-muted sm:order-none sm:flex-1 sm:basis-0">{r.reason}</span>
              <select aria-label={`Rating for ${r.domain}`} value={r.tier} onChange={(e) => rank(r.domain, e.target.value as Tier)} className={`${input} ml-auto`}>
                {(["high", "unknown", "low"] as Tier[]).map((t) => <option key={t} value={t}>{TIER_LABEL[t]}</option>)}
              </select>
            </li>
          ))}
        </ul>
      )}

      <h3 className="mt-4 text-sm font-semibold">Your entries ({user.length})</h3>
      {user.length === 0 ? (
        <p className="text-sm text-faint">None yet.</p>
      ) : (
        <ul className="divide-y divide-line">
          {user.filter(match).map((r) => (
            <li key={r.domain} className="flex flex-wrap items-center gap-2 py-1.5 text-sm">
              <span className={`shrink-0 rounded px-1.5 text-[10px] font-semibold uppercase ${TIER_STYLE[r.tier]}`}>{TIER_LABEL[r.tier]}</span>
              <span className="font-medium">{r.domain}</span>
              <span className="order-last min-w-0 basis-full truncate text-muted sm:order-none sm:flex-1 sm:basis-0">{r.reason}</span>
              <button onClick={() => remove(r.domain)} className="ml-auto cursor-pointer text-xs text-faint hover:text-red-300">Remove</button>
            </li>
          ))}
        </ul>
      )}

      <button onClick={() => setShowBuiltin(!showBuiltin)} className="mt-4 text-sm text-muted underline">
        {showBuiltin ? "Hide" : "Show"} built-in list ({builtin.length})
      </button>
      {showBuiltin && (
        <ul className="mt-2 max-h-80 divide-y divide-line overflow-y-auto">
          {builtin.filter(match).map((r) => (
            <li key={`${r.tier}:${r.domain}`} className={`flex flex-wrap items-center gap-2 py-1 text-sm ${userDomains.has(r.domain) ? "opacity-40" : ""}`}>
              <span className={`shrink-0 rounded px-1.5 text-[10px] font-semibold uppercase ${TIER_STYLE[r.tier]}`}>{TIER_LABEL[r.tier]}</span>
              <span className={r.pattern ? "font-mono text-xs" : "font-medium"}>{r.domain}</span>
              <span className="order-last min-w-0 basis-full truncate text-muted sm:order-none sm:flex-1 sm:basis-0">{r.reason}{userDomains.has(r.domain) ? " (overridden by your entry)" : ""}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
