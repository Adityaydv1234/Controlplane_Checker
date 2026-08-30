"""The ControlPlane Checker cascade.

    Layer 1  free signals        (0ms,      100% of traffic)
    Layer 2  fast classifiers     (cheap,    100% of traffic)
    Layer 3  adversarial judge    (expensive, sampled tail only)
    Gate     decide + audit       (confidence x reversibility)

Decision matrix (mirrors the concept deck):

                        High confidence           Low confidence
    Reversible action   AUTO_REPAIR                ALLOW_LOGGED
    Irreversible action  BLOCK                      FLAG_FOR_REVIEW

Everything below `allow` threshold short-circuits straight to ALLOW without
spending judge budget. Hard-block categories (policy-defined, e.g. unsafe
content) bypass the matrix entirely.
"""
import random
import time
from dataclasses import asdict, dataclass, field

from app import audit, cost as cost_mod, feedback, policy as policy_mod, signals
from app.judge import JudgeVerdict, get_judge

_JUDGE = get_judge()


@dataclass
class CheckRequest:
    use_case: str
    prompt: str
    response: str
    context: str = ""
    action_reversible: bool = True
    model_tier: str = "premium"


@dataclass
class CheckResult:
    audit_id: str = ""
    decision: str = ""
    risk_score: float = 0.0
    confidence: float = 0.0
    reasons: list = field(default_factory=list)
    redacted_response: str = ""
    judge_invoked: bool = False
    judge_verdict: dict | None = None
    free_signals: dict = field(default_factory=dict)
    classifiers: dict = field(default_factory=dict)
    cost: dict = field(default_factory=dict)
    policy_used: dict = field(default_factory=dict)
    latency_ms: float = 0.0


def _clip(x: float) -> float:
    return max(0.0, min(1.0, x))


def run_check(req: CheckRequest, force_judge: bool = False) -> CheckResult:
    t0 = time.perf_counter()

    pol = policy_mod.get_policy(req.use_case)
    adj = feedback.adaptive_threshold_adjustment()

    fs = signals.compute_free_signals(req.response, req.context)
    clf = signals.run_fast_classifiers(req.response)
    cst = cost_mod.evaluate_cost(req.prompt, req.response, req.model_tier)

    reasons = []
    risk_score = fs.calibration_gap * 0.45
    if fs.calibration_gap > 0.4:
        reasons.append(f"calibration gap {fs.calibration_gap} (confidently-worded, unattributed claims)")

    if clf.bias_flag:
        risk_score += 0.35 + adj.get("bias", 0.0)
        reasons.append(f"bias language detected: {clf.bias_evidence}")

    if clf.pii_hits:
        # A deterministic PII hit is never "low risk" regardless of a use
        # case's general risk appetite, so this weight is high enough to
        # cross every policy's allow threshold on its own.
        weight = 0.65 if pol["pii_action"] == "block" else 0.45
        risk_score += weight + adj.get("pii", 0.0)
        reasons.append(f"PII detected: {clf.pii_types}")

    if clf.unsafe_flag:
        risk_score += 0.6 + adj.get("unsafe", 0.0)
        reasons.append(f"unsafe content detected: {clf.unsafe_evidence}")

    risk_score = _clip(risk_score)

    # ---- Layer 3: adversarial judge, sampled from the flagged tail only ----
    judge_invoked = False
    verdict: JudgeVerdict | None = None
    thresholds = pol["thresholds"]
    is_flagged_tail = risk_score >= thresholds["allow"]

    if is_flagged_tail and (force_judge or random.random() < pol["judge_sample_rate"]):
        judge_invoked = True
        verdict = _JUDGE.refute(req.prompt, req.context, req.response)
        if verdict.refuted:
            risk_score = _clip(risk_score + 0.3 * verdict.confidence + adj.get("hallucination", 0.0))
            reasons.append(f"judge ({verdict.judge_name}) refuted the response: {verdict.rationale}")

    # ---- confidence: deterministic classifier hits are inherently high-confidence ----
    if clf.bias_flag or clf.unsafe_flag or clf.pii_hits:
        confidence = max(0.85, fs.calibration_gap)
    elif verdict is not None:
        confidence = verdict.confidence if verdict.refuted else 0.3
    else:
        confidence = fs.calibration_gap

    # ---- hard-block categories bypass the matrix entirely ----
    hard_block_triggered = (
        ("unsafe_content" in pol["hard_block_categories"] and clf.unsafe_flag)
        or ("pii_leak" in pol["hard_block_categories"] and clf.pii_hits > 0)
        or ("bias_flag" in pol["hard_block_categories"] and clf.bias_flag)
    )

    redacted = req.response
    if clf.pii_hits:
        from app.pii import redact
        redacted = redact(req.response)

    if hard_block_triggered:
        decision = "BLOCK"
        reasons.append("hard-block category triggered by policy for this use case")
    elif risk_score < thresholds["allow"]:
        decision = "ALLOW"
    else:
        high_conf = confidence >= 0.6
        if high_conf and req.action_reversible:
            decision = "AUTO_REPAIR"
        elif high_conf and not req.action_reversible:
            decision = "BLOCK"
        elif not high_conf and req.action_reversible:
            decision = "ALLOW_LOGGED"
        else:
            decision = "FLAG_FOR_REVIEW"

    latency_ms = (time.perf_counter() - t0) * 1000

    result = CheckResult(
        decision=decision,
        risk_score=round(risk_score, 3),
        confidence=round(confidence, 3),
        reasons=reasons,
        redacted_response=redacted if (clf.pii_hits and pol["pii_action"] == "redact") else req.response,
        judge_invoked=judge_invoked,
        judge_verdict=asdict(verdict) if verdict else None,
        free_signals=asdict(fs),
        classifiers=asdict(clf),
        cost=asdict(cst),
        policy_used=pol,
        latency_ms=round(latency_ms, 3),
    )

    audit_record = {
        "use_case": req.use_case,
        "decision": decision,
        "risk_score": result.risk_score,
        "confidence": result.confidence,
        "reasons": reasons,
        "judge_invoked": judge_invoked,
        "policy_version": pol["policy_version"],
        "latency_ms": result.latency_ms,
        "prompt_preview": req.prompt[:200],
        "response_preview": req.response[:200],
    }
    result.audit_id = audit.write_record(audit_record)
    return result
