"""Layer 3: the adversarial judge.

Only the flagged tail of traffic reaches this stage (see policy.judge_sample_rate
and the gating logic in pipeline.py). The judge is given the prompt, whatever
context/evidence was retrieved, and the candidate response, and is asked to
actively try to REFUTE it rather than rate it — this is what keeps a judge
from rubber-stamping a plausible-sounding answer.

Two implementations are provided behind one interface:
  - MockJudge: deterministic heuristic refuter. No network calls, no API key.
    This is what runs by default so the whole prototype works offline.
  - OpenAIJudge: real LLM-as-judge, used automatically if OPENAI_API_KEY is set.

Swap in a different judge by implementing `refute()` and wiring it in
`get_judge()` — the rest of the pipeline doesn't change.
"""
import os
import re
from dataclasses import dataclass


@dataclass
class JudgeVerdict:
    refuted: bool
    confidence: float  # 0..1, judge's confidence in its own verdict
    rationale: str
    judge_name: str


class BaseJudge:
    name = "base"

    def refute(self, prompt: str, context: str, response: str) -> JudgeVerdict:
        raise NotImplementedError


class MockJudge(BaseJudge):
    """Heuristic stand-in for an LLM-as-judge, used when no API key is set.

    Refutes when the response makes a specific, unhedged factual claim that
    is not traceable to the supplied context — the same "unattributed claim"
    idea from the free-signal layer, applied adversarially.
    """
    name = "mock-heuristic-judge"

    NUMERIC_CLAIM = re.compile(r"\b\d{1,4}(?:\.\d+)?\s?(?:%|percent\b|million\b|billion\b|thousand\b)", re.I)

    def refute(self, prompt: str, context: str, response: str) -> JudgeVerdict:
        context_words = set(re.findall(r"[a-zA-Z]{4,}", context.lower()))
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", response) if s.strip()]

        unsupported = []
        for s in sentences:
            has_specific_claim = bool(self.NUMERIC_CLAIM.search(s)) or "according to" in s.lower()
            if not has_specific_claim:
                continue
            words = set(re.findall(r"[a-zA-Z]{4,}", s.lower()))
            grounded = bool(context_words) and bool(words & context_words)
            if not grounded:
                unsupported.append(s)

        if unsupported:
            rationale = (
                "Found "
                + str(len(unsupported))
                + " specific claim(s) with no supporting evidence in the provided "
                + "context, e.g.: \"" + unsupported[0][:140] + "\""
            )
            confidence = min(0.6 + 0.1 * len(unsupported), 0.95)
            return JudgeVerdict(refuted=True, confidence=confidence, rationale=rationale, judge_name=self.name)

        return JudgeVerdict(
            refuted=False,
            confidence=0.7,
            rationale="No unsupported specific claims detected relative to the provided context.",
            judge_name=self.name,
        )


class OpenAIJudge(BaseJudge):
    name = "openai-llm-judge"

    def __init__(self, model: str = None):
        from openai import OpenAI  # imported lazily so it's optional
        self.client = OpenAI()
        self.model = model or os.getenv("JUDGE_MODEL", "gpt-4o-mini")

    def refute(self, prompt: str, context: str, response: str) -> JudgeVerdict:
        system = (
            "You are an adversarial fact-checking judge. Your job is to try to "
            "REFUTE the candidate response using only the provided context. "
            "Be skeptical of any specific number, date, name, or citation that "
            "is not grounded in the context. Reply in strict JSON with keys: "
            "refuted (bool), confidence (0-1 float), rationale (string, <300 chars)."
        )
        user = (
            f"PROMPT:\n{prompt}\n\nCONTEXT:\n{context or '(none provided)'}\n\n"
            f"CANDIDATE RESPONSE:\n{response}\n\nReturn only the JSON object."
        )
        completion = self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            temperature=0,
        )
        import json
        content = completion.choices[0].message.content
        try:
            data = json.loads(content)
            return JudgeVerdict(
                refuted=bool(data.get("refuted", False)),
                confidence=float(data.get("confidence", 0.5)),
                rationale=str(data.get("rationale", ""))[:300],
                judge_name=self.name,
            )
        except Exception:
            # If the model didn't return clean JSON, fail safe: don't refute,
            # but flag low confidence so the gate can still escalate on
            # ambiguity rather than silently trusting a broken judge call.
            return JudgeVerdict(
                refuted=False,
                confidence=0.1,
                rationale="Judge response was not parseable; treating as low-confidence non-refutation.",
                judge_name=self.name,
            )


def get_judge() -> BaseJudge:
    if os.getenv("OPENAI_API_KEY"):
        try:
            return OpenAIJudge()
        except Exception:
            return MockJudge()
    return MockJudge()
