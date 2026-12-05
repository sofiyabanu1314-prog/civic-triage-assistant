# Context-Aware Civic & Emergency Triage Assistant

Fast, resilient web assistant that gives prioritised, context-aware guidance during civic or emergency situations
(flooding, power outages, road disruption, medical/safety incidents, public utility issues).

> **Safety disclaimer:** This tool provides structured triage guidance only and is not a replacement for official
> emergency services. In any life-threatening emergency, call **112** (India) immediately.

## Architecture

- `main.py` - FastAPI app: UI route, `/api/triage`, `/health`, security headers, clean JSON errors (no stack traces).
- `schemas.py` - Pydantic models with enum validation, length limits and HTML/control-character sanitization.
- `triage_engine.py` - Deterministic scoring and playbooks, plus optional Gemini enrichment with automatic fallback.
- `prompts.py` - LLM prompt templates (user fields are passed as untrusted data).
- `templates/`, `static/` - Accessible, high-contrast, responsive UI (labels, `aria-live` results, keyboard friendly).
- `tests/test_triage.py` - Unit and API tests.

## How context-aware triage works

Score (0-100) = urgency base (10/30/50/70) + issue weight + user-situation bonus (elderly, family, alone,
commuter, student) + emergency keyword bonus from the details (capped at 30). Selecting "critical" urgency
guarantees a CRITICAL level. Levels: >=80 critical, >=60 high, >=35 medium, otherwise low.

The issue-specific playbook is merged with situation-specific tips to produce "what to do now",
"what to avoid" and "next steps". High-risk cases put "Call 112 now" first.

If `GEMINI_API_KEY` is set, Gemini adds a tailored summary and up to 3 extra actions. It can never lower the
rule-based priority. On a missing key, timeout, rate limit, bad JSON or any other error, the engine silently
returns the rule-based result, so the app always works.

## Run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # optional; export GEMINI_API_KEY to enable AI enrichment
uvicorn main:app --host 0.0.0.0 --port 8080
```

Open http://localhost:8080.

## Tests

```bash
pytest -q
```

## Docker / Cloud Run

```bash
docker build -t civic-triage . && docker run -p 8080:8080 civic-triage
```

The container listens on `0.0.0.0:8080`. Provide `GEMINI_API_KEY` as an environment variable or secret, never in code.

## Assumptions

- Emergency numbers are for India (112, 108, 101, 100).
- Guidance is general first-response advice, not medical, legal or engineering advice.
- No user data is stored; inputs are validated, sanitized and rendered with `textContent`.
