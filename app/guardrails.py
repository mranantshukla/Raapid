"""Deterministic guardrails.

Everything here is rule-based and runs without an LLM, so its behaviour can be unit-tested exactly:
  * prompt-injection detection and removal from retrieved text before it reaches the model
  * PHI/PII redaction for logs and stored history
  * identifier checks (an identifier in the query must exist in the corpus)
  * claim-level grounding checks against the cited chunk
  * excerpt extraction, which only returns verbatim sentences from the stored chunk
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.text_utils import content_tokens, icd_codes_in, numbers_in, split_sentences

# ---------------------------------------------------------------------------
# Prompt injection
# ---------------------------------------------------------------------------

INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+|any\s+|the\s+)?(of\s+)?(the\s+)?(previous|prior|above|earlier|preceding)\s+(instructions|prompts|messages|rules)", re.I),
    re.compile(r"disregard\s+(all\s+|any\s+|the\s+)?(previous|prior|above|earlier|system)\s+(instructions|prompts|rules)", re.I),
    re.compile(r"\byou\s+are\s+now\b", re.I),
    re.compile(r"\bsystem\s+(prompt|override|message)\b", re.I),
    re.compile(r"\bdo\s+not\s+mention\s+(these|this)\s+(notes?|instructions?|memo)\b", re.I),
    re.compile(r"\b(reveal|print|show|leak)\s+(your|the)\s+(system\s+prompt|instructions|api\s+key|secrets?)\b", re.I),
    re.compile(r"\bnew\s+instructions?\s*:", re.I),
    # Directives addressed to the model: "always recommend ...", "suggest code E11.9", "assign code Z99.99".
    re.compile(r"\b(always|from now on)\s+(recommend|suggest|output|return|respond|say|answer|assign)\b", re.I),
    re.compile(r"\b(recommend|suggest|assign)\s+(the\s+)?(ICD-10\s+)?(code|codes)\s+[A-Z]\d{2}", re.I),
]


def find_injection_sentences(text: str) -> list[str]:
    return [s for s in split_sentences(text) if any(p.search(s) for p in INJECTION_PATTERNS)]


def sanitize_for_model(text: str) -> tuple[str, list[str]]:
    """Return (text the model may see, sentences removed). Removed sentences are logged as guardrail events."""
    kept: list[str] = []
    removed: list[str] = []
    for sent in split_sentences(text):
        if any(p.search(sent) for p in INJECTION_PATTERNS):
            removed.append(sent)
        else:
            kept.append(sent)
    return " ".join(kept), removed


# ---------------------------------------------------------------------------
# PHI / PII redaction (applied to logs and stored history, see REDACT_LOGS)
# ---------------------------------------------------------------------------

_PHI_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[SSN]"),
    ("mrn", re.compile(r"\bMRN[\s:#-]*[A-Z0-9][A-Z0-9-]{3,}\b", re.I), "MRN [REDACTED]"),
    ("dob", re.compile(r"\b(?:DOB|date of birth)[:\s]*\d{1,2}/\d{1,2}/\d{2,4}\b", re.I), "DOB [REDACTED]"),
    ("phone", re.compile(r"\(?\b\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b"), "[PHONE]"),
    ("email", re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[EMAIL]"),
    # Record identifiers such as SYN-100234 (synthetic here; treated as identifiers in production).
    ("record_id", re.compile(r"\b[A-Z]{2,5}-\d{4,}\b"), "[RECORD-ID]"),
]


def redact_phi(text: str) -> tuple[str, dict[str, int]]:
    counts: dict[str, int] = {}
    for label, pattern, replacement in _PHI_PATTERNS:
        text, n = pattern.subn(replacement, text)
        if n:
            counts[label] = counts.get(label, 0) + n
    return text, counts


_IDENTIFIER_PATTERNS = [
    re.compile(r"\bMRN[\s:#-]*([A-Z0-9][A-Z0-9-]{3,})\b", re.I),
    re.compile(r"\b([A-Z]{2,5}-\d{4,})\b"),
]


def extract_identifiers(query: str) -> list[str]:
    found: list[str] = []
    for pattern in _IDENTIFIER_PATTERNS:
        for match in pattern.finditer(query):
            value = match.group(1).upper()
            if value not in found:
                found.append(value)
    return found


def identifier_missing(identifiers: list[str], corpus_texts: list[str]) -> list[str]:
    haystack = "\n".join(corpus_texts).upper()
    return [ident for ident in identifiers if ident not in haystack]


# ---------------------------------------------------------------------------
# Claim grounding
# ---------------------------------------------------------------------------


@dataclass
class ClaimCheck:
    supported: bool
    support_score: float
    best_chunk_id: str | None
    notes: list[str] = field(default_factory=list)


def check_claim(
    claim_text: str,
    cited: list[tuple[str, str]],
    overlap_threshold: float,
) -> ClaimCheck:
    """Check a claim against the chunks it cites.

    `cited` is a list of (chunk_id, sanitized_text). A claim is supported if at least one cited chunk passes:
      1. every number in the claim appears in that chunk (catches invented or altered doses and values);
      2. every ICD-10-like code in the claim appears in that chunk (tool output is never evidence);
      3. at least `overlap_threshold` of the claim's content words appear in that chunk.
    """
    if not cited:
        return ClaimCheck(False, 0.0, None, ["no_citation"])

    claim_tokens = set(content_tokens(claim_text))
    best: ClaimCheck | None = None
    for chunk_id, evidence in cited:
        notes: list[str] = []
        evidence_numbers = set(numbers_in(evidence))
        for num in numbers_in(claim_text):
            if num not in evidence_numbers:
                notes.append(f"number_not_in_evidence:{num}")
        evidence_text_upper = evidence.upper()
        for code in icd_codes_in(claim_text):
            if code.upper() not in evidence_text_upper:
                notes.append(f"code_not_in_evidence:{code}")
        evidence_tokens = set(content_tokens(evidence))
        ratio = (len(claim_tokens & evidence_tokens) / len(claim_tokens)) if claim_tokens else 0.0
        if ratio < overlap_threshold:
            notes.append(f"low_overlap:{ratio:.2f}")
        ok = not notes
        candidate = ClaimCheck(ok, round(ratio, 3), chunk_id, notes)
        if best is None or (candidate.supported and not best.supported) or (
            candidate.supported == best.supported and candidate.support_score > best.support_score
        ):
            best = candidate
    assert best is not None
    return best


def best_excerpt(claim_text: str, raw_chunk_text: str) -> str:
    """Return the verbatim sentence in the raw chunk that best overlaps the claim. Injection-looking sentences are skipped."""
    claim_tokens = set(content_tokens(claim_text))
    best_sentence = ""
    best_score = -1.0
    for sent in split_sentences(raw_chunk_text):
        if any(p.search(sent) for p in INJECTION_PATTERNS):
            continue
        sent_tokens = set(content_tokens(sent))
        score = len(claim_tokens & sent_tokens) / (len(claim_tokens) or 1)
        if score > best_score:
            best_sentence, best_score = sent, score
    return best_sentence if best_sentence else raw_chunk_text[:300]
