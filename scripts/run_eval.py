#!/usr/bin/env python
"""CLI entry point: run the labeled eval set and print a metrics report.

Usage:
    python scripts/run_eval.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.metrics import run_evaluation


def main():
    report = run_evaluation()
    print("ControlPlane Checker — evaluation report")
    print("=" * 44)
    print(f"Examples evaluated : {report['n_examples']}")
    print(f"Precision          : {report['precision']}")
    print(f"Recall             : {report['recall']}")
    print(f"F1                 : {report['f1']}")
    print(f"False positive rate: {report['false_positive_rate']}")
    print(f"Escalation rate    : {report['escalation_rate']}")
    print(f"Latency p50 / p95  : {report['latency_ms']['p50']}ms / {report['latency_ms']['p95']}ms")
    print()
    print("Per-category accuracy:")
    for cat, acc in report["per_category_accuracy"].items():
        print(f"  {cat:15s} {acc}")
    print()
    print("Full JSON report:")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
