"""Append-only audit trail.

Every decision the pipeline makes is written as one JSON line, including the
policy version in force at the time. This is the "signed, per-decision
record" the concept deck describes — here it's a plain JSONL file, which is
enough to demonstrate the mechanism; swapping in an actual DB or a
cryptographic signature is a drop-in change to `write_record`.
"""
import json
import os
import threading
import uuid
from datetime import datetime, timezone

_LOCK = threading.Lock()
_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
AUDIT_LOG_PATH = os.path.join(_DATA_DIR, "audit_log.jsonl")


def write_record(record: dict) -> str:
    os.makedirs(_DATA_DIR, exist_ok=True)
    record = dict(record)
    record["audit_id"] = record.get("audit_id") or str(uuid.uuid4())
    record["timestamp"] = datetime.now(timezone.utc).isoformat()
    with _LOCK:
        with open(AUDIT_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
    return record["audit_id"]


def read_records(limit: int = 100) -> list:
    if not os.path.exists(AUDIT_LOG_PATH):
        return []
    with open(AUDIT_LOG_PATH, "r", encoding="utf-8") as f:
        lines = f.readlines()
    records = [json.loads(l) for l in lines[-limit:]]
    records.reverse()
    return records


def get_record(audit_id: str) -> dict | None:
    if not os.path.exists(AUDIT_LOG_PATH):
        return None
    with open(AUDIT_LOG_PATH, "r", encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            if rec.get("audit_id") == audit_id:
                return rec
    return None
