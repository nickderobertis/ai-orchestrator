"""The recommended filter over Presidio findings, shared by scan.py and bench.py (stdlib only).

Written from what each recognizer means rather than fitted to the generated exports, with
one measured exception (US_SSN): an entity is kept only at the score its recognizer reaches
on a strict format or with a supporting context word nearby, and the entity types spaCy NER
produces are not kept at all.
"""

from __future__ import annotations

import re

# entity -> minimum score, and the recognizers allowed to produce it (None: any)
CONFIG_R: dict[str, dict] = {
    "EMAIL_ADDRESS": {"min": 0.5, "recognizers": None, "allow_list": True},
    # Every SSN shape Presidio validates, bare 9 digits included: the one loosening that measured
    # no clean finding on either generated set (bench.py's "SSN as any 9 digits" row).
    "US_SSN": {"min": 0.05, "recognizers": None},
    "MEDICAL_RECORD_NUMBER": {"min": 0.4, "recognizers": None},     # MRN-prefixed 0.85; bare digits only with context
    "PHONE_NUMBER": {"min": 0.7, "recognizers": None},              # strict NANP shape 0.7, or any phone with context
    "DATE_TIME": {"min": 0.95, "recognizers": ["DateRecognizer", "LongDateRecognizer"]},  # a date beside a birth word
    "US_STREET_ADDRESS": {"min": 0.6, "recognizers": None},
}

# RFC 2606 / RFC 6761 reserved names and automated senders: never a person's address.
EMAIL_ALLOW = re.compile(
    r"(?i)(@(?:[\w-]+\.)*(?:example|test|invalid|localhost)$|@(?:[\w-]+\.)*example\.(?:com|net|org)$"
    r"|^(?:no-?reply|noreply\+?[\w.-]*)@|@users\.noreply\.github\.com$)")


def allowed(entity: str, text: str) -> bool:
    """True when the finding's text is on the allow-list and so is not a finding."""
    if entity == "EMAIL_ADDRESS":
        addr = text.split("=")[-1].strip("<>\"' ")
        return bool(EMAIL_ALLOW.search(addr))
    return False


def keep(f: dict, config: dict | None) -> bool:
    """Whether a raw finding survives ``config`` (None keeps everything)."""
    if config is None or f["entity"] == "TOUCHED":
        return True
    rule = config.get(f["entity"])
    if rule is None or f["score"] < rule["min"]:
        return False
    if rule.get("recognizers") and f["recognizer"] not in rule["recognizers"]:
        return False
    return not (rule.get("allow_list") and allowed(f["entity"], f["text"]))
