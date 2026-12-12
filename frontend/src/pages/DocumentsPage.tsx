import { useState } from "react";
import { Link } from "react-router-dom";
import {
  deleteDocument, errorMessage, listDocuments, reprocessDocument, reprocessFailed,
} from "../api";
import {
  ErrorBanner, Pagination, StatusChip, fmtDate, fmtMs, isActive, useLoad,
} from "../ui";

const LIMIT = 25;

export default function DocumentsPage() {
  const [status, setStatus] = useState("");
  const [fileType, setFileType] = useState("");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const { data, error, loading, reload } = useLoad(
    () => listDocuments({ status, file_type: fileType, q, limit: LIMIT, offset }),
    [status, fileType, q, offset],
    { refreshMs: 3000, shouldPoll: (d) => d.items.some((i) => isActive(i.status)) }
  );

  const run = async (fn: () => Promise<unknown>, okMsg?: string) => {
    setActionError(null);
    setNotice(null);
    try {
      await fn();
      if (okMsg) setNotice(okMsg);
      await reload(true);
    } catch (e) {
      setActionError(errorMessage(e));
    }
  };

  const change = <T,>(setter: (v: T) => void) => (v: T) => {
    setter(v);
    setOffset(0);
  };

  return (
    <div>
      <div className="row-between">
        <h1>Documents</h1>
        <button onClick={() => run(reprocessFailed, "Failed documents have been queued again.")}>
          Retry all failed
        </button>
      </div>
      <ErrorBanner message={error ?? actionError} onClose={() => setActionError(null)} />
      {notice && <div className="banner banner-info">{notice}</div>}

      <div className="filters">
        <label>Status
          <select value={status} onChange={(e) => change(setStatus)(e.target.value)}>
            <option value="">All</option>
            <option value="queued">Queued</option>
            <option value="processing">Processing</option>
            <option value="completed">Completed</option>
            <option value="needs_review">Needs review</option>
            <option value="failed">Failed</option>
          </select>
        </label>
        <label>Type
          <select value={fileType} onChange={(e) => change(setFileType)(e.target.value)}>
            <option value="">All</option>
            <option value="pdf">PDF</option>
            <option value="image">Image</option>
            <option value="xlsx">Excel (XLSX)</option>
            <option value="xls">Excel (XLS)</option>
            <option value="csv">CSV</option>
          </select>
        </label>
        <label className="grow">Filename
          <input type="search" value={q} placeholder="Search filename" onChange={(e) => change(setQ)(e.target.value)} />
        </label>
      </div>

      <div className="card flush">
        <table>
          <thead>
            <tr>
              <th>Filename</th><th>Type</th><th>Status</th><th>Pages</th>
              <th>Invoices</th><th>Processing time</th><th>Uploaded</th><th></th>
            </tr>
          </thead>
          <tbody>
            {data?.items.map((d) => (
              <tr key={d.id}>
                <td><Link to={`/documents/${d.id}`}>{d.filename}</Link></td>
                <td>{d.file_type}</td>
                <td><StatusChip status={d.status} /></td>
                <td>
                  {d.pages_processed}/{d.page_count ?? "?"}
                  {d.ocr_pages > 0 && <span className="muted"> ({d.ocr_pages} OCR)</span>}
                </td>
                <td>
                  {d.invoice_count}
                  {d.review_count > 0 && <span className="muted"> ({d.review_count} to review)</span>}
                </td>
                <td>{fmtMs(d.processing_ms)}</td>
                <td className="nowrap">{fmtDate(d.created_at)}</td>
                <td className="nowrap">
                  <button onClick={() => run(() => reprocessDocument(d.id))}>Reprocess</button>{" "}
                  <button
                    className="danger"
                    onClick={() => {
                      if (window.confirm(`Delete "${d.filename}"? This cannot be undone.`)) {
                        void run(() => deleteDocument(d.id));
                      }
                    }}
                  >
                    Delete
                  </button>
                </td>
              </tr>
            ))}
            {data && data.items.length === 0 && (
              <tr><td colSpan={8} className="muted center">No documents found.</td></tr>
            )}
            {!data && loading && (
              <tr><td colSpan={8} className="muted center">Loading...</td></tr>
            )}
          </tbody>
        </table>
      </div>
      {data && <Pagination total={data.total} offset={offset} limit={LIMIT} onChange={setOffset} />}
    </div>
  );
}
