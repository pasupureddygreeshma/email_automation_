"""
config.py - Central configuration for the Secure Email Automation & Decision Tracker.

Why this file exists:
- Keeps all paths, upload limits, and environment-based email settings in one place.
- Prevents hardcoding passwords or secrets directly in source code.
- Lets the app safely default to "Demo / Simulated Send Mode" when SMTP credentials
  are not set, so demos and college vivas work reliably offline.
"""

import logging
import os
from pathlib import Path

# Root directory of the Flask project (secure_email_tracker/)
BASE_DIR = Path(__file__).resolve().parent


class Config:
    """Application settings loaded from safe defaults and environment variables."""

    # Flask session signing key (override via FLASK_SECRET_KEY in production)
    SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "dev-capstone-secret-change-in-production")

    # Core file paths
    DATABASE_PATH = BASE_DIR / "tracker.db"
    UPLOAD_FOLDER = BASE_DIR / "uploads"
    PDF_FOLDER = BASE_DIR / "generated_pdfs"
    LOG_FILE = BASE_DIR / "app.log"

    # CSV upload security restrictions
    ALLOWED_EXTENSIONS = {"csv"}
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024  # 2 MB maximum upload size

    # Optional Live SMTP settings (read strictly from environment variables)
    # Never hardcode or log SMTP_APP_PASSWORD or any credential.
    SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
    SMTP_USER = os.environ.get("SMTP_USER", "").strip()
    SMTP_APP_PASSWORD = os.environ.get("SMTP_APP_PASSWORD", "").strip()

    # Demo / Simulated Send Mode toggle:
    # - Enabled by default ("true") for safe offline testing.
    # - Also enforced automatically if SMTP credentials are missing.
    _DEMO_ENV = os.environ.get("DEMO_MODE", "true").strip().lower()
    DEMO_MODE_REQUESTED = _DEMO_ENV in ("true", "1", "yes", "on")

    @classmethod
    def is_smtp_configured(cls) -> bool:
        """Return True only when both SMTP_USER and SMTP_APP_PASSWORD are provided."""
        return bool(cls.SMTP_USER and cls.SMTP_APP_PASSWORD)

    @classmethod
    def is_demo_mode(cls) -> bool:
        """Return True when the app should simulate sending instead of using live SMTP."""
        return cls.DEMO_MODE_REQUESTED or not cls.is_smtp_configured()

    @classmethod
    def get_sending_mode_label(cls) -> str:
        """Human-readable label for the UI banner."""
        return "Demo Mode (Simulated Send)" if cls.is_demo_mode() else "Live SMTP Mode"

    @classmethod
    def ensure_directories(cls) -> None:
        """Create required runtime directories if they do not exist yet."""
        cls.UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
        cls.PDF_FOLDER.mkdir(parents=True, exist_ok=True)


def configure_logging() -> logging.Logger:
    """
    Configure application logging to app.log.

    Privacy rule:
    - Log only operational events and error types (never email bodies or credentials).
    """
    logger = logging.getLogger("secure_email_tracker")
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.FileHandler(Config.LOG_FILE, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger
