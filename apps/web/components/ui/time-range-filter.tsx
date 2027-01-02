"use client";

export interface TimeRangeOption {
  value: string;
  label: string;
  title?: string;
}

export const DEFAULT_TIME_RANGE_OPTIONS: TimeRangeOption[] = [
  { value: "", label: "All", title: "All time" },
  { value: "1", label: "24h", title: "Last 24 hours" },
  { value: "7", label: "7d", title: "Last 7 days" },
  { value: "30", label: "30d", title: "Last 30 days" },
  { value: "90", label: "90d", title: "Last 90 days" },
];

interface TimeRangeFilterProps {
  value: string;
  onChange: (value: string) => void;
  options?: TimeRangeOption[];
  ariaLabel?: string;
  className?: string;
  compact?: boolean;
}

export function TimeRangeFilter({
  value,
  onChange,
  options = DEFAULT_TIME_RANGE_OPTIONS,
  ariaLabel = "Filter by time range",
  className = "",
  compact = false,
}: TimeRangeFilterProps) {
  return (
    <div
      role="group"
      aria-label={ariaLabel}
      className={`inline-flex items-center rounded-lg bg-slate-100 p-0.5 text-xs ${className}`}
    >
      {options.map((opt) => {
        const active = value === opt.value;
        return (
          <button
            key={opt.value || "all"}
            type="button"
            title={opt.title || opt.label}
            aria-pressed={active}
            onClick={() => onChange(opt.value)}
            className={`${
              compact ? "px-2 py-1 text-[11px]" : "px-2.5 py-1.5 text-xs"
            } rounded-md font-medium transition-colors whitespace-nowrap focus:outline-none focus:ring-2 focus:ring-emerald-500/40 ${
              active
                ? "bg-white text-brand-700 shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}
