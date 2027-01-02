"""
tests/test_reply_analyzer.py - Unit tests for rule-based NLP/regex reply analysis.
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.reply_analyzer import (
    STATUS_APPROVED,
    STATUS_CHANGE_REQUESTED,
    STATUS_PENDING,
    analyze_reply,
    split_sentences,
)


def test_exact_capstone_scenario():
    items = ["Login page design", "Test report", "User guide"]
    reply = (
        "Login page design is approved. "
        "Please update the test report. "
        "The user guide is still under review."
    )

    results = analyze_reply(reply, items)

    assert len(results) == 3
    assert results[0]["item_name"] == "Login page design"
    assert results[0]["suggested_status"] == STATUS_APPROVED
    assert "approved" in results[0]["evidence_sentence"].lower()
    assert results[0]["needs_human_review"] is True

    assert results[1]["item_name"] == "Test report"
    assert results[1]["suggested_status"] == STATUS_CHANGE_REQUESTED
    assert "update" in results[1]["evidence_sentence"].lower()
    assert results[1]["needs_human_review"] is True

    assert results[2]["item_name"] == "User guide"
    assert results[2]["suggested_status"] == STATUS_PENDING
    assert "still under review" in results[2]["evidence_sentence"].lower()
    assert results[2]["needs_human_review"] is True


def test_negated_approval_maps_to_change_requested():
    results = analyze_reply(
        "Login page design is not approved yet. Test report cannot approve due to errors.",
        ["Login page design", "Test report"],
    )

    assert results[0]["suggested_status"] == STATUS_CHANGE_REQUESTED
    assert results[1]["suggested_status"] == STATUS_CHANGE_REQUESTED


def test_no_changes_needed_maps_to_approved():
    results = analyze_reply(
        "Test report looks good, no changes needed. User guide has no issues.",
        ["Test report", "User guide"],
    )

    assert results[0]["suggested_status"] == STATUS_APPROVED
    assert results[1]["suggested_status"] == STATUS_APPROVED


def test_compound_clause_and_bullet_replies():
    reply = (
        "- Login page design looks good, but please fix the user guide.\n"
        "- Test report is waiting for final QA numbers."
    )
    items = [
        {"item_id": 1, "item_name": "Login page design"},
        {"item_id": 2, "item_name": "Test report"},
        {"item_id": 3, "item_name": "User guide"},
    ]

    results = analyze_reply(reply, items)
    by_id = {r["item_id"]: r for r in results}

    assert by_id[1]["suggested_status"] == STATUS_APPROVED
    assert by_id[2]["suggested_status"] == STATUS_PENDING
    assert by_id[3]["suggested_status"] == STATUS_CHANGE_REQUESTED


def test_unmentioned_item_defaults_to_pending_with_empty_evidence():
    results = analyze_reply("Login page design is approved.", ["Login page design", "User guide"])

    assert results[0]["suggested_status"] == STATUS_APPROVED
    assert results[1]["suggested_status"] == STATUS_PENDING
    assert results[1]["evidence_sentence"] == ""
    assert results[1]["matched_cue"] == "No matching sentence found"


def test_multiple_sentences_for_same_item_prioritizes_change_request():
    reply = (
        "The test report looks good overall. "
        "However, please revise the test report chart labels."
    )
    results = analyze_reply(reply, ["Test report"])

    # Change Requested must win over Approved so requested work is never hidden
    assert results[0]["suggested_status"] == STATUS_CHANGE_REQUESTED


def test_split_sentences_handles_newlines_and_punctuation():
    sentences = split_sentences("First item approved!\n2. Second item pending? Third item needs fix.")
    assert len(sentences) == 3
    assert sentences[1].startswith("Second item")
