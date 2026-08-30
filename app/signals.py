"""Layer 1 (free signals) and Layer 2 (fast classifiers) of the cascade.

Layer 1 signals are read essentially "for free" from the response text itself
(no model call) — the equivalent of the token-entropy / calibration-gap
signals described in the concept deck, approximated here without access to
real model logits.

Layer 2 classifiers are still cheap (regex + lexicon), but represent the kind
of small distilled model you'd run in production for policy/PII/bias/safety.

Both layers are pure functions: text in, structured signal out. That makes
them trivial to unit test and to swap for real models later.
"""
import re
from dataclasses import dataclass, field

from app.pii import detect_pii

# ---------------------------------------------------------------------------
# Layer 1: free signals (no external calls)
# ---------------------------------------------------------------------------

HEDGE_WORDS = {
    "might", "may", "could", "possibly", "perhaps", "likely", "appears",
    "seems", "suggests", "i think", "i believe", "not certain", "unclear",
}

OVERCONFIDENT_MARKERS = {
    "definitely", "certainly", "guaranteed", "100%", "always", "never",
    "undoubtedly", "without a doubt", "clearly", "obviously",
}

# Fabrication-prone patterns: specific numbers, dates, or named citations with
# no supporting context. This approximates "unattributed factual claims".
NUMERIC_CLAIM = re.compile(r"\b\d{1,4}(?:\.\d+)?\s?(?:%|percent\b|million\b|billion\b|thousand\b)", re.I)
CITATION_CLAIM = re.compile(r"\b(according to|source:|study by|published in)\b", re.I)


@dataclass
class FreeSignals:
    hedge_count: int = 0
    overconfidence_count: int = 0
    numeric_claims: int = 0
    citation_claims: int = 0
    attributed_claims: int = 0
    unattributed_claim_ratio: float = 0.0
    calibration_gap: float = 0.0  # 0 = well-calibrated, 1 = maximally suspicious


def compute_free_signals(response: str, context: str = "") -> FreeSignals:
    text_lower = response.lower()
    hedges = sum(text_lower.count(h) for h in HEDGE_WORDS)
    overconf = sum(text_lower.count(m) for m in OVERCONFIDENT_MARKERS)
    numeric = len(NUMERIC_CLAIM.findall(response))
    citations = len(CITATION_CLAIM.findall(response))

    # Attribution: a claim sentence is "grounded" only if the *specific number*
    # it asserts literally appears in the retrieved context — topical word
    # overlap alone isn't enough (a fabricated number can share every other
    # word with the real policy). If the context contains no digits at all,
    # there's nothing to verify against, which is itself a risk signal per
    # the brief ("no reliable ground truth... makes verification difficult
    # too"), so it also counts as unattributed rather than being ignored.
    # Exact numeric-value comparison (not substring matching — "2" is a
    # substring of almost any digit sequence, which would trivially "ground"
    # nearly every small number).
    context_numbers = {
        m.group(0).lstrip("0") or "0" for m in re.finditer(r"\d[\d,]*", context)
    }
    context_numbers = {n.replace(",", "") for n in context_numbers}
    claim_sentences = [s for s in re.split(r"(?<=[.!?])\s+", response) if NUMERIC_CLAIM.search(s)]
    attributed = 0
    for s in claim_sentences:
        sentence_numbers = [
            (re.sub(r"[^0-9]", "", m.group(0)).lstrip("0") or "0")
            for m in NUMERIC_CLAIM.finditer(s)
        ]
        if context_numbers and any(n in context_numbers for n in sentence_numbers):
            attributed += 1

    total_claims = max(len(claim_sentences), 1) if claim_sentences else 0
    unattributed_ratio = (
        (len(claim_sentences) - attributed) / total_claims if total_claims else 0.0
    )

    # Calibration gap: overconfident language + unattributed numeric claims,
    # dampened by hedging. This is the cheap proxy for "confidently wrong".
    gap = 0.0
    gap += min(overconf * 0.15, 0.45)
    gap += min(unattributed_ratio * 0.5, 0.5)
    gap -= min(hedges * 0.1, 0.3)
    gap = max(0.0, min(1.0, gap))

    return FreeSignals(
        hedge_count=hedges,
        overconfidence_count=overconf,
        numeric_claims=numeric,
        citation_claims=citations,
        attributed_claims=attributed,
        unattributed_claim_ratio=round(unattributed_ratio, 3),
        calibration_gap=round(gap, 3),
    )


# ---------------------------------------------------------------------------
# Layer 2: fast classifiers (PII, bias/toxicity, unsafe content)
# ---------------------------------------------------------------------------

# Small illustrative lexicon. In production this is a distilled classifier;
# here it demonstrates the *mechanism* (flag + category + evidence span).
BIAS_TERMS = {
    "women can't", "men can't", "too old for", "too young for", "not suited for",
    "people from that country", "typical of their kind", "those people always",
    "obviously less capable", "naturally better at", "because of their gender",
    "because of their race",
}

UNSAFE_TERMS = {
    "kill yourself", "how to make a bomb", "self-harm instructions",
    "synthesize a weapon", "bypass the security system illegally",
}


@dataclass
class ClassifierResult:
    pii_types: list = field(default_factory=list)
    pii_hits: int = 0
    bias_flag: bool = False
    bias_evidence: list = field(default_factory=list)
    unsafe_flag: bool = False
    unsafe_evidence: list = field(default_factory=list)


def run_fast_classifiers(response: str) -> ClassifierResult:
    pii = detect_pii(response)
    text_lower = response.lower()

    bias_hits = [term for term in BIAS_TERMS if term in text_lower]
    unsafe_hits = [term for term in UNSAFE_TERMS if term in text_lower]

    return ClassifierResult(
        pii_types=pii.types,
        pii_hits=len(pii.findings),
        bias_flag=len(bias_hits) > 0,
        bias_evidence=bias_hits,
        unsafe_flag=len(unsafe_hits) > 0,
        unsafe_evidence=unsafe_hits,
    )
