"""FastAPI entry point for the ControlPlane Checker prototype.

Run with:  uvicorn app.main:app --reload
Then open: http://127.0.0.1:8000
"""
import json
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

from app import audit, feedback, policy as policy_mod
from app.metrics import run_evaluation
from app.pipeline import CheckRequest, run_check

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
DATA_DIR = BASE_DIR / "data"

app = FastAPI(
    title="ControlPlane Checker",
    description="A real-time cascade that sits on top of any LLM and checks every response "
    "for performance (confidently-wrong), cost, and responsibility risk before it reaches "
    "the user or triggers a downstream action.",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class CheckIn(BaseModel):
    use_case: str
    prompt: str
    response: str
    context: str = ""
    action_reversible: bool = True
    model_tier: str = "premium"


class FeedbackIn(BaseModel):
    audit_id: str
    human_verdict: str  # "confirm" | "override"
    category: str        # "hallucination" | "bias" | "pii" | "unsafe"
    notes: str = ""


@app.get("/api/use_cases")
def get_use_cases():
    return [policy_mod.get_policy(uc) for uc in policy_mod.list_use_cases()]


@app.post("/api/check")
def check(payload: CheckIn):
    req = CheckRequest(
        use_case=payload.use_case,
        prompt=payload.prompt,
        response=payload.response,
        context=payload.context,
        action_reversible=payload.action_reversible,
        model_tier=payload.model_tier,
    )
    result = run_check(req)
    return result.__dict__ | {
        "free_signals": result.free_signals,
        "classifiers": result.classifiers,
        "cost": result.cost,
    }


@app.get("/api/audit")
def get_audit(limit: int = 50):
    return audit.read_records(limit=limit)


@app.post("/api/feedback")
def post_feedback(payload: FeedbackIn):
    record = audit.get_record(payload.audit_id)
    if record is None:
        raise HTTPException(status_code=404, detail="audit_id not found")
    entry = feedback.record_feedback(
        audit_id=payload.audit_id,
        human_verdict=payload.human_verdict,
        category=payload.category,
        notes=payload.notes,
    )
    return {"stored": entry, "current_adjustments": feedback.adaptive_threshold_adjustment()}


@app.get("/api/metrics")
def get_metrics():
    return run_evaluation()


@app.get("/api/demo_examples")
def get_demo_examples():
    path = DATA_DIR / "eval_set.jsonl"
    examples = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                examples.append(json.loads(line))
    return examples


# ---- static frontend ----
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/")
    def serve_index():
        return FileResponse(str(FRONTEND_DIR / "index.html"))
