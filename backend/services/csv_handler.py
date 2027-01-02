"""
services/csv_handler.py - Safe CSV upload validation, parsing, and email regex validation.

Why this file exists:
- Allows a Project Manager to send the same checklist to multiple recipients from a CSV file.
- Enforces security checks before reading: `.csv` extension only, sanitized filename,
  and a 2 MB maximum size limit.
- Uses a regular expression (`re`) to separate valid email addresses from malformed rows
  so one typo doesn't silently break the batch.
"""

import csv
import re
from pathlib import Path
from typing import Any

from werkzeug.utils import secure_filename

# Pragmatic regex for standard email addresses (e.g., name@domain.edu)
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

ALLOWED_EXTENSIONS = {"csv"}
MAX_FILE_SIZE_BYTES = 2 * 1024 * 1024  # 2 MB


def is_valid_email(address: str) -> bool:
    """Return True if the trimmed string matches a valid email address format."""
    if not address:
        return False
    return bool(EMAIL_REGEX.match(address.strip()))


def is_allowed_csv_filename(filename: str) -> bool:
    """Return True only when the filename has a `.csv` extension."""
    if not filename or "." not in filename:
        return False
    extension = filename.rsplit(".", 1)[1].lower()
    return extension in ALLOWED_EXTENSIONS


def sanitize_csv_filename(filename: str) -> str:
    """
    Sanitize an uploaded filename using Werkzeug's `secure_filename`
    to strip path traversal characters (e.g. `../`).
    """
    cleaned = secure_filename(filename or "")
    return cleaned


def parse_recipients_from_csv(file_path: Path | str) -> dict[str, Any]:
    """
    Parse email addresses from a CSV file.

    Supported formats:
    - A header row containing an `email` column (case-insensitive), e.g.:
        name,email
        Alice,alice@example.com
    - OR a simple single-column CSV without a header containing emails.

    Returns a dictionary:
        {
            "valid_emails": ["alice@example.com", ...],   # unique, preserves order
            "invalid_entries": ["bad-email", ...],        # rejected malformed values
            "total_rows_checked": int,
        }
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"CSV file not found: {path}")

    if path.stat().st_size > MAX_FILE_SIZE_BYTES:
        raise ValueError("CSV file exceeds the 2 MB size limit.")

    valid_emails: list[str] = []
    seen: set[str] = set()
    invalid_entries: list[str] = []
    total_rows_checked = 0

    with path.open(mode="r", encoding="utf-8-sig", newline="") as csv_file:
        sample = csv_file.read(2048)
        csv_file.seek(0)

        if not sample.strip():
            return {
                "valid_emails": [],
                "invalid_entries": [],
                "total_rows_checked": 0,
            }

        reader = csv.reader(csv_file)
        rows = [row for row in reader if any(cell.strip() for cell in row)]

        if not rows:
            return {
                "valid_emails": [],
                "invalid_entries": [],
                "total_rows_checked": 0,
            }

        # Check if the first row looks like a header containing an "email" column
        first_row_lower = [cell.strip().lower() for cell in rows[0]]
        email_col_index = None
        start_row = 0

        for idx, header in enumerate(first_row_lower):
            if header in ("email", "email_address", "recipient", "mail"):
                email_col_index = idx
                start_row = 1
                break

        for row in rows[start_row:]:
            total_rows_checked += 1
            if email_col_index is not None:
                candidate = row[email_col_index].strip() if email_col_index < len(row) else ""
            else:
                # Without a recognized header, look for the first non-empty cell
                candidate = row[0].strip()

            if not candidate:
                invalid_entries.append("(empty email)")
                continue

            if is_valid_email(candidate):
                normalized = candidate.lower()
                if normalized not in seen:
                    seen.add(normalized)
                    valid_emails.append(candidate)
            else:
                invalid_entries.append(candidate)

    return {
        "valid_emails": valid_emails,
        "invalid_entries": invalid_entries,
        "total_rows_checked": total_rows_checked,
    }


def save_and_validate_csv_upload(file_storage, upload_folder: Path | str) -> dict[str, Any]:
    """
    Validate a Flask `FileStorage` upload, save it safely inside `upload_folder`,
    parse its email addresses, and return a structured result dict.

    Raises ValueError on disallowed extension, missing filename, or size > 2 MB.
    """
    original_name = getattr(file_storage, "filename", "") or ""
    if not original_name.strip():
        raise ValueError("No CSV file selected.")

    if not is_allowed_csv_filename(original_name):
        raise ValueError("Only .csv files are allowed.")

    safe_name = sanitize_csv_filename(original_name)
    if not safe_name or not is_allowed_csv_filename(safe_name):
        raise ValueError("Invalid CSV filename after sanitization.")

    # Check actual stream size before writing to disk
    stream = file_storage.stream
    stream.seek(0, 2)  # jump to end
    size_bytes = stream.tell()
    stream.seek(0)     # rewind to start

    if size_bytes > MAX_FILE_SIZE_BYTES:
        raise ValueError("CSV file exceeds the 2 MB maximum upload limit.")

    target_dir = Path(upload_folder)
    target_dir.mkdir(parents=True, exist_ok=True)
    saved_path = target_dir / safe_name

    file_storage.save(str(saved_path))
    result = parse_recipients_from_csv(saved_path)
    result["saved_filename"] = safe_name
    result["saved_path"] = saved_path
    return result
