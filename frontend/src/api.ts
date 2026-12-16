export type DocStatus = "queued" | "processing" | "completed" | "needs_review" | "failed";
export type InvoiceStatus = "validated" | "needs_review" | "approved" | "rejected";

export interface DocumentOut {
  id: string;
  filename: string;
  file_type: string;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  status: DocStatus;
  error: string | null;
  page_count: number | null;
  pages_processed: number;
  ocr_pages: number;
  warnings: string[];
  processing_ms: number | null;
  created_at: string;
  updated_at: string;
  invoice_count: number;
  review_count: number;
}

export interface LineItem {
  description: string | null;
  quantity: number | null;
  unit_price: number | null;
  amount: number | null;
  confidence?: number | null;
}

export interface LineItemInput {
  description: string | null;
  quantity: number | null;
  unit_price: number | null;
  amount: number | null;
}

export interface Issue {
  id: string;
  code: string;
  severity: "error" | "warning" | "info";
  field: string | null;
  message: string;
  related_invoice_id: string | null;
}

export interface InvoiceOut {
  id: string;
  document_id: string;
  source_ref: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  subtotal: number | null;
  tax: number | null;
  total: number | null;
  currency: string | null;
  line_items: LineItem[];
  confidence: Record<string, number>;
  extraction_method: string | null;
  status: InvoiceStatus;
  corrected: boolean;
  issues: Issue[];
  updated_at: string;
}

export interface EventOut {
  id: string;
  stage: string;
  status: string;
  message: string | null;
  duration_ms: number | null;
  created_at: string;
}

export interface JobOut {
  id: string;
  status: string;
  attempts: number;
  max_attempts: number;
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface DocumentDetail extends DocumentOut {
  invoices: InvoiceOut[];
  events: EventOut[];
  jobs: JobOut[];
}

export interface PageOut {
  page_number: number;
  label: string | null;
  method: string | null;
  ocr_confidence: number | null;
  text: string;
}

export interface DocStatusOut {
  id?: string;
  status: DocStatus;
  progress: number;
  pages_processed: number;
  page_count: number | null;
  error?: string | null;
}

export interface UploadResponse {
  accepted: DocumentOut[];
  rejected: { filename: string; reason: string }[];
}

export interface DocumentList {
  total: number;
  items: DocumentOut[];
}

export interface InvoiceListItem {
  id: string;
  document_id: string;
  source_ref: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  total: number | null;
  currency: string | null;
  status: InvoiceStatus;
  corrected: boolean;
  extraction_method: string | null;
  issue_count: number;
  filename: string;
}

export interface InvoiceList {
  total: number;
  items: InvoiceListItem[];
}

export interface Correction {
  id: string;
  field: string;
  old_value: string | null;
  new_value: string | null;
  created_at: string;
}

export interface Stats {
  documents: Record<string, number>;
  invoices: Record<string, number>;
  issues: Record<string, number>;
  jobs: Record<string, number>;
  avg_processing_ms: number | null;
}

export type SearchMode = "keyword" | "semantic" | "hybrid";

export interface SearchResult {
  document_id: string;
  invoice_id: string | null;
  kind: string;
  snippet: string;
  score: number;
  filename: string;
  invoice_number: string | null;
  supplier_name: string | null;
  total: number | null;
  currency: string | null;
  status: string | null;
}

export interface SearchResponse {
  query: string;
  mode: SearchMode;
  took_ms: number;
  results: SearchResult[];
}

export interface InvoicePatch {
  invoice_number?: string | null;
  invoice_date?: string | null;
  supplier_name?: string | null;
  customer_name?: string | null;
  subtotal?: number | null;
  tax?: number | null;
  total?: number | null;
  currency?: string | null;
  line_items?: LineItemInput[];
}

const BASE: string = import.meta.env.VITE_API_BASE ?? "";
const API_KEY: string = import.meta.env.VITE_API_KEY ?? "";

export const hasApiKey = API_KEY !== "";

function authHeaders(): Record<string, string> {
  return API_KEY ? { "X-API-Key": API_KEY } : {};
}

function formatDetail(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => {
        if (d && typeof d === "object" && "msg" in d) {
          const e = d as { msg: unknown; loc?: unknown };
          const loc = Array.isArray(e.loc) ? e.loc.filter((p) => p !== "body").join(".") : "";
          return loc ? `${loc}: ${String(e.msg)}` : String(e.msg);
        }
        return typeof d === "string" ? d : JSON.stringify(d);
      })
      .join("; ");
  }
  if (detail && typeof detail === "object") return JSON.stringify(detail);
  return "";
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

function errorFromBody(status: number, text: string): ApiError {
  let msg = "";
  try {
    const body = JSON.parse(text) as { detail?: unknown };
    msg = formatDetail(body.detail);
  } catch {
    msg = text.trim().slice(0, 300);
  }
  return new ApiError(msg || `Request failed (${status})`, status);
}

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...authHeaders() };
  if (init.body !== undefined) headers["Content-Type"] = "application/json";
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { ...init, headers: { ...headers, ...(init.headers as Record<string, string> | undefined) } });
  } catch {
    throw new ApiError("Cannot reach the server", 0);
  }
  if (!res.ok) throw errorFromBody(res.status, await res.text());
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

type Params = Record<string, string | number | boolean | null | undefined>;

function qs(params: Params): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export function uploadDocuments(
  files: File[],
  onProgress: (percent: number) => void
): Promise<UploadResponse> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${BASE}/api/documents`);
    for (const [k, v] of Object.entries(authHeaders())) xhr.setRequestHeader(k, v);
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable) onProgress(Math.round((ev.loaded / ev.total) * 100));
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as UploadResponse);
        } catch {
          reject(new ApiError("Unexpected response from server", xhr.status));
        }
      } else {
        reject(errorFromBody(xhr.status, xhr.responseText));
      }
    };
    xhr.onerror = () => reject(new ApiError("Cannot reach the server", 0));
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    xhr.send(form);
  });
}

export const getDocumentStatus = (id: string) =>
  request<DocStatusOut>(`/api/documents/${id}/status`);

export const listDocuments = (p: Params) => request<DocumentList>(`/api/documents${qs(p)}`);

export const getDocument = (id: string) => request<DocumentDetail>(`/api/documents/${id}`);

export const getDocumentPages = (id: string, offset: number, limit: number) =>
  request<PageOut[]>(`/api/documents/${id}/pages${qs({ offset, limit })}`);

export const reprocessDocument = (id: string) =>
  request<unknown>(`/api/documents/${id}/reprocess`, { method: "POST" });

export const deleteDocument = (id: string) =>
  request<unknown>(`/api/documents/${id}`, { method: "DELETE" });

export const reprocessFailed = () =>
  request<unknown>(`/api/jobs/reprocess-failed`, { method: "POST" });

export const documentFileUrl = (id: string) => `${BASE}/api/documents/${id}/file`;

export async function openDocumentFile(id: string): Promise<void> {
  let res: Response;
  try {
    res = await fetch(documentFileUrl(id), { headers: authHeaders() });
  } catch {
    throw new ApiError("Cannot reach the server", 0);
  }
  if (!res.ok) throw errorFromBody(res.status, await res.text());
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  window.open(url, "_blank", "noopener");
  window.setTimeout(() => URL.revokeObjectURL(url), 60000);
}

export const listInvoices = (p: Params) => request<InvoiceList>(`/api/invoices${qs(p)}`);

export const getInvoice = (id: string) => request<InvoiceOut>(`/api/invoices/${id}`);

export const patchInvoice = (id: string, body: InvoicePatch) =>
  request<InvoiceOut>(`/api/invoices/${id}`, { method: "PATCH", body: JSON.stringify(body) });

export const revalidateInvoice = (id: string) =>
  request<InvoiceOut>(`/api/invoices/${id}/revalidate`, { method: "POST" });

export const approveInvoice = (id: string) =>
  request<InvoiceOut>(`/api/invoices/${id}/approve`, { method: "POST" });

export const rejectInvoice = (id: string) =>
  request<InvoiceOut>(`/api/invoices/${id}/reject`, { method: "POST" });

export const reopenInvoice = (id: string) =>
  request<InvoiceOut>(`/api/invoices/${id}/reopen`, { method: "POST" });

export const getCorrections = (id: string) =>
  request<Correction[]>(`/api/invoices/${id}/corrections`);

export const getStats = () => request<Stats>(`/api/stats`);

export const search = (q: string, mode: SearchMode, limit = 20) =>
  request<SearchResponse>(`/api/search${qs({ q, mode, limit })}`);
