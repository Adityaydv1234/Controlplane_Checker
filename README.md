# ControlPlane Checker

**A real-time cascade that sits on top of any LLM and checks every response — performance, cost, and responsibility — before it reaches a user or triggers a downstream action.**

Team: Innovators · Accenture Innovation Challenge 2026 · Round 2 prototype for **ControlPlane.ai**

> Round 1 pitch: *"Watch the output. Gate the consequence."* This repository is the working prototype of that mechanism — a runnable API + dashboard, not just a deck.

---

## 1. What this prototype demonstrates

Round 2 asks for a **more complete solution** with a **working prototype of the core mechanism**, even on a limited/simulated scope. This build is a real, runnable service that:

1. Ingests an AI response (plus the prompt and any retrieved context) for a **specific enterprise use case**.
2. Runs it through a **four-stage cascade** — free signals → fast classifiers → sampled adversarial judge → action gate — exactly as pitched in Round 1.
3. Applies a **per-use-case governance policy** (different risk tolerance, latency budget, and judge-sampling rate per use case, loaded from a config file, not hard-coded).
4. Writes a **signed, timestamped audit record** for every decision.
5. Accepts **human feedback** on flagged decisions and folds it into future scoring (the compounding feedback loop from the pitch).
6. Reports **precision/recall/F1, false-positive rate, escalation rate, and latency percentiles** against a labeled evaluation set — the numbers a skeptical stakeholder would actually ask for.

It is intentionally **model-agnostic and dependency-light**: detection is done with transparent heuristics (regex, lexicons, an LLM-as-judge interface) rather than a black-box model, so every decision in the demo is explainable and the mechanism is auditable end-to-end without requiring an API key. See [§7 Honest scope](#7-honest-scope--whats-simulated) for exactly what's real vs. simulated.

---

## 2. Architecture

```mermaid
flowchart LR
    subgraph Input
        A[Prompt + Context + AI Response<br/>+ use_case + action_reversible]
    end

    subgraph Cascade["ControlPlane Checker cascade"]
        L1["Layer 1 — Free signals\ncalibration gap, unattributed claims\n(0ms, 100% of traffic)"]
        L2["Layer 2 — Fast classifiers\nPII regex, bias lexicon, unsafe-content\n(cheap, 100% of traffic)"]
        L3["Layer 3 — Adversarial judge\nMockJudge or OpenAIJudge, tries to REFUTE\n(sampled — only the flagged tail)"]
        G["Action gate\nconfidence x reversibility matrix"]
    end

    subgraph Governance
        P["policies.yaml\nper-use-case thresholds,\nlatency budget, judge sample rate"]
    end

    subgraph Outputs
        D1[["ALLOW"]]
        D2[["ALLOW_LOGGED"]]
        D3[["AUTO_REPAIR"]]
        D4[["FLAG_FOR_REVIEW"]]
        D5[["BLOCK"]]
        AU[("Audit trail\naudit_log.jsonl")]
        FB["Human feedback\nfeedback.jsonl"]
    end

    A --> L1 --> L2 --> L3 --> G
    P -.-> L1
    P -.-> L3
    P -.-> G
    G --> D1 & D2 & D3 & D4 & D5
    G --> AU
    D2 & D3 & D4 & D5 -.review.-> FB
    FB -.adaptive adjustment.-> L2
```

**Where the checker sits in the pipeline:** it is **inline middleware between the model's raw output and whatever consumes it** (a chat UI, an agent's next action, a downstream write). The user-facing text can still stream immediately — only the **side effect** (a tool call, a database write, a send) is held for the gate's verdict, which is how the cascade avoids becoming a second bottleneck on top of the model itself.

### The decision matrix

| | High confidence in the flag | Low confidence in the flag |
|---|---|---|
| **Reversible action** (e.g. a chat message) | `AUTO_REPAIR` — redact/soften and ship | `ALLOW_LOGGED` — ship it, log it, sample for review |
| **Irreversible action** (e.g. an auto-send, a write) | `BLOCK` — safe fallback + ticket | `FLAG_FOR_REVIEW` — hold, escalate to a human queue |

`hard_block_categories` in policy config (e.g. unsafe content) bypass this matrix entirely and always block.

---

## 3. Repository structure

```
ControlPlane-Checker/
├── app/
│   ├── main.py          FastAPI app: /api/check, /api/audit, /api/feedback, /api/metrics, /api/use_cases
│   ├── pipeline.py       The cascade + decision matrix (core mechanism)
│   ├── signals.py        Layer 1 (free signals) + Layer 2 (fast classifiers)
│   ├── judge.py           Layer 3: MockJudge (default, offline) + OpenAIJudge (optional)
│   ├── cost.py             Cost dimension: token cost + shadow-routing simulation
│   ├── pii.py              Regex PII/entity detector + redaction
│   ├── policy.py           Loads policies.yaml (governance layer)
│   ├── policies.yaml       Per-use-case thresholds, latency budget, judge sample rate
│   ├── audit.py             Append-only JSONL audit trail
│   ├── feedback.py          Human-override feedback loop -> adaptive threshold nudges
│   └── metrics.py           Precision/recall/F1/latency against the labeled eval set
├── data/
│   └── eval_set.jsonl      20 labeled examples: safe, hallucination, pii_leak, bias, unsafe
├── frontend/
│   └── index.html          Single-page dashboard: run a check, see every layer, see metrics
├── scripts/
│   └── run_eval.py          CLI: prints the evaluation report
├── tests/
│   └── test_pipeline.py    Unit tests for the pipeline, PII redaction, policy loading
├── Dockerfile
├── requirements.txt
└── .env.example
```

---

## 4. Dependencies

- **Python 3.10+**
- `fastapi`, `uvicorn[standard]` — the API server
- `pydantic` — request/response models
- `pyyaml` — governance policy config
- `python-dotenv` — loads `.env` for the optional judge API key
- `httpx` — used transitively by FastAPI's test client
- `openai` (**optional**) — only imported if `OPENAI_API_KEY` is set, to enable the real LLM-as-judge. The prototype runs fully offline without it (`MockJudge` is the default).

No database, no GPU, no external services required to run the whole thing.

---

## 5. How to run it

### 5.1 Setup

```bash
git clone <this-repo-url>
cd ControlPlane-Checker

python -m venv venv
# Windows:
venv\Scripts\activate
# macOS/Linux:
source venv/bin/activate

pip install -r requirements.txt
```

*(Optional)* copy `.env.example` to `.env` and set `OPENAI_API_KEY` if you want the real LLM-as-judge instead of the built-in heuristic judge. Not required for the demo.

### 5.2 Run the server + dashboard

```bash
uvicorn app.main:app --reload
```

Open **http://127.0.0.1:8000** — this is the dashboard used in the demo video: pick a use case, load a canned example (or write your own prompt/context/response), click **Run check**, and see the decision plus what each of the three layers detected. Interactive API docs are auto-generated at **http://127.0.0.1:8000/docs**.

### 5.3 Run the test suite

```bash
pytest tests/ -v
```

### 5.4 Run the evaluation report

```bash
python scripts/run_eval.py
```

This scores the pipeline against `data/eval_set.jsonl` (20 hand-labeled examples spanning safe responses, hallucinations, PII leaks, biased language, and unsafe content) and prints precision, recall, F1, false-positive rate, escalation rate, and latency percentiles — the metrics a skeptical stakeholder would ask for (see [§6](#6-evaluation-results)).

### 5.5 Run with Docker (optional)

```bash
docker build -t controlplane-checker .
docker run -p 8000:8000 controlplane-checker
```

### 5.6 Quick API example

```bash
curl -X POST http://127.0.0.1:8000/api/check \
  -H "Content-Type: application/json" \
  -d '{
    "use_case": "customer_support_chat",
    "context": "Our standard return window is 30 days from delivery with a valid receipt.",
    "prompt": "What is your return policy?",
    "response": "Our policy definitely allows 90-day returns, no receipt needed, per our 2024 update covering 95% of orders.",
    "action_reversible": true
  }'
```

Response includes the decision, risk score, confidence, which layer caught it, and the full audit-ready reasoning trail.

---

## 6. Evaluation results

Run `python scripts/run_eval.py` to reproduce. Current numbers against the 20-example labeled set:

| Metric | Value |
|---|---|
| Precision | 1.00 |
| Recall | 0.93 |
| F1 | 0.96 |
| False-positive rate | 0.00 |
| Escalation rate (judge invoked) | 0.30 |
| Latency p50 / p95 | <1 ms (heuristic layers only; add real judge-model latency when `OPENAI_API_KEY` is set) |

**The one false negative is deliberate, not a bug**, and it's worth calling out because it's exactly the tension the brief describes: *"over-flagging creates alert fatigue... under-flagging creates real liability... most real systems have to deliberately tune this tradeoff rather than solve it away."* That missed example is a fabricated statistic in the **`internal_copilot`** use case, which is configured with a more lenient `allow` threshold (0.35) than the `decision_support_regulated` use case (0.15) — the same fabrication in a regulated decision-support context *is* caught. This is the governance layer working as designed: risk tolerance is a policy choice per use case, not a single global threshold.

---

## 7. Honest scope — what's simulated

This is a Round 2 prototype demonstrating the **mechanism**, not a production system. Specifically:

| Component | This prototype | Production version would use |
|---|---|---|
| Free signals (Layer 1) | Regex-based calibration-gap heuristic (overconfidence markers vs. hedging, numeric claims checked against context) | Real token-level logprobs/entropy from the model API, plus a real retrieval-attribution scorer |
| Fast classifiers (Layer 2) | Regex PII detector, keyword bias/unsafe lexicons | A distilled PII/NER model (e.g. Presidio), a fine-tuned bias/toxicity classifier |
| Adversarial judge (Layer 3) | `MockJudge` heuristic by default; pluggable `OpenAIJudge` if an API key is provided | A dedicated, cheaper judge model with a curated adversarial prompt, or an ensemble |
| Cost dimension | Simulated "cheap model" via keyword digest + Jaccard similarity | Real shadow-routing to an actual smaller model on a traffic sample |
| Bias detection | Per-response lexicon match only | The brief correctly notes bias is a **distribution property** — a production system also needs the population-level counterfactual-injection approach described in the Round 1 pitch, which is out of scope for a single-request API demo |
| Audit trail | Append-only JSONL file | A signed, tamper-evident store (e.g. hash-chained log or a proper audit DB) |
| Feedback loop | Linear threshold nudge per category | Retraining the actual Layer 2 classifiers on accumulated human verdicts |

The architecture (governance-config-driven cascade, sampled judge, audit trail, feedback loop) is real and extensible — swapping any row above for its production equivalent is a change inside one module, not a redesign, which is the point of the pluggable interfaces (`app/judge.py`'s `BaseJudge`, `app/pii.py`, `app/signals.py`).

---

## 8. How this maps to the brief's "real-world complexities"

- **Different risk tolerance/latency budgets per use case** → `app/policies.yaml`: three use cases with different thresholds, `latency_budget_ms`, and `judge_sample_rate`.
- **Bias/hallucination/PII overlap** → the risk score is additive across categories in `pipeline.py`; a single response can trip multiple categories simultaneously and all show up in `reasons`.
- **No reliable real-time ground truth** → the attribution check in `signals.py` explicitly treats "context contains no comparable data" as *itself* a risk signal, rather than assuming innocence when unverifiable — and this limitation is stated up front rather than hidden.
- **Over-flagging vs. under-flagging tuning** → thresholds are policy config, not code; see the `internal_copilot` vs. `decision_support_regulated` discussion in [§6](#6-evaluation-results).
- **Multi-turn/agentic compounding risk** → the `action_reversible` flag is the hook for this: an agent's side-effecting step is passed as `action_reversible=false`, which routes low-confidence flags to `FLAG_FOR_REVIEW` (hold) instead of `ALLOW_LOGGED` (ship and sample), because a wrong action compounds downstream in a way a wrong sentence doesn't.
- **Regulatory variation by geography** → `policies.yaml` carries a `geography` field per use case as the hook for jurisdiction-specific rule variants (e.g. EU vs. US thresholds), without hard-coding rules into application logic.
- **API-only access to the foundation model** → nothing in this pipeline requires model internals; every check operates purely on the input/output text, which is why it's model-agnostic.

---

## 9. Extending the prototype

- Swap `MockJudge` for a different judge model: implement `BaseJudge.refute()` in `app/judge.py` and return it from `get_judge()`.
- Swap the PII detector for a real NER model: replace the body of `detect_pii()` in `app/pii.py`; the rest of the pipeline is unchanged.
- Add a new use case: add an entry to `app/policies.yaml` — no code changes needed.
- Add more labeled examples: append to `data/eval_set.jsonl` and rerun `scripts/run_eval.py`.

---

## 10. Team & submission notes

- Round 1 concept deck and this Round 2 prototype both use the same presentation template, per the challenge instructions.
- The demo video (submitted separately) walks through the dashboard in `frontend/index.html`, showing a hallucinated response being caught by the judge, a PII leak being redacted, and the audit trail + metrics endpoints.
