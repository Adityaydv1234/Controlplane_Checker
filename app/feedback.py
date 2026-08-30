"""Feedback loop: human overrides adjust future scoring.

When a human reviewer overrides a decision (e.g. un-blocks a false positive,
or blocks something the system allowed), that verdict is stored and folded
into a lightweight adaptive weight. This is a deliberately simple stand-in
for "every human verdict distils into the cheap classifiers" — enough to
demonstrate the mechanism end-to-end without training a real model.
"""
import json
import os
import threading
from collections import defaultdict

_LOCK = threading.Lock()
_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
FEEDBACK_PATH = os.path.join(_DATA_DIR, "feedback.jsonl")


def record_feedback(audit_id: str, human_verdict: str, category: str, notes: str = "") -> dict:
    """human_verdict: 'confirm' (the flag was correct) or 'override' (it was a false positive/negative)."""
    os.makedirs(_DATA_DIR, exist_ok=True)
    entry = {
        "audit_id": audit_id,
        "human_verdict": human_verdict,
        "category": category,
        "notes": notes,
    }
    with _LOCK:
        with open(FEEDBACK_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    return entry


def adaptive_threshold_adjustment() -> dict:
    """Summarize feedback into a per-category adjustment the pipeline can apply.

    Every 'override' on a category nudges that category's effective threshold
    up slightly (be less trigger-happy); every 'confirm' nudges it down
    slightly (keep catching this pattern). Clamped to +/- 0.1 so it can never
    swamp the policy-defined thresholds.
    """
    if not os.path.exists(FEEDBACK_PATH):
        return {}
    tally = defaultdict(lambda: {"confirm": 0, "override": 0})
    with open(FEEDBACK_PATH, "r", encoding="utf-8") as f:
        for line in f:
            entry = json.loads(line)
            tally[entry["category"]][entry["human_verdict"]] += 1

    adjustments = {}
    for category, counts in tally.items():
        net = counts["override"] - counts["confirm"]
        adjustment = max(-0.1, min(0.1, net * 0.02))
        adjustments[category] = round(adjustment, 3)
    return adjustments
