import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  InvoiceOut, InvoicePatch, LineItemInput, approveInvoice, documentFileUrl, errorMessage, getCorrections, getInvoice,
  hasApiKey, openDocumentFile, patchInvoice, rejectInvoice, reopenInvoice, revalidateInvoice,
} from "../api";
import { ErrorBanner, StatusChip, fmtDate, useLoad } from "../ui";

type TextField = "invoice_number" | "invoice_date" | "supplier_name" | "customer_name" | "currency";
type NumField = "subtotal" | "tax" | "total";

const TEXT_FIELDS: { key: TextField; label: string; type?: string }[] = [
  { key: "invoice_number", label: "Invoice number" },
  { key: "invoice_date", label: "Invoice date", type: "date" },
  { key: "supplier_name", label: "Supplier" },
  { key: "customer_name", label: "Customer" },
  { key: "currency", label: "Currency" },
];
const NUM_FIELDS: { key: NumField; label: string }[] = [
  { key: "subtotal", label: "Subtotal" },
  { key: "tax", label: "Tax" },
  { key: "total", label: "Total" },
];

interface LineForm {
  description: string;
  quantity: string;
  unit_price: string;
  amount: string;
}

interface FormState {
  text: Record<TextField, string>;
  num: Record<NumField, string>;
  lines: LineForm[];
}

const numStr = (v: number | null | undefined) => (v === null || v === undefined ? "" : String(v));

function toForm(inv: InvoiceOut): FormState {
  return {
    text: {
      invoice_number: inv.invoice_number ?? "",
      invoice_date: inv.invoice_date ? inv.invoice_date.slice(0, 10) : "",
      supplier_name: inv.supplier_name ?? "",
      customer_name: inv.customer_name ?? "",
      currency: inv.currency ?? "",
    },
    num: { subtotal: numStr(inv.subtotal), tax: numStr(inv.tax), total: numStr(inv.total) },
    lines: inv.line_items.map((l) => ({
      description: l.description ?? "",
      quantity: numStr(l.quantity),
      unit_price: numStr(l.unit_price),
      amount: numStr(l.amount),
    })),
  };
}

function parseNum(s: string): number | null | undefined {
  const t = s.trim();
  if (t === "") return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : undefined;
}

function linesToInput(lines: LineForm[]): { items: LineItemInput[]; bad: boolean } {
  let bad = false;
  const items = lines.map((l) => {
    const q = parseNum(l.quantity);
    const u = parseNum(l.unit_price);
    const a = parseNum(l.amount);
    if (q === undefined || u === undefined || a === undefined) bad = true;
    return {
      description: l.description.trim() === "" ? null : l.description,
      quantity: q ?? null,
      unit_price: u ?? null,
      amount: a ?? null,
    };
  });
  return { items, bad };
}

function ConfBadge({ value, present }: { value: number | undefined; present: boolean }) {
  if (!present) return <span className="conf conf-none">not found</span>;
  if (value === undefined) return <span className="conf conf-none">n/a</span>;
  const cls = value >= 0.85 ? "conf-high" : value >= 0.6 ? "conf-mid" : "conf-low";
  return <span className={`conf ${cls}`}>{Math.round(value * 100)}%</span>;
}

export default function InvoiceEditorPage() {
  const { id = "" } = useParams();
  const { data: loaded, error: loadError, setData } = useLoad(() => getInvoice(id), [id]);
  const corrections = useLoad(() => getCorrections(id), [id]);
  const [form, setForm] = useState<FormState | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (loaded) setForm(toForm(loaded));
  }, [loaded]);

  const issueFields = useMemo(() => {
    const s = new Set<string>();
    loaded?.issues.forEach((i) => i.field && s.add(i.field));
    return s;
  }, [loaded]);

  const patch = useMemo(() => {
    if (!loaded || !form) return { body: {} as InvoicePatch, bad: false };
    const orig = toForm(loaded);
    const body: InvoicePatch = {};
    let bad = false;
    for (const { key } of TEXT_FIELDS) {
      if (form.text[key] !== orig.text[key]) {
        const v = form.text[key].trim();
        body[key] = v === "" ? null : key === "currency" ? v.toUpperCase() : v;
      }
    }
    for (const { key } of NUM_FIELDS) {
      if (form.num[key] !== orig.num[key]) {
        const n = parseNum(form.num[key]);
        if (n === undefined) bad = true;
        else body[key] = n;
      }
    }
    if (JSON.stringify(form.lines) !== JSON.stringify(orig.lines)) {
      const { items, bad: b } = linesToInput(form.lines);
      if (b) bad = true;
      body.line_items = items;
    }
    return { body, bad };
  }, [loaded, form]);

  const dirty = Object.keys(patch.body).length > 0;

  const applyResult = (inv: InvoiceOut) => {
    setData(inv);
    setForm(toForm(inv));
    void corrections.reload(true);
  };

  const save = async () => {
    if (patch.bad) {
      setError("Fix invalid numbers before saving.");
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const inv = await patchInvoice(id, patch.body);
      applyResult(inv);
      setNotice(inv.status === "validated"
        ? "Saved. Every check passes now, so the invoice is validated and has left the review queue."
        : "Saved, but some checks still fail. Correct those values too, or approve the invoice if they are right.");
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  const run = async (action: (id: string) => Promise<InvoiceOut>, done: string) => {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      applyResult(await action(id));
      setNotice(done);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  if (!loaded || !form) {
    return (
      <div>
        <ErrorBanner message={loadError} />
        {!loadError && <p className="muted">Loading...</p>}
      </div>
    );
  }

  const setText = (k: TextField, v: string) => setForm({ ...form, text: { ...form.text, [k]: v } });
  const setNum = (k: NumField, v: string) => setForm({ ...form, num: { ...form.num, [k]: v } });
  const setLine = (i: number, k: keyof LineForm, v: string) =>
    setForm({ ...form, lines: form.lines.map((l, j) => (j === i ? { ...l, [k]: v } : l)) });
  const addLine = () =>
    setForm({ ...form, lines: [...form.lines, { description: "", quantity: "", unit_price: "", amount: "" }] });
  const removeLine = (i: number) => setForm({ ...form, lines: form.lines.filter((_, j) => j !== i) });

  const openOriginal = hasApiKey ? (
    <button onClick={() => openDocumentFile(loaded.document_id).catch((e) => setError(errorMessage(e)))}>Open original file</button>
  ) : (
    <a className="btn" href={documentFileUrl(loaded.document_id)} target="_blank" rel="noreferrer">Open original file</a>
  );

  const fieldClass = (k: string) => (issueFields.has(k) ? "field flagged" : "field");
  const present = (k: string, v: string) => v.trim() !== "" || (loaded as unknown as Record<string, unknown>)[k] != null;

  const grouped = (["error", "warning", "info"] as const).map((sev) => ({
    sev,
    items: loaded.issues.filter((i) => i.severity === sev),
  }));

  return (
    <div>
      <p><Link to={`/documents/${loaded.document_id}`}>Back to source document</Link></p>
      <div className="row-between">
        <h1>Invoice {loaded.invoice_number ?? ""}</h1>
        <div className="actions">
          <StatusChip status={loaded.status} />
          {loaded.corrected && <span className="chip chip-completed">corrected</span>}
        </div>
      </div>
      <p className="muted">
        Source: {loaded.source_ref ?? "-"} | Extraction method: {loaded.extraction_method ?? "-"} | Updated {fmtDate(loaded.updated_at)}
      </p>
      <ErrorBanner message={error ?? loadError} onClose={() => setError(null)} />
      {notice && <div className="banner banner-info">{notice}</div>}

      {loaded.status === "needs_review" && (
        <div className="card">
          <h3>This invoice needs your review</h3>
          <ol>
            <li>Open the original file and compare it with the values below.</li>
            <li><strong>Something is wrong?</strong> Correct it and press <strong>Save changes</strong>.</li>
            <li><strong>Everything is right?</strong> Press <strong>Approve as correct</strong>.</li>
            <li><strong>Should it not be used?</strong> For an extra copy of the same invoice, press <strong>Reject</strong>.</li>
          </ol>
          <div className="actions">
            {openOriginal}
            <button className="primary" disabled={saving || dirty} onClick={() => run(approveInvoice, "Approved. The invoice has left the review queue.")}>
              Approve as correct
            </button>
            <button className="danger" disabled={saving || dirty} onClick={() => run(rejectInvoice, "Rejected. The invoice has left the review queue and stays on record.")}>
              Reject
            </button>
            {dirty && <span className="muted">Save or discard your changes first.</span>}
          </div>
        </div>
      )}
      {(loaded.status === "approved" || loaded.status === "rejected") && (
        <div className="card">
          <p>{loaded.status === "approved"
            ? "A reviewer checked this invoice and approved it as it is. The issues stay listed for the record."
            : "A reviewer rejected this invoice, so it should not be used. It stays on record, and other invoices are no longer compared with it."}</p>
          <div className="actions">
            {openOriginal}
            <button disabled={saving || dirty} onClick={() => run(reopenInvoice, "Back in the review queue.")}>Reopen review</button>
          </div>
        </div>
      )}

      <div className="two-col">
        <div>
          <div className="card">
            <h3>Fields</h3>
            <div className="form-grid">
              {TEXT_FIELDS.map(({ key, label, type }) => (
                <label key={key} className={fieldClass(key)}>
                  <span className="label-row">
                    {label}
                    <ConfBadge value={loaded.confidence[key]} present={present(key, form.text[key])} />
                  </span>
                  <input
                    type={type ?? "text"}
                    value={form.text[key]}
                    maxLength={key === "currency" ? 3 : undefined}
                    onChange={(e) => setText(key, e.target.value)}
                  />
                </label>
              ))}
              {NUM_FIELDS.map(({ key, label }) => (
                <label key={key} className={fieldClass(key)}>
                  <span className="label-row">
                    {label}
                    <ConfBadge value={loaded.confidence[key]} present={present(key, form.num[key])} />
                  </span>
                  <input
                    type="number"
                    step="any"
                    value={form.num[key]}
                    onChange={(e) => setNum(key, e.target.value)}
                  />
                </label>
              ))}
            </div>
          </div>

          <div className={`card flush${issueFields.has("line_items") ? " flagged-card" : ""}`}>
            <div className="row-between pad">
              <h3>Line items</h3>
              <button onClick={addLine}>Add row</button>
            </div>
            <table className="lines">
              <thead>
                <tr><th>Description</th><th>Quantity</th><th>Unit price</th><th>Amount</th><th>Qty x unit</th><th></th></tr>
              </thead>
              <tbody>
                {form.lines.map((l, i) => {
                  const q = parseNum(l.quantity);
                  const u = parseNum(l.unit_price);
                  const a = parseNum(l.amount);
                  const computed = typeof q === "number" && typeof u === "number" ? q * u : null;
                  const mismatch = computed !== null && typeof a === "number" && Math.abs(computed - a) > Math.max(0.02, Math.abs(q as number) * 0.005) + 1e-6;
                  return (
                    <tr key={i} className={mismatch ? "mismatch" : ""}>
                      <td><input value={l.description} onChange={(e) => setLine(i, "description", e.target.value)} /></td>
                      <td><input type="number" step="any" value={l.quantity} onChange={(e) => setLine(i, "quantity", e.target.value)} /></td>
                      <td><input type="number" step="any" value={l.unit_price} onChange={(e) => setLine(i, "unit_price", e.target.value)} /></td>
                      <td><input type="number" step="any" value={l.amount} onChange={(e) => setLine(i, "amount", e.target.value)} /></td>
                      <td className="nowrap">
                        {computed !== null ? computed.toFixed(2) : "-"}
                        {mismatch && <span className="mismatch-flag" title="Amount differs from quantity x unit price"> mismatch</span>}
                      </td>
                      <td><button className="danger" onClick={() => removeLine(i)}>Remove</button></td>
                    </tr>
                  );
                })}
                {form.lines.length === 0 && <tr><td colSpan={6} className="muted center">No line items.</td></tr>}
              </tbody>
            </table>
          </div>

          <div className="actions">
            <button className="primary" disabled={!dirty || saving} onClick={save}>
              {saving ? "Working..." : "Save changes"}
            </button>
            <button disabled={!dirty || saving} onClick={() => setForm(toForm(loaded))}>Discard changes</button>
            <button disabled={saving || dirty} onClick={() => run(revalidateInvoice, "Checks run again.")}>Run checks again</button>
          </div>
        </div>

        <div>
          <div className="card">
            <h3>Validation issues ({loaded.issues.length})</h3>
            {loaded.issues.length === 0 && <p className="muted">No issues.</p>}
            {grouped.map(({ sev, items }) =>
              items.length === 0 ? null : (
                <div key={sev} className="issue-group">
                  <div className={`issue-title sev-${sev}`}>{sev} ({items.length})</div>
                  <ul className="plain-list">
                    {items.map((i) => (
                      <li key={i.id} className={`issue sev-${sev}`}>
                        <strong>{i.code}</strong>
                        {i.field && <span className="muted"> [{i.field}]</span>}
                        <div>{i.message}</div>
                        {i.related_invoice_id && (
                          <Link to={`/invoices/${i.related_invoice_id}`}>View related invoice</Link>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )
            )}
          </div>

          <div className="card">
            <h3>Review history</h3>
            <ErrorBanner message={corrections.error} />
            {corrections.data && corrections.data.length === 0 && <p className="muted">No corrections yet.</p>}
            {corrections.data && corrections.data.length > 0 && (
              <ul className="history">
                {corrections.data.map((c) => (
                  <li key={c.id}>
                    <div className="history-head">
                      <strong>{c.field.replace(/_/g, " ")}</strong>
                      <span className="muted">{fmtDate(c.created_at)}</span>
                    </div>
                    <div className="history-change">
                      <span className="old">{fmtValue(c.old_value)}</span>
                      <span className="arrow">&rarr;</span>
                      <span className="new">{fmtValue(c.new_value)}</span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

function fmtValue(v: unknown): string {
  if (v === null || v === undefined || v === "") return "(empty)";
  if (Array.isArray(v)) return `${v.length} line item${v.length === 1 ? "" : "s"}`;
  if (typeof v === "object") return JSON.stringify(v);
  return String(v).replace(/^needs_review$/, "needs review");
}
