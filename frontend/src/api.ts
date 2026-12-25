export type JobStatus = "queued" | "downloading" | "transcribing" | "extracting" | "done" | "error";
export type VerdictValue = "true" | "mostly_true" | "mixed" | "mostly_false" | "false" | "unverifiable";

export interface Job {
  id: number;
  url: string;
  platform: string;
  status: JobStatus;
  progress: string;
  /** Last pipeline step that finished: "" | download | transcribe | extract */
  step: "" | "download" | "transcribe" | "extract";
  step_progress: number | null;
  error: string | null;
  title: string | null;
  uploader: string | null;
  description: string | null;
  duration: number | null;
  language: string | null;
  /** null while downloading, and for posts without a video */
  audio_path: string | null;
  extraction_model: string | null;
  transcription_model: string | null;
  created_at: string;
  claim_count?: number;
}

export interface Segment {
  id: number;
  start: number;
  end: number;
  speaker: string | null;
  text: string;
}

export interface Source {
  url: string;
  title: string;
  quote: string;
  kind: "web" | "factcheck";
  publisher?: string;
  rating?: string;
  uncited?: boolean;
  credibility?: "high" | "unknown" | "low";
  credibility_reason?: string;
  copies?: number;
  /** Set when the post/video linked this source itself: does it back the claim, per the verdict model */
  author_support?: "yes" | "partly" | "no" | "unclear";
}

export type Tier = "high" | "unknown" | "low";

export interface PromptSetting {
  name: string;
  label: string;
  value: string;
  default: string;
  customized: boolean;
}

export interface SourcePolicy {
  tier_guidance: Record<Tier, string>;
  factcheck_guidance: string;
  min_independent_sources: number;
  insufficient_sources_confidence_cap: number;
  downgrade_low_only: boolean;
  exclude_low: boolean;
  fetch_low_pages: boolean;
  taint_copies_of_low: boolean;
}

export interface SourcePolicyResponse {
  policy: SourcePolicy;
  default: SourcePolicy;
  rendered: string;
}

export interface SourceRule {
  domain: string;
  tier: Tier;
  reason: string;
  pattern?: boolean;
  created_at?: string;
}

/** A site that checks have used as evidence, with its current rating. */
export interface UsedSource {
  domain: string;
  checks: number;
  tier: Tier;
  reason: string;
}

export interface Check {
  id: number;
  claim_id: number;
  model: string;
  status: "pending" | "running" | "done" | "error";
  progress: string;
  verdict: VerdictValue | null;
  confidence: number | null;
  reasoning: string | null;
  queries: string[];
  sources: Source[];
  error: string | null;
  /** The speaker's lawyer and the judge's final ruling, if started */
  defense: Defense | null;
  created_at: string;
}

export interface Defense {
  status: "pending" | "running" | "done" | "error";
  progress?: string;
  model: string;
  error?: string;
  argument?: string;
  queries?: string[];
  /** Evidence the defense found itself */
  sources?: Source[];
  verdict?: VerdictValue;
  confidence?: number;
  reasoning?: string;
}

/** Verdicts the lawyer can contest. */
export const DEFENSIBLE: VerdictValue[] = ["false", "mostly_false", "mixed"];

/** The verdict that counts: the final ruling once a defense finished, else the check's own. */
export const finalVerdict = (c: Check): VerdictValue | null =>
  (c.defense?.status === "done" && c.defense.verdict) || c.verdict;

export interface ChatMessage {
  id: number;
  check_id: number;
  role: "user" | "assistant";
  content: string;
  created_at: string;
}

export interface Claim {
  id: number;
  job_id: number;
  text: string;
  speaker: string | null;
  timestamp: number | null;
  quote: string;
  /** What was being discussed and what the speaker meant; empty for claims extracted before this existed */
  context: string;
  checkable: boolean;
  category: string;
  topics: Topic[];
  hidden: boolean;
  checks: Check[];
}

export const TOPICS = ["politics", "science", "economy", "culture_war", "feminism", "conspiracy"] as const;
export type Topic = (typeof TOPICS)[number];
export const TOPIC_LABEL: Record<Topic, string> = {
  politics: "Political",
  science: "Science",
  economy: "Economic",
  culture_war: "Culture war",
  feminism: "Feminism",
  conspiracy: "Conspiracy",
};
export const TOPIC_STYLE: Record<Topic, string> = {
  politics: "bg-blue-400/15 text-blue-300",
  science: "bg-emerald-400/15 text-emerald-300",
  economy: "bg-amber-400/15 text-amber-300",
  culture_war: "bg-orange-400/15 text-orange-300",
  feminism: "bg-fuchsia-400/15 text-fuchsia-300",
  conspiracy: "bg-purple-400/15 text-purple-300",
};

export interface JobDetail {
  job: Job;
  segments: Segment[];
  claims: Claim[];
}

export interface Provider {
  name: string;
  type: string;
  available: boolean;
  reason: string;
  models: string[];
  installed: string[] | null;
}

export interface ProvidersResponse {
  providers: Provider[];
  default: string;
  extraction: string;
  transcription: string;
  transcription_models: string[];
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const body = await r.json();
      if (body.detail) msg = typeof body.detail === "string" ? body.detail : (body.detail[0]?.msg ?? JSON.stringify(body.detail));
    } catch {
      /* ignore */
    }
    throw new Error(msg);
  }
  return r.json();
}

export const api = {
  listJobs: () => req<Job[]>("/jobs"),
  getJob: (id: number) => req<JobDetail>(`/jobs/${id}`),
  createJob: (url: string, extraction_model?: string) =>
    req<Job>("/jobs", { method: "POST", body: JSON.stringify({ url, extraction_model }) }),
  uploadRecording: (audio: Blob, title: string, extraction_model?: string) =>
    req<Job>(`/recordings?${new URLSearchParams({ title, ...(extraction_model && { extraction_model }) })}`, {
      method: "POST",
      headers: { "Content-Type": audio.type },
      body: audio,
    }),
  deleteJob: (id: number) => req(`/jobs/${id}`, { method: "DELETE" }),
  retryJob: (id: number) => req(`/jobs/${id}/retry`, { method: "POST" }),
  redoStep: (id: number, step: Exclude<Job["step"], "">, models: { transcription_model?: string; extraction_model?: string }) =>
    req(`/jobs/${id}/redo`, { method: "POST", body: JSON.stringify({ step, ...models }) }),
  patchClaim: (id: number, patch: Partial<Pick<Claim, "text" | "hidden" | "checkable" | "topics">>) =>
    req<Claim>(`/claims/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  checkClaim: (id: number, model?: string) =>
    req<Check>(`/claims/${id}/check`, { method: "POST", body: JSON.stringify({ model }) }),
  defendCheck: (id: number, model?: string) =>
    req<Check>(`/checks/${id}/defend`, { method: "POST", body: JSON.stringify({ model }) }),
  deleteCheck: (id: number) => req(`/checks/${id}`, { method: "DELETE" }),
  getChat: (checkId: number) => req<ChatMessage[]>(`/checks/${checkId}/chat`),
  sendChat: (checkId: number, message: string) =>
    req<ChatMessage[]>(`/checks/${checkId}/chat`, { method: "POST", body: JSON.stringify({ message }) }),
  clearChat: (checkId: number) => req(`/checks/${checkId}/chat`, { method: "DELETE" }),
  providers: () => req<ProvidersResponse>("/providers"),
  prompts: () => req<PromptSetting[]>("/settings/prompts"),
  savePrompt: (name: string, value: string) =>
    req<PromptSetting>(`/settings/prompts/${name}`, { method: "PUT", body: JSON.stringify({ value }) }),
  resetPrompt: (name: string) => req<PromptSetting>(`/settings/prompts/${name}`, { method: "DELETE" }),
  sourcePolicy: () => req<SourcePolicyResponse>("/settings/source-policy"),
  saveSourcePolicy: (p: SourcePolicy) =>
    req<SourcePolicyResponse>("/settings/source-policy", { method: "PUT", body: JSON.stringify(p) }),
  resetSourcePolicy: () => req<SourcePolicyResponse>("/settings/source-policy", { method: "DELETE" }),
  sources: () => req<{ user: SourceRule[]; builtin: SourceRule[]; used: UsedSource[] }>("/sources"),
  addSource: (domain: string, tier: Tier, reason = "") =>
    req<SourceRule>("/sources", { method: "POST", body: JSON.stringify({ domain, tier, reason }) }),
  deleteSource: (domain: string) => req(`/sources/${encodeURIComponent(domain)}`, { method: "DELETE" }),
  health: () => req<Record<string, unknown>>("/health"),
};

/** Flatten providers into "provider/model" options, marking unavailable ones. */
export function modelOptions(p: ProvidersResponse | null) {
  if (!p) return [];
  return p.providers.flatMap((prov) => {
    const models = prov.installed && prov.installed.length ? prov.installed : prov.models;
    return models.map((m) => ({
      value: `${prov.name}/${m}`,
      label: `${prov.name} · ${m}`,
      available: prov.available,
      reason: prov.reason,
    }));
  });
}

export function fmtTime(sec: number | null | undefined) {
  if (sec == null) return "";
  const s = Math.floor(sec);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
