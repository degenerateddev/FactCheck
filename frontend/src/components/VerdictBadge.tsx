import type { VerdictValue } from "../api";

export const VERDICT_STYLE: Record<VerdictValue, { label: string; cls: string }> = {
  true: { label: "True", cls: "bg-emerald-100 text-emerald-800 ring-emerald-300" },
  mostly_true: { label: "Mostly true", cls: "bg-lime-100 text-lime-800 ring-lime-300" },
  mixed: { label: "Mixed", cls: "bg-amber-100 text-amber-800 ring-amber-300" },
  mostly_false: { label: "Mostly false", cls: "bg-orange-100 text-orange-800 ring-orange-300" },
  false: { label: "False", cls: "bg-red-100 text-red-800 ring-red-300" },
  unverifiable: { label: "Unverifiable", cls: "bg-slate-100 text-slate-700 ring-slate-300" },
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
