"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown, Search } from "lucide-react";

export interface SelectOption {
  value: string;
  label: string;
  sublabel?: string;
}

interface CustomSelectProps {
  id?: string;
  value: string;
  onChange: (value: string) => void;
  options: (SelectOption | string)[];
  placeholder?: string;
  className?: string;
  triggerClassName?: string;
  disabled?: boolean;
  searchable?: boolean;
  ariaLabel?: string;
  compact?: boolean;
}

function normalizeOptions(options: (SelectOption | string)[]): SelectOption[] {
  return options.map((opt) =>
    typeof opt === "string" ? { value: opt, label: opt } : opt
  );
}

export function CustomSelect({
  id,
  value,
  onChange,
  options,
  placeholder = "Select option...",
  className = "",
  triggerClassName = "",
  disabled = false,
  searchable,
  ariaLabel,
  compact = false,
}: CustomSelectProps) {
  const opts = normalizeOptions(options);
  const autoSearch = searchable ?? opts.length > 7;

  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [highlightIdx, setHighlightIdx] = useState(0);
  const [coords, setCoords] = useState<{
    top: number;
    left: number;
    width: number;
    flipUp: boolean;
  }>({ top: 0, left: 0, width: 180, flipUp: false });

  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  const selected = opts.find((o) => o.value === value);
  const filtered = query.trim()
    ? opts.filter(
        (o) =>
          o.label.toLowerCase().includes(query.trim().toLowerCase()) ||
          (o.sublabel || "").toLowerCase().includes(query.trim().toLowerCase())
      )
    : opts;

  const updatePosition = () => {
    const el = triggerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const estHeight = Math.min(280, Math.max(96, filtered.length * 38 + (autoSearch ? 46 : 12)));
    const spaceBelow = window.innerHeight - rect.bottom;
    const flipUp = spaceBelow < estHeight && rect.top > estHeight;
    const width = Math.max(rect.width, compact ? 150 : 180);
    const maxLeft = Math.max(8, window.innerWidth - width - 8);
    setCoords({
      top: flipUp ? Math.max(8, rect.top - 6) : Math.min(window.innerHeight - 8, rect.bottom + 6),
      left: Math.min(Math.max(8, rect.left), maxLeft),
      width,
      flipUp,
    });
  };

  useLayoutEffect(() => {
    if (!open) return;
    updatePosition();
    const idx = Math.max(0, filtered.findIndex((o) => o.value === value));
    setHighlightIdx(idx);
  }, [open, query]);

  useEffect(() => {
    if (!open) return;
    if (autoSearch) {
      window.setTimeout(() => searchRef.current?.focus(), 0);
    }
    const handleOutside = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        triggerRef.current?.contains(target) ||
        panelRef.current?.contains(target)
      ) {
        return;
      }
      setOpen(false);
      setQuery("");
    };
    const handleScrollOrResize = () => updatePosition();
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        setQuery("");
        triggerRef.current?.focus();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        setHighlightIdx((i) => Math.min(filtered.length - 1, i + 1));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setHighlightIdx((i) => Math.max(0, i - 1));
      } else if (e.key === "Enter" && filtered[highlightIdx]) {
        e.preventDefault();
        onChange(filtered[highlightIdx].value);
        setOpen(false);
        setQuery("");
      }
    };
    document.addEventListener("mousedown", handleOutside);
    window.addEventListener("resize", handleScrollOrResize);
    window.addEventListener("scroll", handleScrollOrResize, true);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      window.removeEventListener("resize", handleScrollOrResize);
      window.removeEventListener("scroll", handleScrollOrResize, true);
      document.removeEventListener("keydown", handleKey);
    };
  }, [open, filtered, highlightIdx, onChange, autoSearch]);

  const panel =
    open && typeof document !== "undefined"
      ? createPortal(
          <div
            ref={panelRef}
            role="listbox"
            style={{
              position: "fixed",
              top: coords.top,
              left: coords.left,
              width: coords.width,
              transform: coords.flipUp ? "translateY(-100%)" : undefined,
              backgroundColor: "var(--card)",
              borderColor: "var(--border-light)",
              color: "var(--ink)",
            }}
            className="z-[120] rounded-xl border shadow-2xl backdrop-blur-md overflow-hidden"
          >
            {autoSearch && (
              <div
                className="flex items-center gap-2 px-3 py-2 border-b"
                style={{ borderColor: "var(--border-light)" }}
              >
                <Search className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                <input
                  ref={searchRef}
                  type="text"
                  aria-label="Filter options"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Filter options..."
                  className="w-full bg-transparent text-xs focus:outline-none placeholder:text-slate-400"
                  style={{ color: "var(--ink)", backgroundColor: "transparent", border: "none" }}
                />
              </div>
            )}
            <div className="max-h-60 overflow-y-auto py-1">
              {filtered.length === 0 ? (
                <div className="px-3 py-2.5 text-xs text-slate-400 text-center">
                  No matching options
                </div>
              ) : (
                filtered.map((opt, idx) => {
                  const isSelected = opt.value === value;
                  const isActive = idx === highlightIdx;
                  return (
                    <button
                      key={`${opt.value}-${idx}`}
                      type="button"
                      role="option"
                      aria-selected={isSelected}
                      onMouseEnter={() => setHighlightIdx(idx)}
                      onClick={() => {
                        onChange(opt.value);
                        setOpen(false);
                        setQuery("");
                      }}
                      className={`w-full flex items-center justify-between gap-2 px-3 py-2 text-left text-xs transition-colors ${
                        isSelected
                          ? "bg-emerald-500/15 text-emerald-500 font-semibold"
                          : isActive
                          ? "bg-slate-500/10"
                          : "hover:bg-slate-500/10"
                      }`}
                      style={isSelected ? undefined : { color: "var(--ink)" }}
                    >
                      <div className="min-w-0">
                        <div className="truncate">{opt.label}</div>
                        {opt.sublabel && (
                          <div className="text-[10px] opacity-60 truncate mt-0.5">
                            {opt.sublabel}
                          </div>
                        )}
                      </div>
                      {isSelected && <Check className="h-3.5 w-3.5 shrink-0 text-emerald-500" />}
                    </button>
                  );
                })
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
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        onClick={() => !disabled && setOpen((v) => !v)}
        style={{
          backgroundColor: "var(--card)",
          borderColor: open ? "var(--primary)" : "var(--border-light)",
          color: selected ? "var(--ink)" : "var(--ink-light)",
        }}
        className={`w-full inline-flex items-center justify-between gap-2 rounded-xl border text-left transition-colors focus:outline-none focus:ring-2 focus:ring-emerald-500/30 disabled:opacity-50 disabled:cursor-not-allowed ${
          compact ? "px-2.5 py-1.5 text-xs min-h-[36px]" : "px-3 py-2 text-sm min-h-[40px]"
        } ${triggerClassName}`}
      >
        <span className="truncate font-medium">
          {selected ? selected.label : placeholder}
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 opacity-60 transition-transform duration-200 ${
            open ? "rotate-180 text-emerald-500 opacity-100" : ""
          }`}
        />
      </button>
      {panel}
    </div>
  );
}
