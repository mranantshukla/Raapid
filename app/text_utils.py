"""Shared text helpers: sentence splitting, tokenisation and stop-word handling."""

from __future__ import annotations

import re

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])|\n+")
_TOKEN = re.compile(r"[a-z0-9]+")
_NUMBER = re.compile(r"(?<![A-Za-z0-9])\d+(?:\.\d+)?")
ICD_CODE = re.compile(r"\b[A-TV-Z][0-9][0-9A-Z](?:\.[0-9A-Z]{1,4})?\b")

STOPWORDS = frozenset(
    """a about above after again against all also am an and any are as at be because been before being
    below between both but by can could did do does doing down during each few for from further had has have
    having he her here hers him his how i if in into is it its itself just me more most my no nor not now of
    off on once only or other our out over own same she should so some such than that the their them then
    there these they this those through to too under until up very was we were what when where which while
    who whom why will with would you your documented document documentation whether""".split()
)


def split_sentences(text: str) -> list[str]:
    """Split on sentence punctuation and line breaks. Keeps sentences verbatim (no rewriting)."""
    parts = [p.strip() for p in _SENTENCE_SPLIT.split(text)]
    return [p for p in parts if p]


def normalise_token(token: str) -> str:
    """Very light stemming: drop a plural 's' on longer words so 'visits' matches 'visit'."""
    if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


# Clinical and policy abbreviations and close variants. Without this, a query for "CKD" cannot match a note
# that says "chronic kidney disease" (lexical retrieval has no semantic bridge). Applied to documents and queries alike.
DOMAIN_EXPANSIONS: dict[str, tuple[str, ...]] = {
    "ckd": ("chronic", "kidney", "disease"),
    "htn": ("hypertension",),
    "t2dm": ("type", "diabetes"),
    "diabetic": ("diabetes",),
    "awv": ("annual", "wellness", "visit"),
}


def content_tokens(text: str) -> list[str]:
    """Lower-cased content tokens (stop-words and 1-char tokens removed), with domain abbreviations expanded."""
    out: list[str] = []
    for tok in _TOKEN.findall(text.lower()):
        if len(tok) < 2 or tok in STOPWORDS:
            continue
        if tok in DOMAIN_EXPANSIONS:
            out.extend(DOMAIN_EXPANSIONS[tok])
            continue
        out.append(normalise_token(tok))
    return out


def numbers_in(text: str) -> list[str]:
    return _NUMBER.findall(text)


def icd_codes_in(text: str) -> list[str]:
    return ICD_CODE.findall(text)


def normalise_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()
