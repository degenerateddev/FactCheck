import { useEffect, useState } from "react";
import { api } from "../api";
import { PromptEditor, SourceListEditor, SourcePolicyEditor } from "../components/CheckSettings";
import ModelSelect from "../components/ModelSelect";
import { useProviders } from "../hooks";

function Row({ label, ok, detail }: { label: string; ok: boolean | undefined; detail?: string }) {
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-0.5 py-2.5">
      <span role="img" aria-label={ok ? "OK" : "Not available"} className={`h-2 w-2 shrink-0 rounded-full ${ok ? "bg-emerald-400" : "bg-red-400"}`} />
      <span className="w-52 text-sm font-medium">{label}</span>
      <span className="min-w-0 break-words text-sm text-muted sm:flex-1">{detail}</span>
    </li>
  );
}

const SECTIONS = [["status", "System status"], ["models", "Models"], ["weighting", "Source weighting"], ["sources", "Source list"], ["used-sources", "Used sources"], ["prompts", "Prompts"]];

export default function Settings() {
  const { providers, checkModel, setCheckModel, reload } = useProviders();
  const [health, setHealth] = useState<Record<string, unknown> | null | undefined>(undefined);
  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
  }, []);

  return (
    <div className="grid grid-cols-1 gap-x-8 gap-y-5 lg:grid-cols-[11rem_minmax(0,1fr)]">
      <div className="lg:sticky lg:top-20 lg:self-start">
        <h1 className="mb-3 text-2xl font-semibold">Settings</h1>
        <nav aria-label="Settings sections" className="flex flex-wrap gap-1 lg:flex-col">
          {SECTIONS.map(([id, label]) => (
            <a key={id} href={`#${id}`} className="rounded-lg px-3 py-1.5 text-sm text-muted transition-colors hover:bg-raised hover:text-ink lg:-ml-3">
              {label}
            </a>
          ))}
        </nav>
      </div>
      <div className="min-w-0 space-y-5">
      <section id="status" className="card scroll-mt-20 p-5 sm:p-6">
        <h2 className="mb-2 text-lg font-semibold">System status</h2>
        {health === undefined ? (
          <p className="text-sm text-muted">Checking…</p>
        ) : !health ? (
          <p className="text-sm text-red-300">Backend not reachable. Start it with <code>uv run uvicorn app.main:app</code>.</p>
        ) : (
          <ul className="divide-y divide-line">
            <Row label="ffmpeg" ok={!!health.ffmpeg} detail={health.ffmpeg ? "found" : "missing - winget install Gyan.FFmpeg"} />
            <Row label="WhisperX" ok={!!health.whisperx} detail={health.whisperx ? "installed" : "missing - uv sync --extra stt"} />
            <Row label="GPU (CUDA)" ok={!!health.cuda} detail={(health.gpu as string) || "not available - CPU fallback (slow)"} />
            <Row label="HF token (diarization)" ok={!!health.hf_token} detail={health.hf_token ? "set" : "HF_TOKEN missing in .env - no speaker labels"} />
            <Row label={`Web search (${health.search_provider})`} ok={!!health.search_ok} detail={health.search_ok ? "reachable" : "not reachable - docker compose up -d searxng, or use Tavily"} />
            <Row label="Google Fact Check API" ok={!!health.factcheck_api} detail={health.factcheck_api ? "key set" : "optional - GOOGLE_FACTCHECK_API_KEY"} />
          </ul>
        )}
        {health && <p className="mt-2 text-xs text-faint">Config: {String(health.config)}</p>}
      </section>

      <section id="models" className="card scroll-mt-20 p-5 sm:p-6">
        <div className="mb-2 flex items-center">
          <h2 className="mr-auto text-lg font-semibold">LLM providers</h2>
          <button onClick={reload} className="btn btn-quiet">Refresh</button>
        </div>
        <ul className="divide-y divide-line">
          {providers?.providers.map((p) => (
            <Row
              key={p.name}
              label={`${p.name} (${p.type})`}
              ok={p.available}
              detail={p.available ? (p.installed ?? p.models).join(", ") : p.reason}
            />
          ))}
        </ul>
        <div className="mt-4 flex flex-wrap items-center gap-2 text-sm">
          <span>Default model for checks (this browser):</span>
          <ModelSelect value={checkModel} onChange={setCheckModel} className="max-w-full" />
        </div>
        <p className="mt-3 text-xs text-muted">
          Providers, models and API keys are configured in <code>config.yaml</code> and <code>.env</code> in the project root.
          Restart the backend after changes.
        </p>
      </section>
      <SourcePolicyEditor />
      <SourceListEditor />
      <PromptEditor />
      </div>
    </div>
  );
}
