"""
services/pdf_generator.py - ReportLab checklist PDF builder.

Why this file exists:
- Converts the list of project items into a clean, printable PDF checklist
  stored in `generated_pdfs/`.
- Gives recipients a structured item-by-item document to review so approvals
  and change requests stay clear and unambiguous.
- Reinforces the domain rule: every item begins as 'Pending' until a human
  explicitly reviews and records a decision.
"""

import re
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from config import Config

# Corporate navy palette matching style.css
NAVY = colors.HexColor("#0f2744")
SLATE_LIGHT = colors.HexColor("#f4f6fa")
BORDER_GRAY = colors.HexColor("#c2cde0")
TEXT_DARK = colors.HexColor("#1a2433")
TEXT_MUTED = colors.HexColor("#526075")
AMBER_BG = colors.HexColor("#fef3c7")
AMBER_TEXT = colors.HexColor("#92400e")


def _slugify(text: str, max_length: int = 32) -> str:
    """Create a filesystem-safe slug from an email subject."""
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", (text or "checklist").strip()).strip("_").lower()
    return (slug[:max_length] or "checklist")


def _escape_xml(text: str) -> str:
    """Escape characters that ReportLab Paragraph treats as XML markup."""
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def generate_checklist_pdf(
    recipient: str,
    subject: str,
    message: str,
    items: Iterable[str],
    output_dir: Optional[Path | str] = None,
    filename: Optional[str] = None,
) -> Path:
    """
    Build a PDF checklist file and return its full Path.

    Parameters:
    - recipient: Recipient email address (or comma-separated/batch label).
    - subject: Email subject line displayed as the document subtitle.
    - message: Email body text included for context.
    - items: Iterable of checklist item names.
    - output_dir: Optional directory override (defaults to `Config.PDF_FOLDER`).
    - filename: Optional explicit `.pdf` filename (auto-generated if omitted).
    """
    cleaned_items = [item.strip() for item in items if item and item.strip()]
    if not cleaned_items:
        raise ValueError("At least one checklist item is required to generate a PDF.")

    target_dir = Path(output_dir) if output_dir is not None else Config.PDF_FOLDER
    target_dir.mkdir(parents=True, exist_ok=True)

    timestamp_slug = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:20]
    pdf_name = filename or f"checklist_{_slugify(subject)}_{timestamp_slug}.pdf"
    if not pdf_name.lower().endswith(".pdf"):
        pdf_name = f"{pdf_name}.pdf"

    pdf_path = target_dir / pdf_name
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=LETTER,
        rightMargin=0.65 * inch,
        leftMargin=0.65 * inch,
        topMargin=0.65 * inch,
        bottomMargin=0.65 * inch,
        title=f"Decision Checklist - {subject}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ChecklistTitle",
        parent=styles["Heading1"],
        fontSize=17,
        leading=21,
        textColor=colors.white,
        spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "ChecklistSubtitle",
        parent=styles["Normal"],
        fontSize=9.5,
        textColor=colors.HexColor("#dbe6f5"),
    )
    section_heading = ParagraphStyle(
        "SectionHeading",
        parent=styles["Heading2"],
        fontSize=11,
        textColor=NAVY,
        spaceBefore=12,
        spaceAfter=6,
    )
    body_style = ParagraphStyle(
        "BodyTextDark",
        parent=styles["Normal"],
        fontSize=9.5,
        leading=14,
        textColor=TEXT_DARK,
    )
    meta_label_style = ParagraphStyle(
        "MetaLabel",
        parent=styles["Normal"],
        fontSize=9,
        textColor=NAVY,
    )
    footer_style = ParagraphStyle(
        "FooterNote",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=12,
        textColor=TEXT_MUTED,
    )

    story = []

    # 1. Corporate Navy Banner Header
    banner_table = Table(
        [[
            Paragraph("Project Deliverable Decision Checklist", title_style),
        ], [
            Paragraph(
                "Secure Email Automation &amp; Item-Level Decision Tracking System",
                subtitle_style,
            ),
        ]],
        colWidths=[7.2 * inch],
    )
    banner_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("LEFTPADDING", (0, 0), (-1, -1), 16),
        ("RIGHTPADDING", (0, 0), (-1, -1), 16),
        ("TOPPADDING", (0, 0), (0, 0), 14),
        ("BOTTOMPADDING", (0, 0), (0, 0), 2),
        ("TOPPADDING", (0, 1), (0, 1), 0),
        ("BOTTOMPADDING", (0, 1), (0, 1), 12),
    ]))
    story.append(banner_table)
    story.append(Spacer(1, 14))

    # 2. Metadata Summary Box
    meta_data = [
        [Paragraph("<b>Recipient:</b>", meta_label_style), Paragraph(_escape_xml(recipient), body_style)],
        [Paragraph("<b>Subject:</b>", meta_label_style), Paragraph(_escape_xml(subject), body_style)],
        [Paragraph("<b>Generated On:</b>", meta_label_style), Paragraph(generated_at, body_style)],
        [Paragraph("<b>Total Items:</b>", meta_label_style), Paragraph(str(len(cleaned_items)), body_style)],
    ]
    meta_table = Table(meta_data, colWidths=[1.4 * inch, 5.8 * inch])
    meta_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), SLATE_LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.75, BORDER_GRAY),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(meta_table)

    # 3. Context Message
    story.append(Paragraph("Message Context", section_heading))
    formatted_msg = _escape_xml(message).replace("\n", "<br/>")
    story.append(Paragraph(formatted_msg or "(No additional message provided.)", body_style))

    # 4. Checklist Items Table
    story.append(Paragraph("Checklist Items for Review", section_heading))
    table_rows = [[
        Paragraph("<b>#</b>", body_style),
        Paragraph("<b>Project Item</b>", body_style),
        Paragraph("<b>Initial Status</b>", body_style),
        Paragraph("<b>Reviewer Decision</b>", body_style),
        Paragraph("<b>Notes / Changes Requested</b>", body_style),
    ]]

    for index, item_name in enumerate(cleaned_items, start=1):
        table_rows.append([
            Paragraph(str(index), body_style),
            Paragraph(_escape_xml(item_name), body_style),
            Paragraph(f"<font color='#92400e'><b>Pending</b></font>", body_style),
            Paragraph("[ ] Approved<br/>[ ] Change Req.<br/>[ ] Pending", footer_style),
            Paragraph("", body_style),
        ])

    checklist_table = Table(
        table_rows,
        colWidths=[0.4 * inch, 2.35 * inch, 1.0 * inch, 1.35 * inch, 2.1 * inch],
        repeatRows=1,
    )
    checklist_table.setStyle(TableStyle([
        # Header row
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
        ("TEXTCOLOR", (0, 0), (-1, 0), NAVY),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        # Grid & borders
        ("GRID", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
        ("BOX", (0, 0), (-1, -1), 0.9, NAVY),
        # Highlight initial status column softly in amber
        ("BACKGROUND", (2, 1), (2, -1), AMBER_BG),
        ("TEXTCOLOR", (2, 1), (2, -1), AMBER_TEXT),
        # Padding & alignment
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (2, 0), (2, -1), "CENTER"),
    ]))
    story.append(checklist_table)
    story.append(Spacer(1, 16))

    # 5. Footer Compliance Note
    note_table = Table(
        [[Paragraph(
            "<b>Important Notice:</b> Receiving or opening this email does <b>not</b> count as task approval. "
            "Please reply explicitly for each item (e.g., <i>Approved</i>, <i>Change Requested</i>, or <i>Still under review</i>). "
            "Final statuses are recorded only after human review in the tracker.",
            footer_style,
        )]],
        colWidths=[7.2 * inch],
    )
    note_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), SLATE_LIGHT),
        ("LINEBEFORE", (0, 0), (0, -1), 3, NAVY),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(note_table)

    doc.build(story)
    return pdf_path
