"""
tests/test_csv_and_pdf.py - Unit tests for CSV validation, ReportLab PDF generation,
and Demo Mode email sending.
"""

import io
import sys
from pathlib import Path

import pytest
from werkzeug.datastructures import FileStorage

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.csv_handler import (
    MAX_FILE_SIZE_BYTES,
    is_allowed_csv_filename,
    is_valid_email,
    parse_recipients_from_csv,
    sanitize_csv_filename,
    save_and_validate_csv_upload,
)
from services.email_service import send_email_with_checklist
from services.pdf_generator import generate_checklist_pdf


# ---------------------------------------------------------------------------
# Email & Filename Validation Tests
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "address,expected",
    [
        ("alice@example.com", True),
        ("student.name+1@college.edu", True),
        ("team_lead@sub.domain.org", True),
        ("not-an-email", False),
        ("missing-domain@", False),
        ("@missing-user.com", False),
        ("spaces inside@example.com", False),
        ("", False),
    ],
)
def test_is_valid_email(address, expected):
    assert is_valid_email(address) is expected


def test_allowed_csv_extensions_and_sanitization():
    assert is_allowed_csv_filename("recipients.csv") is True
    assert is_allowed_csv_filename("TEAM.CSV") is True
    assert is_allowed_csv_filename("notes.txt") is False
    assert is_allowed_csv_filename("script.exe") is False
    assert is_allowed_csv_filename("no_extension") is False

    # Path traversal characters must be stripped
    sanitized = sanitize_csv_filename("../../evil/path/recipients.csv")
    assert ".." not in sanitized
    assert "/" not in sanitized
    assert sanitized.endswith(".csv")


# ---------------------------------------------------------------------------
# CSV Parsing & Upload Size Limit Tests
# ---------------------------------------------------------------------------

def test_parse_csv_with_header_filters_invalid_and_duplicates(tmp_path):
    csv_file = tmp_path / "team.csv"
    csv_file.write_text(
        "name,email\n"
        "Alice,alice@example.com\n"
        "BadRow,invalid-email\n"
        "Bob,bob@college.edu\n"
        "Duplicate,ALICE@example.com\n"
        "Empty,\n",
        encoding="utf-8",
    )

    result = parse_recipients_from_csv(csv_file)
    assert result["valid_emails"] == ["alice@example.com", "bob@college.edu"]
    assert len(result["invalid_entries"]) == 2
    assert result["total_rows_checked"] == 5


def test_parse_headerless_single_column_csv(tmp_path):
    csv_file = tmp_path / "simple.csv"
    csv_file.write_text(
        "one@example.com\ntwo@example.com\nbad@@example\n",
        encoding="utf-8",
    )

    result = parse_recipients_from_csv(csv_file)
    assert result["valid_emails"] == ["one@example.com", "two@example.com"]
    assert result["invalid_entries"] == ["bad@@example"]


def test_parse_empty_csv_returns_no_recipients(tmp_path):
    csv_file = tmp_path / "empty.csv"
    csv_file.write_text("   \n\n", encoding="utf-8")

    result = parse_recipients_from_csv(csv_file)
    assert result["valid_emails"] == []
    assert result["invalid_entries"] == []
    assert result["total_rows_checked"] == 0


def test_save_and_validate_rejects_non_csv_extension(tmp_path):
    upload = FileStorage(stream=io.BytesIO(b"hello"), filename="malicious.txt")
    with pytest.raises(ValueError, match="Only .csv files are allowed"):
        save_and_validate_csv_upload(upload, tmp_path)


def test_save_and_validate_rejects_file_over_2mb(tmp_path):
    oversized = io.BytesIO(b"a" * (MAX_FILE_SIZE_BYTES + 1))
    upload = FileStorage(stream=oversized, filename="huge.csv")
    with pytest.raises(ValueError, match="2 MB"):
        save_and_validate_csv_upload(upload, tmp_path)


# ---------------------------------------------------------------------------
# ReportLab PDF Generator & Demo Email Tests
# ---------------------------------------------------------------------------

def test_generate_checklist_pdf_creates_valid_pdf(tmp_path):
    pdf_path = generate_checklist_pdf(
        recipient="stakeholder@example.com",
        subject="Milestone 1 & 2 <Review>",
        message="Please check all items.\nThank you!",
        items=["Login page design", "Test report", "User guide"],
        output_dir=tmp_path,
    )

    assert pdf_path.exists()
    assert pdf_path.suffix == ".pdf"
    raw_bytes = pdf_path.read_bytes()
    assert raw_bytes.startswith(b"%PDF-")
    assert len(raw_bytes) > 500


def test_generate_checklist_pdf_requires_at_least_one_item(tmp_path):
    with pytest.raises(ValueError, match="At least one checklist item"):
        generate_checklist_pdf(
            recipient="a@example.com",
            subject="Empty",
            message="No items",
            items=["   ", ""],
            output_dir=tmp_path,
        )


def test_email_service_demo_mode_never_fails_offline(tmp_path):
    pdf_path = generate_checklist_pdf(
        recipient="demo@example.com",
        subject="Demo Checklist",
        message="Testing offline demo send.",
        items=["Item A"],
        output_dir=tmp_path,
    )

    result = send_email_with_checklist(
        recipient="demo@example.com",
        subject="Demo Checklist",
        body="Testing offline demo send.",
        pdf_path=pdf_path,
        force_demo=True,
    )

    assert result["success"] is True
    assert result["sending_status"] == "Sent (Demo Mode)"
    assert result["mode"] == "demo"
