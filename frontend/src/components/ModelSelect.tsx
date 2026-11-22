import { modelOptions } from "../api";
import { useProviders } from "../hooks";

export default function ModelSelect({
  value,
  onChange,
  className = "",
}: {
  value: string;
  onChange: (v: string) => void;
  className?: string;
}) {
  const { providers } = useProviders();
  const opts = modelOptions(providers);
  const known = opts.some((o) => o.value === value);
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className={`rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm ${className}`}
    >
      {!known && value && <option value={value}>{value}</option>}
      {opts.map((o) => (
        <option key={o.value} value={o.value} disabled={!o.available} title={o.reason}>
          {o.label}
          {o.available ? "" : " (unavailable)"}
        </option>
      ))}
    </select>
  );
}
