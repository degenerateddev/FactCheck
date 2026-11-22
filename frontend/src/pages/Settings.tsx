import { useEffect, useState } from "react";
import { api } from "../api";
import { PromptEditor, SourceListEditor, SourcePolicyEditor } from "../components/CheckSettings";
import ModelSelect from "../components/ModelSelect";
import { useProviders } from "../hooks";

function Row({ label, ok, detail }: { label: string; ok: boolean | undefined; detail?: string }) {
  return (
    <li className="flex items-center gap-3 py-2">
      <span className={`h-2.5 w-2.5 rounded-full ${ok ? "bg-emerald-500" : "bg-red-400"}`} />
      <span className="w-48 font-medium">{label}</span>
      <span className="text-sm text-slate-500">{detail}</span>
    </li>
  );
}

export default function Settings() {
  const { providers, checkModel, setCheckModel, reload } = useProviders();
  const [health, setHealth] = useState<Record<string, unknown> | null>(null);
  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
  }, []);

  return (
    <div className="space-y-6">
      <section className="card p-5 sm:p-6">
        <h2 className="mb-2 text-lg font-semibold">System status</h2>
        {!health ? (
          <p className="text-sm text-red-600">Backend not reachable. Start it with <code>uv run uvicorn app.main:app</code>.</p>
        ) : (
          <ul className="divide-y divide-slate-100">
            <Row label="ffmpeg" ok={!!health.ffmpeg} detail={health.ffmpeg ? "found" : "missing - winget install Gyan.FFmpeg"} />
            <Row label="WhisperX" ok={!!health.whisperx} detail={health.whisperx ? "installed" : "missing - uv sync --extra stt"} />
            <Row label="GPU (CUDA)" ok={!!health.cuda} detail={(health.gpu as string) || "not available - CPU fallback (slow)"} />
            <Row label="HF token (diarization)" ok={!!health.hf_token} detail={health.hf_token ? "set" : "HF_TOKEN missing in .env - no speaker labels"} />
            <Row label={`Web search (${health.search_provider})`} ok={!!health.search_ok} detail={health.search_ok ? "reachable" : "not reachable - docker compose up -d searxng, or use Tavily"} />
            <Row label="Google Fact Check API" ok={!!health.factcheck_api} detail={health.factcheck_api ? "key set" : "optional - GOOGLE_FACTCHECK_API_KEY"} />
          </ul>
        )}
        {health && <p className="mt-2 text-xs text-slate-400">Config: {String(health.config)}</p>}
      </section>

      <section className="card p-5 sm:p-6">
        <div className="mb-2 flex items-center">
          <h2 className="mr-auto text-lg font-semibold">LLM providers</h2>
          <button onClick={reload} className="text-sm text-slate-500 underline">refresh</button>
        </div>
        <ul className="divide-y divide-slate-100">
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
          <ModelSelect value={checkModel} onChange={setCheckModel} />
        </div>
        <p className="mt-3 text-xs text-slate-500">
          Providers, models and API keys are configured in <code>config.yaml</code> and <code>.env</code> in the project root.
          Restart the backend after changes.
        </p>
      </section>
      <SourcePolicyEditor />
      <SourceListEditor />
      <PromptEditor />
    </div>
  );
}
