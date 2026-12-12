import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

export function StatusChip({ status }: { status: string }) {
  return <span className={`chip chip-${status}`}>{status.replace(/_/g, " ")}</span>;
}

export function ErrorBanner({ message, onClose }: { message: string | null; onClose?: () => void }) {
  if (!message) return null;
  return (
    <div className="banner banner-error" role="alert">
      <span>{message}</span>
      {onClose && (
        <button className="link-btn" onClick={onClose}>Dismiss</button>
      )}
    </div>
  );
}

export function Pagination({
  total, offset, limit, onChange,
}: { total: number; offset: number; limit: number; onChange: (offset: number) => void }) {
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(offset + limit, total);
  return (
    <div className="pagination">
      <span className="muted">{from}-{to} of {total}</span>
      <button disabled={offset <= 0} onClick={() => onChange(Math.max(0, offset - limit))}>Previous</button>
      <button disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>Next</button>
    </div>
  );
}

export function ProgressBar({ value }: { value: number }) {
  const pct = Math.max(0, Math.min(100, Math.round(value * 100)));
  return (
    <div className="progress" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} role="progressbar">
      <div className="progress-fill" style={{ width: `${pct}%` }} />
    </div>
  );
}

export function DocLink({ id, children }: { id: string; children: React.ReactNode }) {
  return <Link to={`/documents/${id}`}>{children}</Link>;
}

export function fmtDate(s: string | null | undefined): string {
  if (!s) return "-";
  const d = new Date(s);
  return isNaN(d.getTime()) ? s : d.toLocaleString();
}

export function fmtMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "-";
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`;
}

export function fmtMoney(v: number | null | undefined, currency?: string | null): string {
  if (v === null || v === undefined) return "-";
  const n = v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return currency ? `${n} ${currency}` : n;
}

export function fmtSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export const isActive = (status: string) => status === "queued" || status === "processing";

/**
 * Loads data with a loader function. When `refreshMs` is given and `shouldPoll`
 * returns true for the current data, it reloads silently on that interval.
 */
export function useLoad<T>(
  loader: () => Promise<T>,
  deps: unknown[],
  opts: { refreshMs?: number; shouldPoll?: (data: T) => boolean } = {}
) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;
  const pollRef = useRef(opts.shouldPoll);
  pollRef.current = opts.shouldPoll;
  const seq = useRef(0);

  const reload = useCallback(async (silent = false) => {
    const my = ++seq.current;
    if (!silent) setLoading(true);
    try {
      const d = await loaderRef.current();
      if (my !== seq.current) return;
      setData(d);
      setError(null);
    } catch (e) {
      if (my !== seq.current) return;
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (my === seq.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
    return () => {
      seq.current++;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  const refreshMs = opts.refreshMs;
  useEffect(() => {
    if (!refreshMs || data === null) return;
    if (pollRef.current && !pollRef.current(data)) return;
    const t = window.setTimeout(() => void reload(true), refreshMs);
    return () => window.clearTimeout(t);
  }, [data, refreshMs, reload]);

  return { data, error, loading, reload, setData, setError };
}
