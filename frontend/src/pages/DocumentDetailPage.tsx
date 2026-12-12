import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  errorMessage, getDocument, getDocumentPages, documentFileUrl, hasApiKey,
  openDocumentFile, reprocessDocument,
} from "../api";
import {
  ErrorBanner, StatusChip, fmtDate, fmtMoney, fmtMs, fmtSize, isActive, useLoad,
} from "../ui";

const PAGE_SIZE = 5;

function PagesSection({ id, pageCount }: { id: string; pageCount: number | null }) {
  const [offset, setOffset] = useState(0);
  const { data, error, loading } = useLoad(
    () => getDocumentPages(id, offset, PAGE_SIZE),
    [id, offset]
  );
  const [active, setActive] = useState(0);
  const pages = data ?? [];
  const current = pages[Math.min(active, Math.max(pages.length - 1, 0))];
  const hasNext = pageCount !== null ? offset + PAGE_SIZE < pageCount : pages.length === PAGE_SIZE;

  return (
    <section>
      <h2>Extracted text</h2>
      <ErrorBanner message={error} />
      <div className="card">
        <div className="tabs">
          {pages.map((p, i) => (
            <button key={p.page_number} className={i === active ? "tab active" : "tab"} onClick={() => setActive(i)}>
              {p.label || `Page ${p.page_number}`}
            </button>
          ))}
          <span className="spacer" />
          <button disabled={offset === 0} onClick={() => { setOffset(Math.max(0, offset - PAGE_SIZE)); setActive(0); }}>
            Previous
          </button>
          <button disabled={!hasNext} onClick={() => { setOffset(offset + PAGE_SIZE); setActive(0); }}>
            Next
          </button>
        </div>
        {current ? (
          <>
            <div className="muted meta-line">
              Method: {current.method ?? "-"}
              {current.ocr_confidence !== null && ` | OCR confidence: ${(current.ocr_confidence * (current.ocr_confidence <= 1 ? 100 : 1)).toFixed(0)}%`}
            </div>
            <pre className="text-view">{current.text || "(no text)"}</pre>
          </>
        ) : (
          <p className="muted">{loading ? "Loading..." : "No extracted text available."}</p>
        )}
      </div>
    </section>
  );
}

export default function DocumentDetailPage() {
  const { id = "" } = useParams();
  const [actionError, setActionError] = useState<string | null>(null);

  const { data: doc, error, reload } = useLoad(() => getDocument(id), [id], {
    refreshMs: 2000,
    shouldPoll: (d) => isActive(d.status),
  });

  const reprocess = async () => {
    setActionError(null);
    try {
      await reprocessDocument(id);
      await reload(true);
    } catch (e) {
      setActionError(errorMessage(e));
    }
  };

  const openFile = async () => {
    setActionError(null);
    try {
      await openDocumentFile(id);
    } catch (e) {
      setActionError(errorMessage(e));
    }
  };

  if (!doc) {
    return (
      <div>
        <ErrorBanner message={error} />
        {!error && <p className="muted">Loading...</p>}
      </div>
    );
  }

  return (
    <div>
      <p><Link to="/documents">Back to documents</Link></p>
      <ErrorBanner message={error ?? actionError} onClose={() => setActionError(null)} />

      <div className="row-between">
        <h1>{doc.filename}</h1>
        <div className="actions">
          {hasApiKey ? (
            <button onClick={openFile}>Open original file</button>
          ) : (
            <a className="btn" href={documentFileUrl(doc.id)} target="_blank" rel="noreferrer">Open original file</a>
          )}
          <button onClick={reprocess}>Reprocess</button>
        </div>
      </div>

      <div className="card">
        <dl className="meta-grid">
          <div><dt>Status</dt><dd><StatusChip status={doc.status} /></dd></div>
          <div><dt>Type</dt><dd>{doc.file_type} ({doc.mime_type})</dd></div>
          <div><dt>Size</dt><dd>{fmtSize(doc.size_bytes)}</dd></div>
          <div><dt>Pages</dt><dd>{doc.pages_processed}/{doc.page_count ?? "?"}{doc.ocr_pages > 0 && ` (${doc.ocr_pages} OCR)`}</dd></div>
          <div><dt>Processing time</dt><dd>{fmtMs(doc.processing_ms)}</dd></div>
          <div><dt>Uploaded</dt><dd>{fmtDate(doc.created_at)}</dd></div>
          <div><dt>Updated</dt><dd>{fmtDate(doc.updated_at)}</dd></div>
          <div><dt>SHA-256</dt><dd className="mono small">{doc.sha256}</dd></div>
        </dl>
        {doc.error && <div className="banner banner-error">{doc.error}</div>}
        {doc.warnings.length > 0 && (
          <div className="banner banner-warning">
            <strong>Warnings</strong>
            <ul>{doc.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
          </div>
        )}
      </div>

      <section>
        <h2>Invoices ({doc.invoices.length})</h2>
        {doc.invoices.length === 0 ? (
          <p className="muted">No invoices extracted.</p>
        ) : (
          <div className="grid">
            {doc.invoices.map((inv) => (
              <Link key={inv.id} to={`/invoices/${inv.id}`} className="card invoice-card">
                <div className="row-between">
                  <strong>{inv.invoice_number ?? "No number"}</strong>
                  <StatusChip status={inv.status} />
                </div>
                <div>{inv.supplier_name ?? <span className="muted">Unknown supplier</span>}</div>
                <div className="big">{fmtMoney(inv.total, inv.currency)}</div>
                <div className="muted">
                  {inv.issues.length} issue{inv.issues.length === 1 ? "" : "s"}
                  {inv.source_ref && ` | ${inv.source_ref}`}
                </div>
              </Link>
            ))}
          </div>
        )}
      </section>

      <section>
        <h2>Processing history</h2>
        <div className="card flush">
          <table>
            <thead>
              <tr><th>Stage</th><th>Status</th><th>Message</th><th>Duration</th><th>Time</th></tr>
            </thead>
            <tbody>
              {doc.events.map((e) => (
                <tr key={e.id}>
                  <td>{e.stage}</td>
                  <td><StatusChip status={e.status} /></td>
                  <td>{e.message ?? "-"}</td>
                  <td>{e.duration_ms !== null ? `${e.duration_ms} ms` : "-"}</td>
                  <td className="nowrap">{fmtDate(e.created_at)}</td>
                </tr>
              ))}
              {doc.events.length === 0 && <tr><td colSpan={5} className="muted center">No events.</td></tr>}
            </tbody>
          </table>
        </div>
        <h3>Jobs</h3>
        <div className="card flush">
          <table>
            <thead>
              <tr><th>Status</th><th>Attempts</th><th>Error</th><th>Created</th><th>Finished</th></tr>
            </thead>
            <tbody>
              {doc.jobs.map((j) => (
                <tr key={j.id}>
                  <td><StatusChip status={j.status} /></td>
                  <td>{j.attempts}/{j.max_attempts}</td>
                  <td>{j.error ?? "-"}</td>
                  <td className="nowrap">{fmtDate(j.created_at)}</td>
                  <td className="nowrap">{fmtDate(j.finished_at)}</td>
                </tr>
              ))}
              {doc.jobs.length === 0 && <tr><td colSpan={5} className="muted center">No jobs.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>

      <PagesSection id={doc.id} pageCount={doc.page_count} />
    </div>
  );
}
