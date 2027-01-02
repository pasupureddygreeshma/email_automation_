# Secure Email Automation and Management System with Item-Level Decision Tracking

A Python/Flask web application backed by SQLite that helps project managers send checklist-based emails (single recipient or validated CSV batch), generate printable ReportLab PDF checklists, analyze stakeholder replies using deterministic regex rules, confirm item-level decisions with an append-only audit trail, and draft follow-up emails for unresolved items only.

## Project Structure

```text
├── frontend/
│   ├── templates/          # Jinja2 HTML templates
│   └── static/             # CSS stylesheets and vanilla JS
├── backend/
│   ├── app.py              # Flask application & route controllers
│   ├── config.py           # Environment config, paths, and logging
│   ├── database.py         # SQLite schema & parameterized CRUD helpers
│   ├── services/           # CSV, PDF, SMTP/Demo, reply analyzer, follow-ups
│   ├── tests/              # Automated pytest suite (31 tests)
│   └── sample_recipients.csv
├── .gitignore
├── Procfile
├── README.md
├── render.yaml
└── requirements.txt
```

## Features (Steps 1–6)

- **Step 1 — Project Setup, Database Schema & Base UI**
  - Relational SQLite schema (`emails`, `project_items`, `decisions`, `followups`) with `PRAGMA foreign_keys = ON`, parameterized queries, and `CHECK` constraints on statuses (`Approved`, `Pending`, `Change Requested`).
  - Corporate navy/slate responsive dashboard layout with Demo/Live SMTP mode indicator and flash notifications.
- **Step 2 — Compose Email, CSV Validation, PDF Generator & Email Service**
  - Single recipient or batch `.csv` upload (`.csv` only, `secure_filename` sanitization, 2 MB max, regex validation, duplicate filtering, temporary upload cleanup).
  - Automatic downloadable **ReportLab** PDF checklist generation in `backend/generated_pdfs/`.
  - Safe default **Demo / Simulated Send Mode** plus optional **Live SMTP** via `smtplib` and `email.message.EmailMessage`.
- **Step 3 — Rule-Based Reply Analyzer**
  - Local `re`-based sentence splitting and item matching suggesting `Approved`, `Pending`, or `Change Requested` with extracted evidence sentences and matched cues.
  - Handles negated approvals (`not approved`, `cannot approve`), positive no-change phrasing (`no changes needed`), bullet/compound clauses, and change-request priority.
  - Never auto-saves suggestions—human review is always required.
- **Step 4 — Decision Review Page, Manual Overrides & Append-Only Audit History**
  - Editable status dropdowns synced to semantic badge colors.
  - Every save inserts a new row into `decisions` without overwriting history and updates `project_items.current_status` in one transaction.
  - Flags human overrides when the final decision differs from the analyzer suggestion.
- **Step 5 — Follow-up Draft Generator & Full Dashboard KPIs**
  - Generates editable, copyable follow-up drafts containing **only unresolved items** (`Change Requested` and `Pending`), excluding `Approved` items.
  - Live dashboard KPIs (`Total Emails Sent`, `Approved Items`, `Pending Items`, `Changes Requested`), per-email progress ratios, and `All Items Approved` badges.
- **Step 6 — Automated Pytest Suite**
  - 31 unit and end-to-end tests in `backend/tests/` covering CSV/email validation, PDF generation, Demo Mode sending, reply analysis, SQLite constraints, append-only audit history, follow-up filtering, and Flask routes.

## Tech Stack

Python 3, Flask, SQLite (`sqlite3`), `smtplib`, `email.message`, `csv`, `re`, ReportLab, `datetime`, `logging`, `pytest`, HTML5/CSS3, and vanilla JavaScript.

## Quick Start

```bash
pip install -r requirements.txt
python backend/app.py
```

Open `http://127.0.0.1:5000` in your browser.

### Optional: Seed Sample Data

```bash
python backend/database.py --seed
```

### Optional: Live SMTP Mode

By default, the app runs safely in **Demo / Simulated Send Mode**. To send real emails, set environment variables (never hardcode credentials):

```powershell
# PowerShell
$env:DEMO_MODE="false"
$env:SMTP_HOST="smtp.gmail.com"
$env:SMTP_PORT="587"
$env:SMTP_USER="your-email@gmail.com"
$env:SMTP_APP_PASSWORD="your-app-password"
python backend/app.py
```

### Render Deployment

```bash
Build Command: pip install -r requirements.txt
Start Command: gunicorn --chdir backend app:app
```

## Running Tests

```bash
python -m pytest backend/tests -v
```

## Security Notes (Prototype Scope)

- Uses parameterized SQL queries (`?` placeholders) and `PRAGMA foreign_keys = ON`.
- Validates CSV extension, filename (`secure_filename`), size limit (2 MB), and email format; deletes temp uploads after parsing.
- Keeps SMTP credentials strictly in environment variables and excludes email bodies/replies/passwords from `backend/app.log`.
- Prevents path traversal on `/pdf/<filename>`.
- **Before production deployment:** add user authentication, CSRF protection, HTTPS, WSGI server (e.g., Gunicorn/Waitress), and disable Flask debug mode.
