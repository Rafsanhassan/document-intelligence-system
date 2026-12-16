import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  DocStatusOut, DocumentOut, errorMessage, getDocumentStatus, uploadDocuments,
} from "../api";
import { ErrorBanner, ProgressBar, StatusChip, isActive } from "../ui";

const ACCEPT = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv";

interface Tracked {
  doc: DocumentOut;
  live: DocStatusOut | null;
}

export default function UploadPage() {
  const [queued, setQueued] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [percent, setPercent] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [rejected, setRejected] = useState<{ filename: string; reason: string }[]>([]);
  const [tracked, setTracked] = useState<Tracked[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);

  const addFiles = useCallback((list: FileList | null) => {
    if (!list) return;
    const files = Array.from(list); // copy now: the list is emptied when the input is reset, before React applies the update
    setQueued((prev) => [...prev, ...files]);
  }, []);

  const submit = async () => {
    if (queued.length === 0) return;
    setUploading(true);
    setPercent(0);
    setError(null);
    setRejected([]);
    try {
      const res = await uploadDocuments(queued, setPercent);
      setRejected(res.rejected ?? []);
      setTracked((prev) => [
        ...res.accepted.map((doc) => ({ doc, live: null })),
        ...prev,
      ]);
      setQueued([]);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setUploading(false);
    }
  };

  const trackedRef = useRef(tracked);
  trackedRef.current = tracked;

  useEffect(() => {
    const timer = window.setInterval(async () => {
      const pending = trackedRef.current.filter((t) => isActive((t.live ?? t.doc).status));
      if (pending.length === 0) return;
      const results = await Promise.all(
        pending.map(async (t) => {
          try {
            return [t.doc.id, await getDocumentStatus(t.doc.id)] as const;
          } catch {
            return null;
          }
        })
      );
      const map = new Map<string, DocStatusOut>();
      for (const r of results) if (r) map.set(r[0], r[1]);
      if (map.size === 0) return;
      setTracked((prev) => prev.map((t) => (map.has(t.doc.id) ? { ...t, live: map.get(t.doc.id) ?? t.live } : t)));
    }, 1500);
    return () => window.clearInterval(timer);
  }, []);

  return (
    <div>
      <h1>Upload documents</h1>
      <ErrorBanner message={error} onClose={() => setError(null)} />

      <div
        className={`dropzone${dragging ? " dragging" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); addFiles(e.dataTransfer.files); }}
        onClick={() => inputRef.current?.click()}
      >
        <p><strong>Drag and drop files here</strong> or click to browse</p>
        <p className="muted">PDF, images (JPG, PNG, TIFF), Excel and CSV files</p>
        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ACCEPT}
          hidden
          onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }}
        />
      </div>

      {queued.length > 0 && (
        <div className="card">
          <h3>Ready to upload ({queued.length})</h3>
          <ul className="plain-list">
            {queued.map((f, i) => (
              <li key={`${f.name}-${i}`} className="row-between">
                <span>{f.name} <span className="muted">({(f.size / 1024).toFixed(0)} KB)</span></span>
                <button className="link-btn" disabled={uploading} onClick={() => setQueued((q) => q.filter((_, j) => j !== i))}>
                  Remove
                </button>
              </li>
            ))}
          </ul>
          {uploading && (
            <div className="upload-progress">
              <ProgressBar value={percent / 100} />
              <span className="muted">{percent}%</span>
            </div>
          )}
          <div className="actions">
            <button className="primary" disabled={uploading} onClick={submit}>
              {uploading ? "Uploading..." : "Upload"}
            </button>
            <button disabled={uploading} onClick={() => setQueued([])}>Clear</button>
          </div>
        </div>
      )}

      {rejected.length > 0 && (
        <div className="banner banner-warning">
          <strong>Some files were rejected</strong>
          <ul>
            {rejected.map((r, i) => (
              <li key={i}>{r.filename}: {r.reason}</li>
            ))}
          </ul>
        </div>
      )}

      <h2>This session's uploads</h2>
      {tracked.length === 0 ? (
        <p className="muted">No uploads yet.</p>
      ) : (
        <div className="card flush">
          <table>
            <thead>
              <tr><th>File</th><th>Status</th><th style={{ width: "40%" }}>Progress</th></tr>
            </thead>
            <tbody>
              {tracked.map(({ doc, live }) => {
                const status = live?.status ?? doc.status;
                const progress = live?.progress ?? 0;
                const done = live?.pages_processed ?? doc.pages_processed;
                const pages = live?.page_count ?? doc.page_count;
                return (
                  <tr key={doc.id}>
                    <td><Link to={`/documents/${doc.id}`}>{doc.filename}</Link></td>
                    <td><StatusChip status={status} /></td>
                    <td>
                      <div className="upload-progress">
                        <ProgressBar value={status === "queued" ? 0 : progress} />
                        <span className="muted nowrap">
                          {done}/{pages ?? "?"} pages
                        </span>
                      </div>
                      {live?.error && <div className="error-text">{live.error}</div>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
