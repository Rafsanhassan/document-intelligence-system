import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { SearchMode, SearchResponse, errorMessage, search } from "../api";
import { ErrorBanner, StatusChip, fmtMoney } from "../ui";

const MODES: SearchMode[] = ["keyword", "semantic", "hybrid"];

export default function SearchPage() {
  const [q, setQ] = useState("");
  const [mode, setMode] = useState<SearchMode>("hybrid");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [res, setRes] = useState<SearchResponse | null>(null);

  const run = async (query: string, m: SearchMode) => {
    if (!query.trim()) return;
    setBusy(true);
    setError(null);
    try {
      setRes(await search(query.trim(), m, 20));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void run(q, mode);
  };

  return (
    <div>
      <h1>Search</h1>
      <form className="search-bar" onSubmit={onSubmit}>
        <input
          type="search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search documents and invoices"
          autoFocus
        />
        <div className="segmented">
          {MODES.map((m) => (
            <button
              type="button"
              key={m}
              className={m === mode ? "active" : ""}
              onClick={() => { setMode(m); void run(q, m); }}
            >
              {m}
            </button>
          ))}
        </div>
        <button className="primary" type="submit" disabled={busy || !q.trim()}>
          {busy ? "Searching..." : "Search"}
        </button>
      </form>
      <ErrorBanner message={error} />

      {res && (
        <>
          <p className="muted">
            {res.results.length} result{res.results.length === 1 ? "" : "s"} for "{res.query}" ({res.mode}) in {res.took_ms} ms
          </p>
          <div className="results">
            {res.results.map((r, i) => (
              <div key={`${r.document_id}-${r.invoice_id ?? "doc"}-${i}`} className="card result">
                <div className="row-between">
                  <div>
                    <span className="chip chip-kind">{r.kind}</span>{" "}
                    {r.invoice_id ? (
                      <Link to={`/invoices/${r.invoice_id}`}>{r.invoice_number ?? "Invoice"}</Link>
                    ) : (
                      <Link to={`/documents/${r.document_id}`}>{r.filename}</Link>
                    )}
                  </div>
                  <span className="muted">score {r.score.toFixed(3)}</span>
                </div>
                <p className="snippet">{r.snippet}</p>
                <div className="muted result-meta">
                  <Link to={`/documents/${r.document_id}`}>{r.filename}</Link>
                  {r.supplier_name && <span> | {r.supplier_name}</span>}
                  {r.total !== null && <span> | {fmtMoney(r.total, r.currency)}</span>}
                  {r.status && <> | <StatusChip status={r.status} /></>}
                </div>
              </div>
            ))}
            {res.results.length === 0 && <p className="muted">No results.</p>}
          </div>
        </>
      )}
    </div>
  );
}
