import { NavLink, Route, Routes } from "react-router-dom";
import UploadPage from "./pages/UploadPage";
import DocumentsPage from "./pages/DocumentsPage";
import DocumentDetailPage from "./pages/DocumentDetailPage";
import InvoiceEditorPage from "./pages/InvoiceEditorPage";
import ReviewQueuePage from "./pages/ReviewQueuePage";
import SearchPage from "./pages/SearchPage";

export default function App() {
  const cls = ({ isActive }: { isActive: boolean }) => (isActive ? "active" : "");
  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">Document Intelligence</div>
        <nav>
          <NavLink to="/" end className={cls}>Upload</NavLink>
          <NavLink to="/documents" className={cls}>Documents</NavLink>
          <NavLink to="/review" className={cls}>Review queue</NavLink>
          <NavLink to="/search" className={cls}>Search</NavLink>
        </nav>
      </header>
      <main className="content">
        <Routes>
          <Route path="/" element={<UploadPage />} />
          <Route path="/documents" element={<DocumentsPage />} />
          <Route path="/documents/:id" element={<DocumentDetailPage />} />
          <Route path="/invoices/:id" element={<InvoiceEditorPage />} />
          <Route path="/review" element={<ReviewQueuePage />} />
          <Route path="/search" element={<SearchPage />} />
          <Route path="*" element={<div className="card">Page not found.</div>} />
        </Routes>
      </main>
    </div>
  );
}
