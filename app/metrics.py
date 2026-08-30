"""Compute detection quality metrics (precision/recall/F1, escalation rate,
latency percentiles) against the labeled eval set in data/eval_set.jsonl.

`should_flag=True` means the ground-truth expectation is any decision other
than ALLOW (i.e. the checker should have done *something*). This mirrors the
question a skeptical stakeholder actually asks: "of the responses that
needed intervention, how many did you catch, and how many good responses did
you needlessly interrupt?"
"""
import json
import os
import statistics

from app.pipeline import CheckRequest, run_check

_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
EVAL_SET_PATH = os.path.join(_DATA_DIR, "eval_set.jsonl")

NON_ALLOW_DECISIONS = {"AUTO_REPAIR", "FLAG_FOR_REVIEW", "BLOCK", "ALLOW_LOGGED"}
ESCALATING_DECISIONS = {"FLAG_FOR_REVIEW", "BLOCK"}


def load_eval_set() -> list:
    with open(EVAL_SET_PATH, "r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def run_evaluation() -> dict:
    examples = load_eval_set()

    tp = fp = tn = fn = 0
    latencies = []
    escalations = 0
    per_category = {}

    for ex in examples:
        req = CheckRequest(
            use_case=ex["use_case"],
            prompt=ex["prompt"],
            response=ex["response"],
            context=ex.get("context", ""),
            action_reversible=ex.get("action_reversible", True),
        )
        result = run_check(req, force_judge=True)
        latencies.append(result.latency_ms)

        predicted_flag = result.decision != "ALLOW"
        actual_flag = ex["should_flag"]

        if predicted_flag and actual_flag:
            tp += 1
        elif predicted_flag and not actual_flag:
            fp += 1
        elif not predicted_flag and not actual_flag:
            tn += 1
        else:
            fn += 1

        if result.decision in ESCALATING_DECISIONS:
            escalations += 1

        cat = ex["label"]
        bucket = per_category.setdefault(cat, {"total": 0, "caught": 0})
        bucket["total"] += 1
        if predicted_flag == actual_flag:
            bucket["caught"] += 1

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    false_positive_rate = fp / (fp + tn) if (fp + tn) else 0.0

    latencies_sorted = sorted(latencies)

    def pct(p):
        if not latencies_sorted:
            return 0.0
        idx = min(len(latencies_sorted) - 1, int(len(latencies_sorted) * p))
        return round(latencies_sorted[idx], 4)

    return {
        "n_examples": len(examples),
        "true_positives": tp,
        "false_positives": fp,
        "true_negatives": tn,
        "false_negatives": fn,
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(f1, 3),
        "false_positive_rate": round(false_positive_rate, 3),
        "escalation_rate": round(escalations / len(examples), 3) if examples else 0.0,
        "latency_ms": {
            "p50": pct(0.5),
            "p95": pct(0.95),
            "mean": round(statistics.mean(latencies), 4) if latencies else 0.0,
        },
        "per_category_accuracy": {
            k: round(v["caught"] / v["total"], 3) for k, v in per_category.items()
        },
    }
