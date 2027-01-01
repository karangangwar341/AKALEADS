"use client";

import { AlertCircle, CheckCircle2, Info, RotateCcw, X } from "lucide-react";

export type BannerTone = "success" | "error" | "info";

export interface BannerMessage {
  tone: BannerTone;
  text: string;
}

export function Banner({
  message,
  onDismiss,
  className = "",
}: {
  message: BannerMessage | string | null;
  onDismiss?: () => void;
  className?: string;
}) {
  if (!message) return null;
  const obj: BannerMessage =
    typeof message === "string"
      ? {
          tone: /fail|error|invalid|denied|cannot|could not|unable|expired|missing|mismatch|not allowed/i.test(message)
            ? "error"
            : "success",
          text: message,
        }
      : message;

  const isErr = obj.tone === "error";
  const styles = isErr
    ? "bg-rose-50 border-rose-200 text-rose-700"
    : obj.tone === "info"
    ? "bg-blue-50 border-blue-200 text-blue-700"
    : "bg-emerald-50 border-emerald-200 text-emerald-700";

  const Icon = isErr ? AlertCircle : obj.tone === "info" ? Info : CheckCircle2;

  return (
    <div
      role={isErr ? "alert" : "status"}
      aria-live={isErr ? "assertive" : "polite"}
      className={`flex items-start justify-between gap-3 rounded-xl border px-4 py-2.5 text-sm font-medium ${styles} ${className}`}
    >
      <div className="flex items-start gap-2 min-w-0">
        <Icon size={16} className="shrink-0 mt-0.5" aria-hidden="true" />
        <span className="break-words">{obj.text}</span>
      </div>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss message"
          className="shrink-0 p-1 -m-1 rounded opacity-70 hover:opacity-100"
        >
          <X size={14} />
        </button>
      )}
    </div>
  );
}

export function ErrorState({
  title = "Couldn't load data",
  message,
  onRetry,
}: {
  title?: string;
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div
      role="alert"
      className="card p-8 text-center max-w-lg mx-auto my-8 space-y-3 border-rose-200"
    >
      <AlertCircle className="mx-auto h-8 w-8 text-rose-600" aria-hidden="true" />
      <h2 className="text-base font-bold text-foreground">{title}</h2>
      <p className="text-sm text-muted">{message}</p>
      {onRetry && (
        <button type="button" onClick={onRetry} className="btn-secondary mt-2 min-h-[40px]">
          <RotateCcw size={14} /> Retry
        </button>
      )}
    </div>
  );
}
