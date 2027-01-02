"""
database.py - SQLite database connection, schema setup, and CRUD helpers.

Why this file exists:
- Separates all SQL queries from Flask routes so the code is easy to read and test.
- Enforces relational integrity with PRAGMA foreign_keys = ON.
- Uses parameterized queries (? placeholders) everywhere to prevent SQL injection.
- Preserves an append-only audit trail in the `decisions` table so updating an
  item's status adds a new historical row instead of overwriting previous decisions.
"""

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator, Optional

from config import Config

# Allowed item-level decision statuses across the entire application
ALLOWED_STATUSES = ("Approved", "Pending", "Change Requested")


def _current_timestamp() -> str:
    """Return a clean ISO-like local timestamp string for database records."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_connection(db_path: Optional[Path | str] = None) -> sqlite3.Connection:
    """
    Open a SQLite connection with dictionary-like row access and foreign keys enabled.

    Note: SQLite disables foreign key enforcement by default on each new connection,
    so executing `PRAGMA foreign_keys = ON` here is essential.
    """
    target_path = Path(db_path) if db_path is not None else Config.DATABASE_PATH
    conn = sqlite3.connect(str(target_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def _db_session(db_path: Optional[Path | str] = None) -> Iterator[sqlite3.Connection]:
    """
    Context manager that commits on success, rolls back on error, and ALWAYS closes
    the SQLite connection (important on Windows so temp test DB files are unlocked).
    """
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Optional[Path | str] = None) -> None:
    """Create the 4 relational tables if they do not already exist."""
    schema_sql = """
    CREATE TABLE IF NOT EXISTS emails (
        email_id INTEGER PRIMARY KEY AUTOINCREMENT,
        recipient TEXT NOT NULL,
        subject TEXT NOT NULL,
        message TEXT NOT NULL,
        pdf_filename TEXT,
        sent_date TEXT NOT NULL,
        sending_status TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS project_items (
        item_id INTEGER PRIMARY KEY AUTOINCREMENT,
        email_id INTEGER NOT NULL,
        item_name TEXT NOT NULL,
        current_status TEXT NOT NULL DEFAULT 'Pending'
            CHECK (current_status IN ('Approved', 'Pending', 'Change Requested')),
        FOREIGN KEY (email_id) REFERENCES emails(email_id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS decisions (
        decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id INTEGER NOT NULL,
        suggested_status TEXT NOT NULL
            CHECK (suggested_status IN ('Approved', 'Pending', 'Change Requested')),
        final_status TEXT NOT NULL
            CHECK (final_status IN ('Approved', 'Pending', 'Change Requested')),
        evidence_sentence TEXT,
        decision_date TEXT NOT NULL,
        FOREIGN KEY (item_id) REFERENCES project_items(item_id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS followups (
        followup_id INTEGER PRIMARY KEY AUTOINCREMENT,
        email_id INTEGER NOT NULL,
        draft_message TEXT NOT NULL,
        created_date TEXT NOT NULL,
        FOREIGN KEY (email_id) REFERENCES emails(email_id) ON DELETE CASCADE
    );
    """

    with _db_session(db_path) as conn:
        conn.executescript(schema_sql)


# ---------------------------------------------------------------------------
# Email & Project Item helpers
# ---------------------------------------------------------------------------

def create_email(
    recipient: str,
    subject: str,
    message: str,
    pdf_filename: Optional[str],
    sending_status: str,
    sent_date: Optional[str] = None,
    db_path: Optional[Path | str] = None,
) -> int:
    """Insert a new sent email record and return its generated email_id."""
    timestamp = sent_date or _current_timestamp()
    with _db_session(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO emails (recipient, subject, message, pdf_filename, sent_date, sending_status)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (recipient, subject, message, pdf_filename, timestamp, sending_status),
        )
        return int(cursor.lastrowid)


def add_project_items(
    email_id: int,
    item_names: Iterable[str],
    db_path: Optional[Path | str] = None,
) -> list[int]:
    """
    Attach one or more checklist items to an email.
    Every new item starts strictly as 'Pending' (sending an email never means approval).
    """
    cleaned_items = [name.strip() for name in item_names if name and name.strip()]
    inserted_ids: list[int] = []

    with _db_session(db_path) as conn:
        for name in cleaned_items:
            cursor = conn.execute(
                """
                INSERT INTO project_items (email_id, item_name, current_status)
                VALUES (?, ?, 'Pending')
                """,
                (email_id, name),
            )
            inserted_ids.append(int(cursor.lastrowid))

    return inserted_ids


def get_all_emails(db_path: Optional[Path | str] = None) -> list[sqlite3.Row]:
    """
    Fetch all emails ordered newest-first along with item status counts
    so the dashboard can display progress like '1/3 Approved' or 'All Items Approved'.
    """
    query = """
    SELECT
        e.email_id,
        e.recipient,
        e.subject,
        e.message,
        e.pdf_filename,
        e.sent_date,
        e.sending_status,
        COUNT(p.item_id) AS total_items,
        SUM(CASE WHEN p.current_status = 'Approved' THEN 1 ELSE 0 END) AS approved_count,
        SUM(CASE WHEN p.current_status = 'Pending' THEN 1 ELSE 0 END) AS pending_count,
        SUM(CASE WHEN p.current_status = 'Change Requested' THEN 1 ELSE 0 END) AS change_requested_count
    FROM emails e
    LEFT JOIN project_items p ON e.email_id = p.email_id
    GROUP BY e.email_id
    ORDER BY e.email_id DESC
    """
    with _db_session(db_path) as conn:
        return conn.execute(query).fetchall()


def get_email_by_id(email_id: int, db_path: Optional[Path | str] = None) -> Optional[sqlite3.Row]:
    """Return a single email row by primary key, or None if not found."""
    with _db_session(db_path) as conn:
        return conn.execute(
            "SELECT * FROM emails WHERE email_id = ?",
            (email_id,),
        ).fetchone()


def get_items_for_email(email_id: int, db_path: Optional[Path | str] = None) -> list[sqlite3.Row]:
    """Return all checklist items belonging to a specific email in creation order."""
    with _db_session(db_path) as conn:
        return conn.execute(
            """
            SELECT item_id, email_id, item_name, current_status
            FROM project_items
            WHERE email_id = ?
            ORDER BY item_id ASC
            """,
            (email_id,),
        ).fetchall()


# ---------------------------------------------------------------------------
# Append-Only Decision Audit Trail helpers
# ---------------------------------------------------------------------------

def record_decision(
    item_id: int,
    suggested_status: str,
    final_status: str,
    evidence_sentence: str = "",
    decision_date: Optional[str] = None,
    db_path: Optional[Path | str] = None,
) -> int:
    """
    Record a human-reviewed decision in two safe steps inside one transaction:
    1. INSERT a new row into `decisions` (preserving all past history).
    2. UPDATE `project_items.current_status` to reflect the latest approved/pending/change status.
    """
    if suggested_status not in ALLOWED_STATUSES:
        raise ValueError(f"Invalid suggested_status: {suggested_status!r}")
    if final_status not in ALLOWED_STATUSES:
        raise ValueError(f"Invalid final_status: {final_status!r}")

    timestamp = decision_date or _current_timestamp()

    with _db_session(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO decisions (item_id, suggested_status, final_status, evidence_sentence, decision_date)
            VALUES (?, ?, ?, ?, ?)
            """,
            (item_id, suggested_status, final_status, evidence_sentence.strip(), timestamp),
        )
        conn.execute(
            """
            UPDATE project_items
            SET current_status = ?
            WHERE item_id = ?
            """,
            (final_status, item_id),
        )
        return int(cursor.lastrowid)


def get_decision_history_for_email(
    email_id: int,
    db_path: Optional[Path | str] = None,
) -> list[sqlite3.Row]:
    """
    Return the full chronological decision audit log for all items in an email.
    Newest entries appear first so reviewers immediately see the latest decision.
    """
    query = """
    SELECT
        d.decision_id,
        d.item_id,
        p.item_name,
        d.suggested_status,
        d.final_status,
        d.evidence_sentence,
        d.decision_date
    FROM decisions d
    INNER JOIN project_items p ON d.item_id = p.item_id
    WHERE p.email_id = ?
    ORDER BY d.decision_id DESC
    """
    with _db_session(db_path) as conn:
        return conn.execute(query, (email_id,)).fetchall()


# ---------------------------------------------------------------------------
# Follow-up Draft helpers
# ---------------------------------------------------------------------------

def create_followup(
    email_id: int,
    draft_message: str,
    created_date: Optional[str] = None,
    db_path: Optional[Path | str] = None,
) -> int:
    """Save a generated follow-up draft linked to an email."""
    timestamp = created_date or _current_timestamp()
    with _db_session(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO followups (email_id, draft_message, created_date)
            VALUES (?, ?, ?)
            """,
            (email_id, draft_message, timestamp),
        )
        return int(cursor.lastrowid)


def get_followups_for_email(
    email_id: int,
    db_path: Optional[Path | str] = None,
) -> list[sqlite3.Row]:
    """Return saved follow-up drafts for an email, newest first."""
    with _db_session(db_path) as conn:
        return conn.execute(
            """
            SELECT followup_id, email_id, draft_message, created_date
            FROM followups
            WHERE email_id = ?
            ORDER BY followup_id DESC
            """,
            (email_id,),
        ).fetchall()


# ---------------------------------------------------------------------------
# Dashboard KPI Summary helper
# ---------------------------------------------------------------------------

def get_dashboard_metrics(db_path: Optional[Path | str] = None) -> dict[str, int]:
    """Compute top-level KPI counts directly from SQLite."""
    with _db_session(db_path) as conn:
        total_emails = conn.execute("SELECT COUNT(*) FROM emails").fetchone()[0]
        status_rows = conn.execute(
            """
            SELECT current_status, COUNT(*) AS cnt
            FROM project_items
            GROUP BY current_status
            """
        ).fetchall()

    counts = {
        "total_emails": int(total_emails),
        "approved_items": 0,
        "pending_items": 0,
        "change_requested_items": 0,
    }
    for row in status_rows:
        status = row["current_status"]
        if status == "Approved":
            counts["approved_items"] = int(row["cnt"])
        elif status == "Pending":
            counts["pending_items"] = int(row["cnt"])
        elif status == "Change Requested":
            counts["change_requested_items"] = int(row["cnt"])

    return counts


# ---------------------------------------------------------------------------
# Optional sample data seeder (safe for demos / verification)
# ---------------------------------------------------------------------------

def seed_sample_data(db_path: Optional[Path | str] = None) -> bool:
    """
    Insert one sample email with 3 pending checklist items ONLY if the database is empty.
    Returns True if sample data was inserted, False if records already existed.
    """
    with _db_session(db_path) as conn:
        existing_count = conn.execute("SELECT COUNT(*) FROM emails").fetchone()[0]
        if existing_count > 0:
            return False

    email_id = create_email(
        recipient="stakeholder@example.com",
        subject="Milestone 1 Deliverables Review",
        message=(
            "Hello Team,\n\n"
            "Please review the attached checklist covering our three Milestone 1 "
            "deliverables and reply with your approval or change requests for each item.\n\n"
            "Best regards,\nProject Management Team"
        ),
        pdf_filename=None,
        sending_status="Sent (Demo Mode)",
        db_path=db_path,
    )
    add_project_items(
        email_id,
        ["Login page design", "Test report", "User guide"],
        db_path=db_path,
    )
    return True


if __name__ == "__main__":
    import sys

    Config.ensure_directories()
    init_db()
    seeded = False
    if "--seed" in sys.argv:
        seeded = seed_sample_data()

    with _db_session() as conn:
        tables = [
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        fk_status = conn.execute("PRAGMA foreign_keys").fetchone()[0]
        print(f"Database initialized at: {Config.DATABASE_PATH}")
        print(f"Foreign keys enabled: {bool(fk_status)}")
        print(f"Tables created: {', '.join(tables)}")
        if "--seed" in sys.argv:
            print(f"Sample data inserted: {seeded}")
        for tbl in tables:
            count = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            print(f"  - {tbl}: {count} row(s)")
