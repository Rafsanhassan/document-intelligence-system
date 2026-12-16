"""Runtime configuration, read from environment variables (or a .env file)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(BASE_DIR.parent / ".env", BASE_DIR / ".env"), env_ignore_empty=True, extra="ignore")

    # Storage
    database_url: str = f"sqlite:///{(BASE_DIR.parent / 'data' / 'docintel.db').as_posix()}"
    storage_dir: Path = BASE_DIR.parent / "data" / "uploads"

    # Security
    api_key: str = ""  # when set, every /api route except /api/health needs the X-API-Key header
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    trust_proxy_headers: bool = False  # true only when every request arrives through our own reverse proxy
    max_upload_mb: int = 200
    max_files_per_request: int = 50

    # Workers
    embedded_worker: bool = True  # run worker threads inside the API process (local/dev)
    worker_threads: int = 2
    job_max_attempts: int = 3
    job_lock_timeout_s: int = 1800
    worker_poll_interval_s: float = 1.0

    # Processing
    pdf_text_min_chars: int = 25  # below this a PDF page is treated as scanned and OCR'd
    ocr_dpi: int = 200
    ocr_retry_confidence: float = 0.85  # below this, OCR is retried on an enhanced image
    max_pdf_pages: int = 5000

    # Extraction
    extractor: str = "auto"  # auto | rules | llm
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_rpm: int = 15  # requests per minute per process; 15 is the free-tier limit, 0 = unlimited
    llm_timeout_s: float = 60.0
    llm_max_chars: int = 24000
    date_order: str = "MDY"  # how to read 03/06/2026 when nothing else in the document settles it: MDY or DMY
    low_confidence_threshold: float = 0.6

    # Validation
    amount_tolerance: float = 0.02

    # Search
    embedding_provider: str = "fastembed"  # fastembed | hash
    embedding_model: str = "BAAI/bge-small-en-v1.5"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def use_llm(self) -> bool:
        if self.extractor == "rules":
            return False
        if self.extractor == "llm":
            return True
        return bool(self.gemini_api_key)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.storage_dir.mkdir(parents=True, exist_ok=True)
    if s.database_url.startswith("sqlite:///"):
        Path(s.database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    return s
