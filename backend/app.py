"""
app.py - Main Flask application & route controllers.

Implemented routes:
- GET  /                  : Full KPI Dashboard with item progress & "All Items Approved" badges
- GET/POST /compose       : Email composer, CSV validation, ReportLab PDF builder, Demo/SMTP send
- GET/POST /email/<id>    : Reply analyzer, human decision review, audit history, follow-up draft generator
- GET  /pdf/<filename>    : Safe download/preview for generated PDF checklists
"""

import os
import sys
from pathlib import Path

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

TEMPLATE_FOLDER = os.path.normpath(os.path.join(BACKEND_DIR, "..", "frontend", "templates"))
STATIC_FOLDER = os.path.normpath(os.path.join(BACKEND_DIR, "..", "frontend", "static"))

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge

import database
from config import Config, configure_logging
from services.csv_handler import is_valid_email, save_and_validate_csv_upload
from services.email_service import send_email_with_checklist
from services.followup_service import generate_followup_draft
from services.pdf_generator import generate_checklist_pdf
from services.reply_analyzer import analyze_reply

# Initialize directories, logging, and SQLite tables on startup
Config.ensure_directories()
logger = configure_logging()
database.init_db()

app = Flask(
    __name__,
    template_folder=TEMPLATE_FOLDER,
    static_folder=STATIC_FOLDER,
)
app.config["SECRET_KEY"] = Config.SECRET_KEY
app.config["MAX_CONTENT_LENGTH"] = Config.MAX_CONTENT_LENGTH
app.config["UPLOAD_FOLDER"] = str(Config.UPLOAD_FOLDER)
app.config["PDF_FOLDER"] = str(Config.PDF_FOLDER)


def status_badge_class(status: str) -> str:
    """Map a canonical decision status to its CSS badge class."""
    if status == "Approved":
        return "badge-approved"
    if status == "Change Requested":
        return "badge-change-requested"
    return "badge-pending"


@app.context_processor
def inject_global_template_context():
    """Make Demo/Live SMTP mode and badge helpers available across all templates."""
    return {
        "is_demo_mode": Config.is_demo_mode(),
        "sending_mode_label": Config.get_sending_mode_label(),
        "status_badge_class": status_badge_class,
        "allowed_statuses": database.ALLOWED_STATUSES,
    }


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_error):
    """Return a friendly message when an uploaded file exceeds the 2 MB limit."""
    flash("Upload rejected: file exceeds the maximum allowed size of 2 MB.", "error")
    return redirect(url_for("compose"))


@app.route("/")
def dashboard():
    """
    Main Overview Dashboard:
    - Live KPI cards (Total Emails Sent, Approved Items, Pending Items, Changes Requested).
    - Sent email history table with item progress & green 'All Items Approved' badge.
    """
    metrics = database.get_dashboard_metrics()
    emails = database.get_all_emails()
    return render_template("dashboard.html", metrics=metrics, emails=emails)


@app.route("/compose", methods=["GET", "POST"])
def compose():
    """
    Email Composer route:
    - Accepts a single recipient OR a validated `.csv` upload (max 2 MB).
    - Builds a downloadable ReportLab PDF checklist in `generated_pdfs/`.
    - Sends safely via Demo Mode (default) or optional live SMTP.
    - Stores email and project items (all initially 'Pending') in SQLite.
    """
    if request.method == "POST":
        single_recipient = request.form.get("recipient", "").strip()
        subject = request.form.get("subject", "").strip()
        message = request.form.get("message", "").strip()
        raw_items = request.form.getlist("items[]")
        checklist_items = [item.strip() for item in raw_items if item.strip()]
        csv_upload = request.files.get("csv_file")

        # Keep submitted values handy so user doesn't lose typing on validation error
        form_state = {
            "recipient": single_recipient,
            "subject": subject,
            "message": message,
            "checklist_items": checklist_items or [""],
        }

        # Validate core fields
        if not subject:
            flash("Please enter an email subject.", "error")
            return render_template("compose.html", form_state=form_state)

        if not message:
            flash("Please enter a message body.", "error")
            return render_template("compose.html", form_state=form_state)

        if not checklist_items:
            flash("Please add at least one checklist item to track.", "error")
            return render_template("compose.html", form_state=form_state)

        # Resolve recipients from CSV upload OR single recipient input
        recipients: list[str] = []
        temp_csv_path: Path | None = None

        if csv_upload and csv_upload.filename and csv_upload.filename.strip():
            try:
                csv_result = save_and_validate_csv_upload(csv_upload, Config.UPLOAD_FOLDER)
                temp_csv_path = csv_result["saved_path"]
                recipients = csv_result["valid_emails"]

                if csv_result["invalid_entries"]:
                    skipped_preview = ", ".join(csv_result["invalid_entries"][:5])
                    flash(
                        f"Skipped {len(csv_result['invalid_entries'])} invalid CSV entry/entries: {skipped_preview}",
                        "warning",
                    )

                if not recipients:
                    flash("No valid email addresses were found in the uploaded CSV file.", "error")
                    return render_template("compose.html", form_state=form_state)

                logger.info(
                    "CSV validated | filename=%s | valid=%d | invalid=%d",
                    csv_result["saved_filename"],
                    len(recipients),
                    len(csv_result["invalid_entries"]),
                )
            except ValueError as exc:
                flash(f"CSV validation failed: {exc}", "error")
                return render_template("compose.html", form_state=form_state)
            finally:
                # Remove temporary upload after parsing to minimize stored recipient data
                if temp_csv_path and temp_csv_path.exists():
                    temp_csv_path.unlink(missing_ok=True)
        else:
            if not single_recipient:
                flash("Enter a recipient email address or upload a valid .csv file.", "error")
                return render_template("compose.html", form_state=form_state)
            if not is_valid_email(single_recipient):
                flash(f"Invalid email address format: {single_recipient}", "error")
                return render_template("compose.html", form_state=form_state)
            recipients = [single_recipient]

        # Process each recipient: generate checklist PDF, send, and save to SQLite
        created_records = []
        failure_count = 0

        for recipient in recipients:
            try:
                pdf_path = generate_checklist_pdf(
                    recipient=recipient,
                    subject=subject,
                    message=message,
                    items=checklist_items,
                    output_dir=Config.PDF_FOLDER,
                )
                send_result = send_email_with_checklist(
                    recipient=recipient,
                    subject=subject,
                    body=message,
                    pdf_path=pdf_path,
                )
                email_id = database.create_email(
                    recipient=recipient,
                    subject=subject,
                    message=message,
                    pdf_filename=pdf_path.name,
                    sending_status=send_result["sending_status"],
                )
                database.add_project_items(email_id, checklist_items)

                created_records.append({
                    "email_id": email_id,
                    "recipient": recipient,
                    "pdf_filename": pdf_path.name,
                    "sending_status": send_result["sending_status"],
                })
                if not send_result["success"]:
                    failure_count += 1

                logger.info(
                    "Created email record | email_id=%d | items=%d | status=%s",
                    email_id,
                    len(checklist_items),
                    send_result["sending_status"],
                )
            except Exception as exc:
                failure_count += 1
                logger.error(
                    "Failed to compose/record email | error_type=%s",
                    type(exc).__name__,
                )
                flash(f"Could not process recipient {recipient}: {type(exc).__name__}", "error")

        if created_records:
            mode_note = "Demo Mode" if Config.is_demo_mode() else "Live SMTP"
            if failure_count == 0:
                flash(
                    f"Successfully processed {len(created_records)} email(s) with "
                    f"{len(checklist_items)} checklist item(s) ({mode_note}). All items initialized to Pending.",
                    "success",
                )
            else:
                flash(
                    f"Processed {len(created_records)} email(s), with {failure_count} delivery issue(s).",
                    "warning",
                )

        recent_emails = database.get_all_emails()[:5]
        return render_template(
            "compose.html",
            form_state={"recipient": "", "subject": "", "message": "", "checklist_items": [""]},
            created_records=created_records,
            recent_emails=recent_emails,
        )

    recent_emails = database.get_all_emails()[:5]
    return render_template(
        "compose.html",
        form_state={"recipient": "", "subject": "", "message": "", "checklist_items": [""]},
        created_records=[],
        recent_emails=recent_emails,
    )


@app.route("/email/<int:email_id>", methods=["GET", "POST"])
def email_detail(email_id: int):
    """
    Email & Decision Detail route:
    - Displays the original email, generated PDF link, and current status of each item.
    - `action=analyze`: runs rule-based reply analysis and displays *suggestions* only
      (never writes to SQLite until the human clicks Save Decisions).
    - `action=save_decisions`: appends new audit rows to `decisions` and updates
      `project_items.current_status`, then redirects (PRG pattern) to prevent double posts.
    """
    email = database.get_email_by_id(email_id)
    if email is None:
        abort(404)

    items = database.get_items_for_email(email_id)
    reply_text = ""
    analysis_performed = False
    suggestions_by_item: dict[int, dict] = {}

    if request.method == "POST":
        action = request.form.get("action", "").strip()

        if action == "analyze":
            reply_text = request.form.get("reply_text", "").strip()
            if not reply_text:
                flash("Please paste the receiver's reply text before clicking Analyze Reply.", "warning")
            else:
                analysis_results = analyze_reply(reply_text, items)
                suggestions_by_item = {res["item_id"]: res for res in analysis_results}
                analysis_performed = True
                # Privacy rule: log only operational metadata, never the pasted reply text
                logger.info(
                    "Analyzed reply | email_id=%d | items_analyzed=%d",
                    email_id,
                    len(analysis_results),
                )
                flash(
                    "Reply analyzed! Review the suggested statuses below, adjust if needed, "
                    "and click 'Save Decisions' to record them.",
                    "info",
                )

        elif action == "save_decisions":
            saved_count = 0
            override_count = 0

            for item in items:
                item_id = item["item_id"]
                suggested = request.form.get(f"suggested_status_{item_id}", item["current_status"]).strip()
                final = request.form.get(f"final_status_{item_id}", item["current_status"]).strip()
                evidence = request.form.get(f"evidence_{item_id}", "").strip()

                if suggested not in database.ALLOWED_STATUSES:
                    suggested = item["current_status"]
                if final not in database.ALLOWED_STATUSES:
                    flash(f"Invalid status submitted for '{item['item_name']}'.", "error")
                    return redirect(url_for("email_detail", email_id=email_id))

                database.record_decision(
                    item_id=item_id,
                    suggested_status=suggested,
                    final_status=final,
                    evidence_sentence=evidence,
                )
                saved_count += 1
                if suggested != final:
                    override_count += 1

            logger.info(
                "Saved human decisions | email_id=%d | saved=%d | overrides=%d",
                email_id,
                saved_count,
                override_count,
            )
            flash(
                f"Saved {saved_count} decision record(s) to the audit history"
                + (f" ({override_count} human override(s))." if override_count else "."),
                "success",
            )
            return redirect(url_for("email_detail", email_id=email_id))

        elif action == "generate_followup":
            draft = generate_followup_draft(
                recipient=email["recipient"],
                subject=email["subject"],
                items=items,
            )
            if not draft["needs_followup"]:
                flash(draft["message"], "success")
            else:
                database.create_followup(email_id=email_id, draft_message=draft["draft_message"])
                logger.info(
                    "Generated follow-up draft | email_id=%d | unresolved=%d",
                    email_id,
                    len(draft["unresolved_items"]),
                )
                flash(draft["message"], "success")
            return redirect(url_for("email_detail", email_id=email_id))

    # Build table rows combining current DB status + optional analysis suggestion
    review_rows = []
    for item in items:
        item_id = item["item_id"]
        suggestion = suggestions_by_item.get(item_id)
        if suggestion:
            suggested_status = suggestion["suggested_status"]
            evidence_sentence = suggestion["evidence_sentence"]
            matched_cue = suggestion["matched_cue"]
            selected_status = suggested_status
        else:
            suggested_status = item["current_status"]
            evidence_sentence = ""
            matched_cue = ""
            selected_status = item["current_status"]

        review_rows.append({
            "item_id": item_id,
            "item_name": item["item_name"],
            "current_status": item["current_status"],
            "suggested_status": suggested_status,
            "selected_status": selected_status,
            "evidence_sentence": evidence_sentence,
            "matched_cue": matched_cue,
        })

    decision_history = database.get_decision_history_for_email(email_id)
    followups = database.get_followups_for_email(email_id)
    total_items = len(items)
    approved_count = sum(1 for item in items if item["current_status"] == "Approved")
    unresolved_count = total_items - approved_count
    all_approved = total_items > 0 and approved_count == total_items

    return render_template(
        "email_detail.html",
        email=email,
        review_rows=review_rows,
        decision_history=decision_history,
        followups=followups,
        reply_text=reply_text,
        analysis_performed=analysis_performed,
        total_items=total_items,
        approved_count=approved_count,
        unresolved_count=unresolved_count,
        all_approved=all_approved,
    )


@app.route("/pdf/<path:filename>")
def download_pdf(filename: str):
    """Serve a generated PDF checklist safely from `generated_pdfs/`."""
    safe_name = Path(filename).name
    if safe_name != filename or not safe_name.lower().endswith(".pdf"):
        abort(400)

    target_path = Config.PDF_FOLDER / safe_name
    if not target_path.exists():
        abort(404)

    return send_from_directory(
        Config.PDF_FOLDER,
        safe_name,
        mimetype="application/pdf",
        as_attachment=False,
    )


if __name__ == "__main__":
    debug_enabled = os.environ.get("FLASK_DEBUG", "false").strip().lower() in ("true", "1", "yes")
    app.run(debug=debug_enabled)
