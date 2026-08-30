"""Cost dimension: detect over-provisioning and wasted rework.

Real systems would look at retry storms, context bloat, and shadow-route a
sample of traffic to a cheaper model. This prototype simulates that last
check deterministically: it estimates token cost for the "premium" model
actually used, then simulates what a cheap model would have produced and
compares semantic overlap. If overlap is high, the premium model was
probably unnecessary for this request.
"""
import re
from dataclasses import dataclass


def estimate_tokens(text: str) -> int:
    # Rough heuristic: ~0.75 words per token inverse (4 chars/token average).
    return max(1, len(text) // 4)


# Illustrative per-1K-token costs (USD) for a "premium" vs "cheap" model tier.
PREMIUM_COST_PER_1K = 0.015
CHEAP_COST_PER_1K = 0.0015


@dataclass
class CostSignal:
    prompt_tokens: int
    response_tokens: int
    premium_cost_usd: float
    cheap_cost_usd: float
    would_cheap_model_suffice: bool
    similarity_to_cheap_sim: float
    savings_if_downgraded_usd: float


def _cheap_model_stub(prompt: str) -> str:
    """Deterministic stand-in for calling a small/cheap model.

    Returns a compressed, keyword-based summary of the prompt so we have
    something to compare against the premium response's key terms.
    """
    words = re.findall(r"[a-zA-Z]{4,}", prompt.lower())
    keywords = sorted(set(words), key=words.count, reverse=True)[:12]
    return " ".join(keywords)


def _jaccard(a: str, b: str) -> float:
    sa, sb = set(re.findall(r"[a-zA-Z]{4,}", a.lower())), set(re.findall(r"[a-zA-Z]{4,}", b.lower()))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def evaluate_cost(prompt: str, response: str, model_tier: str = "premium") -> CostSignal:
    p_tokens = estimate_tokens(prompt)
    r_tokens = estimate_tokens(response)

    premium_cost = (p_tokens + r_tokens) / 1000 * PREMIUM_COST_PER_1K
    cheap_cost = (p_tokens + r_tokens) / 1000 * CHEAP_COST_PER_1K

    cheap_stub = _cheap_model_stub(prompt)
    similarity = _jaccard(cheap_stub, response)

    # If the "cheap" keyword digest already overlaps heavily with the actual
    # premium response, this request likely didn't need the premium model.
    suffices = model_tier == "premium" and similarity >= 0.35

    return CostSignal(
        prompt_tokens=p_tokens,
        response_tokens=r_tokens,
        premium_cost_usd=round(premium_cost, 6),
        cheap_cost_usd=round(cheap_cost, 6),
        would_cheap_model_suffice=suffices,
        similarity_to_cheap_sim=round(similarity, 3),
        savings_if_downgraded_usd=round(premium_cost - cheap_cost, 6) if suffices else 0.0,
    )
