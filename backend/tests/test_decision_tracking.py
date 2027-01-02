"""
tests/test_decision_tracking.py - Tests for SQLite constraints, append-only decision
audit history, follow-up filtering, and Flask end-to-end routes.
"""

import sqlite3
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import app as flask_app
import database
from config import Config
from services.followup_service import generate_followup_draft


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    """Redirect DB, PDF, and upload paths to an isolated temp directory per test."""
    db_path = tmp_path / "test_tracker.db"
    pdf_dir = tmp_path / "pdfs"
    upload_dir = tmp_path / "uploads"
    pdf_dir.mkdir()
    upload_dir.mkdir()

    monkeypatch.setattr(Config, "DATABASE_PATH", db_path)
    monkeypatch.setattr(Config, "PDF_FOLDER", pdf_dir)
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", upload_dir)
    monkeypatch.setattr(Config, "DEMO_MODE_REQUESTED", True)

    database.init_db(db_path)
    return {"db_path": db_path, "pdf_dir": pdf_dir, "upload_dir": upload_dir}


# ---------------------------------------------------------------------------
# Database & Append-Only Audit History Tests
# ---------------------------------------------------------------------------

def test_foreign_key_enforcement_blocks_orphan_items(isolated_env):
    conn = database.get_connection(isolated_env["db_path"])
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO project_items (email_id, item_name) VALUES (?, ?)",
                (9999, "Orphan Deliverable"),
            )
    finally:
        conn.close()


def test_new_items_always_start_as_pending(isolated_env):
    db_path = isolated_env["db_path"]
    email_id = database.create_email(
        "reviewer@example.com", "Kickoff", "Review items.", None, "Sent (Demo Mode)", db_path=db_path
    )
    database.add_project_items(email_id, ["Design", "Report", "Guide"], db_path=db_path)

    items = database.get_items_for_email(email_id, db_path=db_path)
    assert len(items) == 3
    assert all(item["current_status"] == "Pending" for item in items)


def test_updating_decision_appends_history_instead_of_overwriting(isolated_env):
    db_path = isolated_env["db_path"]
    email_id = database.create_email(
        "pm@example.com", "Sprint Review", "Please review.", None, "Sent (Demo Mode)", db_path=db_path
    )
    item_ids = database.add_project_items(email_id, ["Test report"], db_path=db_path)
    item_id = item_ids[0]

    # First decision: Change Requested
    database.record_decision(
        item_id, "Change Requested", "Change Requested", "Please update section 2.", db_path=db_path
    )
    # Second decision: Approved after fix
    database.record_decision(
        item_id, "Approved", "Approved", "Updated report looks good.", db_path=db_path
    )

    history = database.get_decision_history_for_email(email_id, db_path=db_path)
    items = database.get_items_for_email(email_id, db_path=db_path)

    # Both decisions remain in the audit trail (newest first)
    assert len(history) == 2
    assert history[0]["final_status"] == "Approved"
    assert history[1]["final_status"] == "Change Requested"
    assert history[1]["evidence_sentence"] == "Please update section 2."
    # Current status reflects latest decision
    assert items[0]["current_status"] == "Approved"


def test_record_decision_rejects_invalid_status(isolated_env):
    db_path = isolated_env["db_path"]
    email_id = database.create_email(
        "pm@example.com", "Test", "Body", None, "Sent (Demo Mode)", db_path=db_path
    )
    item_id = database.add_project_items(email_id, ["Item 1"], db_path=db_path)[0]

    with pytest.raises(ValueError, match="Invalid final_status"):
        database.record_decision(item_id, "Pending", "Maybe", "", db_path=db_path)


# ---------------------------------------------------------------------------
# Follow-up Filtering Unit Tests
# ---------------------------------------------------------------------------

def test_followup_draft_includes_only_unresolved_items():
    items = [
        {"item_id": 1, "item_name": "Login page design", "current_status": "Approved"},
        {"item_id": 2, "item_name": "Test report", "current_status": "Change Requested"},
        {"item_id": 3, "item_name": "User guide", "current_status": "Pending"},
    ]
    draft = generate_followup_draft("stakeholder@example.com", "Milestone 1", items)

    assert draft["needs_followup"] is True
    assert len(draft["unresolved_items"]) == 2
    assert "Test report" in draft["draft_message"]
    assert "User guide" in draft["draft_message"]
    assert "Login page design" not in draft["draft_message"]


def test_followup_draft_not_needed_when_all_items_approved():
    items = [
        {"item_id": 1, "item_name": "Login page design", "current_status": "Approved"},
        {"item_id": 2, "item_name": "Test report", "current_status": "Approved"},
    ]
    draft = generate_followup_draft("stakeholder@example.com", "Milestone 1", items)

    assert draft["needs_followup"] is False
    assert draft["draft_message"] == ""
    assert "No follow-up" in draft["message"]


# ---------------------------------------------------------------------------
# End-to-End Flask Route Tests
# ---------------------------------------------------------------------------

def test_full_end_to_end_workflow(isolated_env):
    db_path = isolated_env["db_path"]
    client = flask_app.app.test_client()

    # 1. Compose email with 3 checklist items
    r_compose = client.post(
        "/compose",
        data={
            "recipient": "stakeholder@example.com",
            "subject": "Capstone Review",
            "message": "Please review all deliverables.",
            "items[]": ["Login page design", "Test report", "User guide"],
        },
    )
    assert r_compose.status_code == 200
    emails = database.get_all_emails(db_path=db_path)
    assert len(emails) == 1
    email_id = emails[0]["email_id"]
    pdf_name = emails[0]["pdf_filename"]
    assert (isolated_env["pdf_dir"] / pdf_name).exists()

    # 2. PDF route blocks traversal
    assert client.get("/pdf/../config.py").status_code == 400

    # 3. Analyze reply does NOT persist anything automatically
    r_analyze = client.post(
        f"/email/{email_id}",
        data={
            "action": "analyze",
            "reply_text": (
                "Login page design is approved. "
                "Please update the test report. "
                "The user guide is still under review."
            ),
        },
    )
    assert r_analyze.status_code == 200
    assert len(database.get_decision_history_for_email(email_id, db_path=db_path)) == 0

    # 4. Save decisions (keeping analyzer suggestions)
    items = database.get_items_for_email(email_id, db_path=db_path)
    r_save = client.post(
        f"/email/{email_id}",
        data={
            "action": "save_decisions",
            f"suggested_status_{items[0]['item_id']}": "Approved",
            f"final_status_{items[0]['item_id']}": "Approved",
            f"evidence_{items[0]['item_id']}": "Login page design is approved.",
            f"suggested_status_{items[1]['item_id']}": "Change Requested",
            f"final_status_{items[1]['item_id']}": "Change Requested",
            f"evidence_{items[1]['item_id']}": "Please update the test report.",
            f"suggested_status_{items[2]['item_id']}": "Pending",
            f"final_status_{items[2]['item_id']}": "Pending",
            f"evidence_{items[2]['item_id']}": "The user guide is still under review.",
        },
        follow_redirects=True,
    )
    assert r_save.status_code == 200
    assert len(database.get_decision_history_for_email(email_id, db_path=db_path)) == 3

    # 5. Dashboard KPIs reflect 1/3 Approved
    r_dash = client.get("/")
    assert r_dash.status_code == 200
    assert b"1/3 Approved" in r_dash.data

    # 6. Follow-up draft excludes Approved item
    r_fu = client.post(
        f"/email/{email_id}",
        data={"action": "generate_followup"},
        follow_redirects=True,
    )
    assert r_fu.status_code == 200
    fus = database.get_followups_for_email(email_id, db_path=db_path)
    assert len(fus) == 1
    assert "Login page design" not in fus[0]["draft_message"]
    assert "Test report" in fus[0]["draft_message"]
    assert "User guide" in fus[0]["draft_message"]

    # 7. Approve remaining items -> dashboard displays All Items Approved badge
    client.post(
        f"/email/{email_id}",
        data={
            "action": "save_decisions",
            f"suggested_status_{items[0]['item_id']}": "Approved",
            f"final_status_{items[0]['item_id']}": "Approved",
            f"evidence_{items[0]['item_id']}": "Already approved.",
            f"suggested_status_{items[1]['item_id']}": "Approved",
            f"final_status_{items[1]['item_id']}": "Approved",
            f"evidence_{items[1]['item_id']}": "Updated report approved.",
            f"suggested_status_{items[2]['item_id']}": "Approved",
            f"final_status_{items[2]['item_id']}": "Approved",
            f"evidence_{items[2]['item_id']}": "Guide approved.",
        },
        follow_redirects=True,
    )
    # Audit trail must now hold 6 total rows (never overwritten)
    assert  len(database.get_decision_history_for_email(email_id, db_path=db_path)) == 6

    r_dash_done = client.get("/")
    assert b"All Items Approved" in r_dash_done.data

    # Generating follow-up now must NOT create another draft
    client.post(f"/email/{email_id}", data={"action": "generate_followup"}, follow_redirects=True)
    assert len(database.get_followups_for_email(email_id, db_path=db_path)) == 1
