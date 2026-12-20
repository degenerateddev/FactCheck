import type { VerdictValue } from "../api";

export const VERDICT_STYLE: Record<VerdictValue, { label: string; cls: string }> = {
  true: { label: "True", cls: "bg-emerald-400/15 text-emerald-300 ring-emerald-400/30" },
  mostly_true: { label: "Mostly true", cls: "bg-lime-400/15 text-lime-300 ring-lime-400/30" },
  mixed: { label: "Mixed", cls: "bg-amber-400/15 text-amber-300 ring-amber-400/30" },
  mostly_false: { label: "Mostly false", cls: "bg-orange-400/15 text-orange-300 ring-orange-400/30" },
  false: { label: "False", cls: "bg-red-400/15 text-red-300 ring-red-400/30" },
  unverifiable: { label: "Unverifiable", cls: "bg-raised text-ink ring-line" },
};

/** Left-border accent for claim cards with a finished check. */
export const VERDICT_ACCENT: Record<VerdictValue, string> = {
  true: "border-l-emerald-500",
  mostly_true: "border-l-lime-500",
  mixed: "border-l-amber-500",
  mostly_false: "border-l-orange-500",
  false: "border-l-red-500",
  unverifiable: "border-l-slate-400",
};

export default function VerdictBadge({ verdict, confidence }: { verdict: VerdictValue; confidence?: number | null }) {
  const s = VERDICT_STYLE[verdict] ?? VERDICT_STYLE.unverifiable;
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ${s.cls}`}>
      {s.label}
      {confidence != null && <span className="font-normal opacity-70">{Math.round(confidence * 100)}%</span>}
    </span>
  );
}
