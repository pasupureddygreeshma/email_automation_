"""
services/reply_analyzer.py - Rule-based NLP/regex item & decision extractor.

Why this file exists:
- Reads a pasted stakeholder email reply, splits it into sentences, matches sentences
  to each tracked project item, and extracts an evidence sentence plus a suggested status.
- Runs 100% locally with Python's built-in `re` module (no paid AI APIs or heavy libraries).
- Enforces the core domain rule: suggestions are NEVER automatically saved as final
  decisions. A human reviewer must always inspect and click "Save Decisions".
"""

import re
from typing import Any, Mapping, Sequence, Union

# Canonical statuses matching database.ALLOWED_STATUSES
STATUS_APPROVED = "Approved"
STATUS_PENDING = "Pending"
STATUS_CHANGE_REQUESTED = "Change Requested"

# Common English words ignored during fallback token-overlap matching
STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has",
    "in", "is", "it", "of", "on", "or", "still", "that", "the", "this", "to",
    "was", "were", "will", "with",
}

# Phrases like "no changes needed" express APPROVAL, not a change request.
# We detect & strip them before testing change-request keywords.
POSITIVE_NO_CHANGE_PATTERNS = [
    r"\bno\s+(?:changes?|updates?|fixes?|revisions?|issues?)\s+(?:are\s+)?(?:needed|required|necessary)\b",
    r"\bno\s+(?:changes?|issues?|concerns?)\b",
]

# Ordered keyword/regex rules.
# Note: Change Requested / negated approval patterns are checked BEFORE positive
# approval patterns so "not approved" or "approved, please fix" never misclassify.
CHANGE_REQUEST_PATTERNS = [
    (r"\bnot\s+approved\b", "not approved"),
    (r"\bcannot\s+approve\b", "cannot approve"),
    (r"\bcan'?t\s+approve\b", "can't approve"),
    (r"\bdon'?t\s+approve\b", "don't approve"),
    (r"\bunapproved\b", "unapproved"),
    (r"\brejected\b", "rejected"),
    (r"\bchange\s+requested\b", "change requested"),
    (r"\bneeds?\s+(?:a\s+)?(?:change|changes|update|updates|revision|revisions|work|fix|fixing|correction)\b", "needs update/change"),
    (r"\bplease\s+(?:update|change|fix|revise|modify|correct|rework|adjust|redo)\b", "please update/change"),
    (r"\b(?:update|updates|updated|change|changes|fix|fixed|fixing|revise|revision|modify|correct|rework|adjust|redo)\b", "change/update keyword"),
    (r"\b(?:issue|issues|problem|problems|error|errors|bug|bugs|missing|incorrect|wrong)\b", "issue/missing keyword"),
]

PENDING_PATTERNS = [
    (r"\bstill\s+under\s+review\b", "still under review"),
    (r"\bunder\s+review\b", "under review"),
    (r"\bin\s+review\b", "in review"),
    (r"\bin\s+progress\b", "in progress"),
    (r"\bneed\s+more\s+time\b", "need more time"),
    (r"\bwill\s+(?:review|check|confirm|get\s+back)\b", "will review"),
    (r"\blooking\s+into\b", "looking into"),
    (r"\bnot\s+(?:yet|reviewed|ready|done|finalized)\b", "not yet"),
    (r"\b(?:waiting|awaiting|pending|reviewing|hold|tbd)\b", "pending/waiting keyword"),
]

APPROVED_PATTERNS = [
    (r"\bapproved\b", "approved"),
    (r"\bapprove\b", "approve"),
    (r"\blooks?\s+good\b", "looks good"),
    (r"\ball\s+good\b", "all good"),
    (r"\bgood\s+to\s+go\b", "good to go"),
    (r"\bready\s+to\s+go\b", "ready to go"),
    (r"\bsigned\s+off\b", "signed off"),
    (r"\bsign-off\b", "sign-off"),
    (r"\bfine\s+by\s+me\b", "fine by me"),
    (r"\bno\s+(?:changes?|issues?|concerns?)\b", "no changes/issues"),
    (r"\b(?:lgtm|accepted|confirmed|finalized)\b", "approval keyword"),
]


def split_sentences(reply_text: str) -> list[str]:
    """
    Split an email reply into clean, individual sentences or clauses.

    Handles:
    - Standard sentence endings (`.`, `!`, `?`)
    - Line breaks and bullet points (`- `, `* `, `• `, `1. `)
    - Contrast clauses separated by `;`, `, but `, or `, however `
    """
    if not reply_text or not reply_text.strip():
        return []

    sentences: list[str] = []
    # First split on line breaks
    for raw_line in reply_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        # Remove leading list bullets or numbering like "- ", "* ", "1. "
        line = re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", line).strip()
        if not line:
            continue

        # Split on sentence-ending punctuation followed by whitespace
        parts = re.split(r"(?<=[.!?])\s+", line)
        for part in parts:
            part = part.strip()
            if not part:
                continue

            # Split compound clauses like "X is approved, but please update Y"
            sub_parts = re.split(r"\s*;\s*|,\s+(?=(?:but|however)\b)", part, flags=re.IGNORECASE)
            for sub in sub_parts:
                cleaned = re.sub(r"^(?:but|however)\s+", "", sub.strip(), flags=re.IGNORECASE).strip()
                if cleaned:
                    sentences.append(cleaned)

    return sentences


def _meaningful_tokens(text: str) -> set[str]:
    """Extract lowercase alphanumeric words excluding common stop words."""
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {tok for tok in tokens if tok not in STOP_WORDS and len(tok) > 1}


def _match_sentence_score(sentence: str, item_name: str) -> float:
    """
    Score how strongly a sentence refers to `item_name`.
    - Returns 1.0 for an exact phrase/word-boundary match.
    - Returns token overlap ratio (0.65 - 0.95) for strong partial matches.
    - Returns 0.0 when unrelated.
    """
    sent_lower = sentence.lower()
    item_lower = item_name.strip().lower()
    if not item_lower:
        return 0.0

    # Exact phrase match (highest confidence)
    phrase_pattern = r"\b" + re.escape(item_lower) + r"\b"
    if re.search(phrase_pattern, sent_lower):
        return 1.0

    # Fallback: meaningful word overlap (helps with slight wording variations)
    item_tokens = _meaningful_tokens(item_lower)
    sent_tokens = _meaningful_tokens(sent_lower)
    if not item_tokens or not sent_tokens:
        return 0.0

    overlap = item_tokens.intersection(sent_tokens)
    ratio = len(overlap) / len(item_tokens)

    # Require strong overlap so unrelated items don't accidentally match
    if ratio >= 0.75 or (len(item_tokens) >= 2 and len(overlap) >= 2 and ratio >= 0.6):
        return round(ratio * 0.9, 2)

    return 0.0


def classify_sentence_status(sentence: str) -> tuple[str, str]:
    """
    Classify a single sentence into a suggested status using ordered regex rules.

    Returns:
        (suggested_status, matched_cue_description)
    """
    text = (sentence or "").strip().lower()
    if not text:
        return STATUS_PENDING, "Empty sentence"

    # 1. Check explicit "no changes needed" style approvals first and neutralize
    #    the word "changes" so it won't falsely trigger Change Requested.
    sanitized_text = text
    explicit_no_change = False
    for pattern in POSITIVE_NO_CHANGE_PATTERNS:
        if re.search(pattern, sanitized_text):
            explicit_no_change = True
            sanitized_text = re.sub(pattern, " ", sanitized_text)

    # 2. Change Requested & negated approvals take highest safety priority
    for pattern, cue in CHANGE_REQUEST_PATTERNS:
        if re.search(pattern, sanitized_text):
            return STATUS_CHANGE_REQUESTED, cue

    # 3. Pending / under-review cues
    for pattern, cue in PENDING_PATTERNS:
        if re.search(pattern, sanitized_text):
            return STATUS_PENDING, cue

    # 4. Positive approval cues
    if explicit_no_change:
        return STATUS_APPROVED, "no changes/issues"

    for pattern, cue in APPROVED_PATTERNS:
        if re.search(pattern, sanitized_text):
            return STATUS_APPROVED, cue

    return STATUS_PENDING, "No clear decision keyword found"


def _status_priority(status: str) -> int:
    """
    When multiple sentences mention the same item, prefer surfacing potential
    change requests over approvals so blockers are never silently missed.
    """
    order = {
        STATUS_CHANGE_REQUESTED: 3,
        STATUS_APPROVED: 2,
        STATUS_PENDING: 1,
    }
    return order.get(status, 0)


ItemInput = Union[str, Mapping[str, Any]]


def analyze_reply(reply_text: str, items: Sequence[ItemInput]) -> list[dict[str, Any]]:
    """
    Analyze a pasted reply against a list of tracked project items.

    Parameters:
    - reply_text: Raw reply text pasted by the Project Manager.
    - items: Sequence of either plain item name strings OR mapping/sqlite3.Row
             objects containing `item_name` (and optionally `item_id`).

    Returns a list of suggestion dicts (one per item, preserving item order):
        {
            "item_id": int | None,
            "item_name": str,
            "suggested_status": "Approved" | "Pending" | "Change Requested",
            "evidence_sentence": str,
            "matched_cue": str,
            "needs_human_review": True,
        }
    """
    sentences = split_sentences(reply_text)
    results: list[dict[str, Any]] = []

    for entry in items:
        if isinstance(entry, str):
            item_id = None
            item_name = entry.strip()
        else:
            # Supports both dict and sqlite3.Row
            item_id = entry["item_id"] if "item_id" in entry.keys() else None
            item_name = str(entry["item_name"]).strip()

        matching_candidates: list[tuple[float, str, str, str]] = []
        for sentence in sentences:
            score = _match_sentence_score(sentence, item_name)
            if score > 0:
                status, cue = classify_sentence_status(sentence)
                matching_candidates.append((score, status, cue, sentence))

        if not matching_candidates:
            results.append({
                "item_id": item_id,
                "item_name": item_name,
                "suggested_status": STATUS_PENDING,
                "evidence_sentence": "",
                "matched_cue": "No matching sentence found",
                "needs_human_review": True,
            })
            continue

        # Sort by match confidence first, then safety priority
        # (Change Requested > Approved > Pending)
        matching_candidates.sort(
            key=lambda cand: (cand[0], _status_priority(cand[1])),
            reverse=True,
        )
        _best_score, best_status, best_cue, best_sentence = matching_candidates[0]

        results.append({
            "item_id": item_id,
            "item_name": item_name,
            "suggested_status": best_status,
            "evidence_sentence": best_sentence,
            "matched_cue": best_cue,
            "needs_human_review": True,
        })

    return results
