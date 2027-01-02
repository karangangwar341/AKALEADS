"use client";

import { useEffect, useRef, type RefObject } from "react";
import { Loader2 } from "lucide-react";

interface InfiniteScrollSentinelProps {
  loaded: number;
  total?: number;
  hasMore: boolean;
  isLoading: boolean;
  isFetchingMore: boolean;
  onLoadMore: () => void;
  rootRef?: RefObject<Element | null>;
  itemLabel?: string;
  className?: string;
}

export function InfiniteScrollSentinel({
  loaded,
  total,
  hasMore,
  isLoading,
  isFetchingMore,
  onLoadMore,
  rootRef,
  itemLabel = "items",
  className = "",
}: InfiniteScrollSentinelProps) {
  const sentinelRef = useRef<HTMLDivElement>(null);
  const onLoadMoreRef = useRef(onLoadMore);
  onLoadMoreRef.current = onLoadMore;

  useEffect(() => {
    if (!hasMore || isLoading || isFetchingMore) return;
    const node = sentinelRef.current;
    if (!node || typeof IntersectionObserver === "undefined") return;

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          onLoadMoreRef.current();
        }
      },
      {
        root: rootRef?.current ?? null,
        rootMargin: "240px 0px",
        threshold: 0,
      }
    );

    observer.observe(node);
    return () => observer.disconnect();
  }, [hasMore, isLoading, isFetchingMore, rootRef, loaded]);

  if (isLoading && loaded === 0) return null;
  if (loaded === 0 && !hasMore) return null;

  const totalLabel = typeof total === "number" ? ` of ${total}` : "";

  return (
    <div
      ref={sentinelRef}
      className={`flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs text-slate-500 ${className}`}
    >
      <span className="tabular-nums">
        Showing <strong className="font-medium text-slate-700">{loaded}</strong>
        {totalLabel} {itemLabel}
      </span>
      <div className="flex items-center gap-2">
        {isFetchingMore ? (
          <span className="inline-flex items-center gap-1.5 text-slate-600">
            <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            Loading more…
          </span>
        ) : hasMore ? (
          <button
            type="button"
            onClick={() => onLoadMoreRef.current()}
            className="btn-secondary text-xs py-1 px-3 min-h-[32px]"
          >
            Load more
          </button>
        ) : (
          <span className="text-[11px] text-slate-400">
            {typeof total === "number" && total > 0 ? "All loaded" : "End of list"}
          </span>
        )}
      </div>
    </div>
  );
}
