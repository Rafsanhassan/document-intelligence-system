import { useState } from "react";
import { Link } from "react-router-dom";
import { getStats, listInvoices } from "../api";
import { ErrorBanner, Pagination, StatusChip, fmtMoney, fmtMs, useLoad } from "../ui";

const LIMIT = 25;
const ISSUE_CODES = [
  "MISSING_FIELD", "INVALID_NUMBER", "INVALID_DATE", "LINE_ITEM_MATH", "SUBTOTAL_MISMATCH",
  "TOTAL_MISMATCH", "LOW_CONFIDENCE", "DUPLICATE_INVOICE", "CROSS_SOURCE_MISMATCH",
];
const SORTS: { value: string; label: string }[] = [
  { value: "-updated_at", label: "Recently updated" },
  { value: "updated_at", label: "Least recently updated" },
  { value: "-invoice_date", label: "Date (newest)" },
  { value: "invoice_date", label: "Date (oldest)" },
  { value: "-total", label: "Total (high to low)" },
  { value: "total", label: "Total (low to high)" },
  { value: "invoice_number", label: "Invoice number" },
  { value: "supplier_name", label: "Supplier" },
];

function Tile({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="tile">
      <div className="tile-value">{value}</div>
      <div className="tile-label">{label}</div>
    </div>
  );
}

export default function ReviewQueuePage() {
  const [showAll, setShowAll] = useState(false);
  const [f, setF] = useState({
    q: "", supplier: "", currency: "", issue_code: "", date_from: "", date_to: "",
    min_total: "", max_total: "", sort: "-updated_at",
  });
  const [offset, setOffset] = useState(0);

  const set = (k: keyof typeof f, v: string) => {
    setF((p) => ({ ...p, [k]: v }));
    setOffset(0);
  };

  const stats = useLoad(getStats, [], { refreshMs: 10000 });
  const { data, error, loading } = useLoad(
    () =>
      listInvoices({
        status: showAll ? undefined : "needs_review",
        ...f,
        limit: LIMIT,
        offset,
      }),
    [showAll, f, offset]
  );

  const s = stats.data;
  const sum = (r: Record<string, number> | undefined) =>
    r ? Object.values(r).reduce((a, b) => a + b, 0) : 0;

  return (
    <div>
      <h1>Review queue</h1>
      <p className="muted">Open an invoice, compare it with the original file, then correct the values, approve it as it is, or reject it.</p>
      <ErrorBanner message={stats.error} />
      {s && (
        <div className="tiles">
          <Tile label="Documents" value={sum(s.documents)} />
          <Tile label="Invoices" value={sum(s.invoices)} />
          <Tile label="Needs review" value={s.invoices["needs_review"] ?? 0} />
          <Tile label="Validated" value={s.invoices["validated"] ?? 0} />
          <Tile label="Approved" value={s.invoices["approved"] ?? 0} />
          <Tile label="Rejected" value={s.invoices["rejected"] ?? 0} />
          <Tile label="Failed documents" value={s.documents["failed"] ?? 0} />
          <Tile label="Jobs in flight" value={(s.jobs["queued"] ?? 0) + (s.jobs["processing"] ?? 0) + (s.jobs["running"] ?? 0)} />
          <Tile label="Avg processing" value={fmtMs(s.avg_processing_ms)} />
        </div>
      )}
      {s && Object.keys(s.issues).length > 0 && (
        <div className="card">
          <h3>Issues by type</h3>
          <div className="chips">
            {Object.entries(s.issues).map(([code, n]) => (
              <button key={code} className={`chip chip-btn${f.issue_code === code ? " selected" : ""}`}
                onClick={() => set("issue_code", f.issue_code === code ? "" : code)}>
                {code} {n}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="filters">
        <label className="grow">Search
          <input type="search" value={f.q} onChange={(e) => set("q", e.target.value)} placeholder="Number, supplier, file" />
        </label>
        <label>Supplier
          <input value={f.supplier} onChange={(e) => set("supplier", e.target.value)} />
        </label>
        <label>Currency
          <input value={f.currency} maxLength={3} size={4} onChange={(e) => set("currency", e.target.value.toUpperCase())} />
        </label>
        <label>Issue
          <select value={f.issue_code} onChange={(e) => set("issue_code", e.target.value)}>
            <option value="">Any</option>
            {ISSUE_CODES.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </label>
        <label>From
          <input type="date" value={f.date_from} onChange={(e) => set("date_from", e.target.value)} />
        </label>
        <label>To
          <input type="date" value={f.date_to} onChange={(e) => set("date_to", e.target.value)} />
        </label>
        <label>Min total
          <input type="number" value={f.min_total} onChange={(e) => set("min_total", e.target.value)} />
        </label>
        <label>Max total
          <input type="number" value={f.max_total} onChange={(e) => set("max_total", e.target.value)} />
        </label>
        <label>Sort
          <select value={f.sort} onChange={(e) => set("sort", e.target.value)}>
            {SORTS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </label>
        <label className="check">
          <input type="checkbox" checked={showAll} onChange={(e) => { setShowAll(e.target.checked); setOffset(0); }} />
          Show all invoices
        </label>
      </div>

      <ErrorBanner message={error} />
      <div className="card flush">
        <table>
          <thead>
            <tr>
              <th>Invoice</th><th>Supplier</th><th>Customer</th><th>Date</th><th>Total</th>
              <th>Status</th><th>Issues</th><th>Source</th>
            </tr>
          </thead>
          <tbody>
            {data?.items.map((i) => (
              <tr key={i.id}>
                <td><Link to={`/invoices/${i.id}`}>{i.invoice_number ?? "(no number)"}</Link></td>
                <td>{i.supplier_name ?? "-"}</td>
                <td>{i.customer_name ?? "-"}</td>
                <td className="nowrap">{i.invoice_date ?? "-"}</td>
                <td className="nowrap">{fmtMoney(i.total, i.currency)}</td>
                <td>
                  <StatusChip status={i.status} />
                  {i.corrected && <span className="muted"> corrected</span>}
                </td>
                <td>{i.issue_count}</td>
                <td>
                  <Link to={`/documents/${i.document_id}`}>{i.filename}</Link>
                  {i.source_ref && <span className="muted"> {i.source_ref}</span>}
                </td>
              </tr>
            ))}
            {data && data.items.length === 0 && (
              <tr><td colSpan={8} className="muted center">No invoices match.</td></tr>
            )}
            {!data && loading && <tr><td colSpan={8} className="muted center">Loading...</td></tr>}
          </tbody>
        </table>
      </div>
      {data && <Pagination total={data.total} offset={offset} limit={LIMIT} onChange={setOffset} />}
    </div>
  );
}
