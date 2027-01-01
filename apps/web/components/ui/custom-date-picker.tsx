"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Calendar as CalendarIcon, ChevronLeft, ChevronRight, X } from "lucide-react";

interface CustomDatePickerProps {
  id?: string;
  value: string; // "YYYY-MM-DD" or ""
  onChange: (isoDate: string) => void;
  placeholder?: string;
  className?: string;
  disabled?: boolean;
  clearable?: boolean;
  compact?: boolean;
}

const WEEKDAYS = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"];
const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

function parseIsoDate(raw: string): Date | null {
  if (!raw || !/^\d{4}-\d{2}-\d{2}/.test(raw)) return null;
  const [y, m, d] = raw.slice(0, 10).split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  return Number.isNaN(dt.getTime()) ? null : dt;
}

function toIsoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function formatDisplayDate(raw: string): string {
  const dt = parseIsoDate(raw);
  if (!dt) return "";
  return dt.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

export function CustomDatePicker({
  id,
  value,
  onChange,
  placeholder = "Pick a date",
  className = "",
  disabled = false,
  clearable = true,
  compact = false,
}: CustomDatePickerProps) {
  const selected = parseIsoDate(value);
  const today = new Date();
  const todayIso = toIsoDate(today);

  const [open, setOpen] = useState(false);
  const [viewYear, setViewYear] = useState((selected || today).getFullYear());
  const [viewMonth, setViewMonth] = useState((selected || today).getMonth());
  const [coords, setCoords] = useState<{ top: number; left: number; flipUp: boolean }>({
    top: 0,
    left: 0,
    flipUp: false,
  });

  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  const updatePosition = () => {
    const el = triggerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const width = 272;
    const estHeight = 310;
    const flipUp = window.innerHeight - rect.bottom < estHeight && rect.top > estHeight;
    const maxLeft = Math.max(8, window.innerWidth - width - 8);
    setCoords({
      top: flipUp ? Math.max(8, rect.top - 6) : Math.min(window.innerHeight - 8, rect.bottom + 6),
      left: Math.min(Math.max(8, rect.left), maxLeft),
      flipUp,
    });
  };

  useLayoutEffect(() => {
    if (!open) return;
    const base = parseIsoDate(value) || new Date();
    setViewYear(base.getFullYear());
    setViewMonth(base.getMonth());
    updatePosition();
  }, [open, value]);

  useEffect(() => {
    if (!open) return;
    const handleOutside = (e: MouseEvent) => {
      const target = e.target as Node;
      if (triggerRef.current?.contains(target) || panelRef.current?.contains(target)) return;
      setOpen(false);
    };
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    const handleScroll = () => updatePosition();
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleKey);
    window.addEventListener("scroll", handleScroll, true);
    window.addEventListener("resize", handleScroll);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleKey);
      window.removeEventListener("scroll", handleScroll, true);
      window.removeEventListener("resize", handleScroll);
    };
  }, [open]);

  const firstDay = new Date(viewYear, viewMonth, 1).getDay();
  const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
  const cells: (number | null)[] = [
    ...Array(firstDay).fill(null),
    ...Array.from({ length: daysInMonth }, (_, i) => i + 1),
  ];

  const prevMonth = () => {
    if (viewMonth === 0) {
      setViewMonth(11);
      setViewYear((y) => y - 1);
    } else {
      setViewMonth((m) => m - 1);
    }
  };

  const nextMonth = () => {
    if (viewMonth === 11) {
      setViewMonth(0);
      setViewYear((y) => y + 1);
    } else {
      setViewMonth((m) => m + 1);
    }
  };

  const pickDay = (day: number) => {
    const dt = new Date(viewYear, viewMonth, day);
    onChange(toIsoDate(dt));
    setOpen(false);
  };

  const panel =
    open && typeof document !== "undefined"
      ? createPortal(
          <div
            ref={panelRef}
            role="dialog"
            aria-label="Choose date"
            style={{
              position: "fixed",
              top: coords.top,
              left: coords.left,
              width: 272,
              transform: coords.flipUp ? "translateY(-100%)" : undefined,
              backgroundColor: "var(--card)",
              borderColor: "var(--border-light)",
              color: "var(--ink)",
            }}
            className="z-[120] rounded-2xl border shadow-2xl p-3 backdrop-blur-md"
          >
            <div className="flex items-center justify-between mb-2.5">
              <button
                type="button"
                onClick={prevMonth}
                className="p-1.5 rounded-lg hover:bg-slate-500/10 transition-colors"
                aria-label="Previous month"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <div className="text-xs font-semibold tracking-tight">
                {MONTHS[viewMonth]} {viewYear}
              </div>
              <button
                type="button"
                onClick={nextMonth}
                className="p-1.5 rounded-lg hover:bg-slate-500/10 transition-colors"
                aria-label="Next month"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>

            <div className="grid grid-cols-7 gap-1 mb-1">
              {WEEKDAYS.map((wd) => (
                <div
                  key={wd}
                  className="text-center text-[10px] font-semibold uppercase opacity-50 py-1"
                >
                  {wd}
                </div>
              ))}
            </div>

            <div className="grid grid-cols-7 gap-1">
              {cells.map((day, idx) => {
                if (day === null) return <div key={`e-${idx}`} />;
                const iso = toIsoDate(new Date(viewYear, viewMonth, day));
                const isSelected = value.slice(0, 10) === iso;
                const isToday = todayIso === iso;
                return (
                  <button
                    key={iso}
                    type="button"
                    onClick={() => pickDay(day)}
                    className={`h-8 w-8 mx-auto rounded-lg text-xs font-medium transition-all ${
                      isSelected
                        ? "bg-emerald-500 text-white shadow-sm shadow-emerald-500/30 font-semibold"
                        : isToday
                        ? "border border-emerald-500/60 text-emerald-500 hover:bg-emerald-500/10"
                        : "hover:bg-slate-500/10"
                    }`}
                  >
                    {day}
                  </button>
                );
              })}
            </div>

            <div
              className="flex items-center justify-between pt-2.5 mt-2.5 border-t text-[11px]"
              style={{ borderColor: "var(--border-light)" }}
            >
              <button
                type="button"
                onClick={() => {
                  onChange(todayIso);
                  setOpen(false);
                }}
                className="font-semibold text-emerald-500 hover:text-emerald-400 px-2 py-1 rounded-md hover:bg-emerald-500/10 transition-colors"
              >
                Today
              </button>
              {clearable && value && (
                <button
                  type="button"
                  onClick={() => {
                    onChange("");
                    setOpen(false);
                  }}
                  className="opacity-70 hover:opacity-100 hover:text-rose-400 px-2 py-1 rounded-md hover:bg-rose-500/10 transition-colors"
                >
                  Clear
                </button>
              )}
            </div>
          </div>,
          document.body
        )
      : null;

  return (
    <div className={`relative ${className}`}>
      <button
        ref={triggerRef}
        id={id}
        type="button"
        disabled={disabled}
        onClick={() => !disabled && setOpen((v) => !v)}
        style={{
          backgroundColor: "var(--card)",
          borderColor: open ? "var(--primary)" : "var(--border-light)",
          color: value ? "var(--ink)" : "var(--ink-light)",
        }}
        className={`w-full inline-flex items-center justify-between gap-2 rounded-xl border text-left transition-all focus:outline-none focus:ring-2 focus:ring-emerald-500/30 disabled:opacity-50 ${
          compact ? "px-2.5 py-1.5 text-xs" : "px-3 py-2 text-sm"
        }`}
      >
        <span className="inline-flex items-center gap-2 truncate">
          <CalendarIcon className="h-3.5 w-3.5 shrink-0 text-emerald-500" />
          <span className="truncate font-medium tabular-nums">
            {value ? formatDisplayDate(value) : placeholder}
          </span>
        </span>
        {clearable && value && (
          <span
            role="button"
            tabIndex={0}
            aria-label="Clear date"
            onClick={(e) => {
              e.stopPropagation();
              onChange("");
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.stopPropagation();
                onChange("");
              }
            }}
            className="opacity-50 hover:opacity-100 hover:text-rose-400 p-0.5 rounded"
          >
            <X className="h-3 w-3" />
          </span>
        )}
      </button>
      {panel}
    </div>
  );
}
