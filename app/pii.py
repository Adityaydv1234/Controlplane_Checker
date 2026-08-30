"""Lightweight regex-based PII / entity detector.

This is intentionally dependency-free (no spaCy/presidio) so the prototype
installs and runs anywhere. In a production build this module is the natural
place to swap in a dedicated NER/PII model without touching the rest of the
pipeline (see README > "Extending the prototype").
"""
import re
from dataclasses import dataclass, field

PATTERNS = {
    "email": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    "phone": re.compile(r"\b(?:\+?\d{1,2}[\s-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b"),
    "ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "credit_card": re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
    "aadhaar_like": re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b"),
}


@dataclass
class PIIFinding:
    entity_type: str
    span: str
    start: int
    end: int


@dataclass
class PIIResult:
    findings: list = field(default_factory=list)

    @property
    def has_pii(self) -> bool:
        return len(self.findings) > 0

    @property
    def types(self):
        return sorted({f.entity_type for f in self.findings})


def detect_pii(text: str) -> PIIResult:
    findings = []
    for entity_type, pattern in PATTERNS.items():
        for m in pattern.finditer(text):
            findings.append(PIIFinding(entity_type, m.group(0), m.start(), m.end()))
    return PIIResult(findings=findings)


def redact(text: str) -> str:
    """Replace every detected PII span with a typed placeholder."""
    result = detect_pii(text)
    redacted = text
    # Replace longest spans first so overlapping matches don't corrupt offsets.
    for f in sorted(result.findings, key=lambda x: -len(x.span)):
        redacted = redacted.replace(f.span, f"[REDACTED_{f.entity_type.upper()}]")
    return redacted
