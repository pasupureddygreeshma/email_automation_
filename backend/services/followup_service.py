"""
services/followup_service.py - Generates follow-up email drafts for unresolved items only.

Why this file exists:
- Saves the Project Manager time by automatically drafting a clear reminder email
  listing ONLY items that still need attention (`Change Requested` or `Pending`).
- Explicitly excludes `Approved` items so stakeholders are never asked to re-approve
  completed deliverables.
- Returns `needs_followup=False` when 100% of items are approved.
"""

from typing import Any, Mapping, Sequence

STATUS_APPROVED = "Approved"
STATUS_PENDING = "Pending"
STATUS_CHANGE_REQUESTED = "Change Requested"


def get_unresolved_items(items: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Split project items into two unresolved lists:
    - change_requested: items with current_status == 'Change Requested'
    - pending: items with current_status == 'Pending'

    Items marked 'Approved' are intentionally ignored.
    """
    change_requested: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []

    for item in items:
        status = item["current_status"]
        record = {
            "item_id": item["item_id"] if "item_id" in item.keys() else None,
            "item_name": str(item["item_name"]).strip(),
            "current_status": status,
        }
        if status == STATUS_CHANGE_REQUESTED:
            change_requested.append(record)
        elif status == STATUS_PENDING:
            pending.append(record)

    return change_requested, pending


def generate_followup_draft(
    recipient: str,
    subject: str,
    items: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """
    Build a follow-up email draft strictly for unresolved items.

    Returns a dictionary:
        {
            "needs_followup": bool,
            "draft_subject": str,
            "draft_message": str,
            "change_requested_items": list[dict],
            "pending_items": list[dict],
            "unresolved_items": list[dict],
            "message": str,
        }
    """
    change_requested, pending = get_unresolved_items(items)
    unresolved = change_requested + pending

    if not items:
        return {
            "needs_followup": False,
            "draft_subject": "",
            "draft_message": "",
            "change_requested_items": [],
            "pending_items": [],
            "unresolved_items": [],
            "message": "No checklist items exist for this email.",
        }

    if not unresolved:
        return {
            "needs_followup": False,
            "draft_subject": "",
            "draft_message": "",
            "change_requested_items": [],
            "pending_items": [],
            "unresolved_items": [],
            "message": "All items are approved! No follow-up draft is needed.",
        }

    draft_subject = f"Follow-up: {subject} — Pending Item Decisions"

    lines = [
        f"Subject: {draft_subject}",
        f"To: {recipient}",
        "",
        "Hello,",
        "",
        f"Thank you for reviewing the items for \"{subject}\". "
        "Below is a quick summary of the remaining items that still need your update or confirmation:",
        "",
    ]

    if change_requested:
        lines.append("Items with Changes Requested:")
        for item in change_requested:
            lines.append(f"  - {item['item_name']} (Status: Change Requested)")
        lines.append("")

    if pending:
        lines.append("Items Still Pending Review:")
        for item in pending:
            lines.append(f"  - {item['item_name']} (Status: Pending)")
        lines.append("")

    lines.extend([
        "Please reply with your approval or any additional feedback on the items listed above "
        "so we can complete our review record.",
        "",
        "Best regards,",
        "Project Management Team",
    ])

    return {
        "needs_followup": True,
        "draft_subject": draft_subject,
        "draft_message": "\n".join(lines),
        "change_requested_items": change_requested,
        "pending_items": pending,
        "unresolved_items": unresolved,
        "message": f"Follow-up draft generated for {len(unresolved)} unresolved item(s).",
    }
