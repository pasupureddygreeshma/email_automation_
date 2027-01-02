"""
services/email_service.py - Demo Mode & optional live SMTP email sender with PDF attachments.

Why this file exists:
- Lets the system send real emails via SMTP (using Python's built-in `smtplib` and
  `email.message.EmailMessage`) when environment variables are configured.
- Defaults safely to "Demo / Simulated Send Mode" so college demos and offline testing
  always succeed without exposing credentials.
- Strictly excludes email body contents and SMTP passwords from logs.
"""

import logging
import smtplib
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Optional

from config import Config

logger = logging.getLogger("secure_email_tracker")


def build_email_message(
    sender: str,
    recipient: str,
    subject: str,
    body: str,
    pdf_path: Optional[Path | str] = None,
) -> EmailMessage:
    """Construct a standards-compliant EmailMessage with an optional PDF attachment."""
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)

    if pdf_path is not None:
        attachment_path = Path(pdf_path)
        if attachment_path.exists():
            pdf_bytes = attachment_path.read_bytes()
            msg.add_attachment(
                pdf_bytes,
                maintype="application",
                subtype="pdf",
                filename=attachment_path.name,
            )

    return msg


def send_email_with_checklist(
    recipient: str,
    subject: str,
    body: str,
    pdf_path: Optional[Path | str] = None,
    force_demo: Optional[bool] = None,
) -> dict[str, Any]:
    """
    Send an email with optional PDF attachment.

    Mode selection:
    - Uses Demo / Simulated Send Mode when `force_demo=True` OR when
      `Config.is_demo_mode()` is True (default unless DEMO_MODE=false and
      both SMTP_USER and SMTP_APP_PASSWORD environment variables are set).

    Returns a dictionary:
        {
            "success": bool,
            "sending_status": "Sent (Demo Mode)" | "Sent (SMTP)" | "Failed",
            "mode": "demo" | "smtp",
            "detail": str,
        }
    """
    use_demo = Config.is_demo_mode() if force_demo is None else force_demo
    attachment_name = Path(pdf_path).name if pdf_path else "none"

    if use_demo:
        logger.info(
            "Simulated email send (Demo Mode) | recipient=%s | attachment=%s",
            recipient,
            attachment_name,
        )
        return {
            "success": True,
            "sending_status": "Sent (Demo Mode)",
            "mode": "demo",
            "detail": "Email simulated safely in Demo Mode (no external SMTP connection made).",
        }

    # Live SMTP path (credentials read strictly from Config / os.environ)
    if not Config.is_smtp_configured():
        logger.warning("SMTP send requested without credentials configured | recipient=%s", recipient)
        return {
            "success": False,
            "sending_status": "Failed",
            "mode": "smtp",
            "detail": "SMTP_USER or SMTP_APP_PASSWORD environment variables are missing.",
        }

    try:
        email_msg = build_email_message(
            sender=Config.SMTP_USER,
            recipient=recipient,
            subject=subject,
            body=body,
            pdf_path=pdf_path,
        )

        with smtplib.SMTP(Config.SMTP_HOST, Config.SMTP_PORT, timeout=20) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(Config.SMTP_USER, Config.SMTP_APP_PASSWORD)
            server.send_message(email_msg)

        logger.info(
            "Sent email via SMTP | recipient=%s | attachment=%s",
            recipient,
            attachment_name,
        )
        return {
            "success": True,
            "sending_status": "Sent (SMTP)",
            "mode": "smtp",
            "detail": "Email delivered successfully via configured SMTP server.",
        }

    except Exception as exc:
        # Log only the exception class name (never credentials or message contents)
        logger.error(
            "SMTP delivery failed | recipient=%s | error_type=%s",
            recipient,
            type(exc).__name__,
        )
        return {
            "success": False,
            "sending_status": "Failed",
            "mode": "smtp",
            "detail": f"SMTP send failed ({type(exc).__name__}). Verify SMTP settings or switch to Demo Mode.",
        }
