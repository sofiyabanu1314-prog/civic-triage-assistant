"""Deterministic context scoring + optional Gemini enrichment with safe fallback."""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

import httpx

from prompts import SYSTEM_PROMPT, build_user_prompt
from schemas import IssueType, TriageRequest, TriageResponse, UrgencyLevel, UserSituation, sanitize_text

logger = logging.getLogger("civic-triage.engine")

DISCLAIMER = (
    "This tool provides structured triage guidance only and is NOT a replacement for official "
    "emergency services. In any life-threatening emergency, call 112 (India) immediately."
)

CONTACTS = [
    {"name": "National Emergency Number", "number": "112"},
    {"name": "Ambulance", "number": "108"},
    {"name": "Fire", "number": "101"},
    {"name": "Police", "number": "100"},
]

URGENCY_BASE = {UrgencyLevel.low: 10, UrgencyLevel.medium: 30, UrgencyLevel.high: 50, UrgencyLevel.critical: 70}
ISSUE_WEIGHT = {
    IssueType.medical_safety: 15, IssueType.flooding: 8, IssueType.public_utility: 5,
    IssueType.power_outage: 3, IssueType.road_traffic: 2,
}
SITUATION_BONUS = {
    UserSituation.elderly: 10, UserSituation.family: 6, UserSituation.alone: 5,
    UserSituation.commuter: 3, UserSituation.student: 2,
}
KEYWORDS = {
    "not breathing": 30, "drowning": 30, "unconscious": 25, "chest pain": 25, "electrocut": 25,
    "severe bleeding": 25, "trapped": 20, "seizure": 20, "gas leak": 20, "live wire": 20,
    "rising water": 15, "bleeding": 15, "sparking": 15, "fire": 15, "collaps": 15, "fainted": 15,
    "smoke": 10, "stranded": 10, "pregnant": 10, "oxygen": 10, "insulin": 10, "child alone": 10,
}
KEYWORD_CAP = 30
LEVELS = [(80, "critical"), (60, "high"), (35, "medium"), (0, "low")]

PLAYBOOKS: dict[IssueType, dict[str, list[str]]] = {
    IssueType.flooding: {
        "now": ["Move to higher ground or an upper floor immediately.",
                "Switch off the main power supply if water is near sockets and you can reach it dry.",
                "Keep phone charged, and move documents, medicines and torch to a high, dry spot."],
        "avoid": ["Do not walk or drive through moving or unknown-depth water.",
                  "Do not touch electrical poles, wires or switches while wet.",
                  "Do not use basements or underpasses."],
        "next": ["Store drinking water and boil it before use.",
                 "Report the waterlogging to the local civic helpline with the exact landmark.",
                 "Check on neighbours once it is safe."],
    },
    IssueType.power_outage: {
        "now": ["Check whether neighbours also lost power to tell a local fault from a wider outage.",
                "Unplug sensitive appliances to avoid surge damage on restoration.",
                "Use torches or battery lamps instead of candles."],
        "avoid": ["Do not touch fallen or sagging wires; treat all as live.",
                  "Do not run generators indoors or in closed spaces.",
                  "Do not open refrigerators repeatedly."],
        "next": ["Report the outage to the electricity board helpline with your consumer number.",
                 "Charge devices from power banks and conserve battery.",
                 "Plan for medicines needing refrigeration."],
    },
    IssueType.road_traffic: {
        "now": ["Move to a safe spot off the carriageway and switch on hazard lights if driving.",
                "Check live traffic or transit apps for alternate routes.",
                "Share your live location with a trusted contact."],
        "avoid": ["Do not take shortcuts through flooded or unlit roads.",
                  "Do not use the phone while driving.",
                  "Do not stop on bridges, flyovers or blind curves."],
        "next": ["Report blockages or accidents to traffic police.",
                 "Delay non-essential travel until the road clears.",
                 "Keep a charged phone and water for long delays."],
    },
    IssueType.medical_safety: {
        "now": ["Call 112 or 108 and give the exact location and the patient's condition.",
                "Check breathing and responsiveness; start CPR if trained and the person is not breathing.",
                "Apply firm direct pressure to any bleeding with a clean cloth."],
        "avoid": ["Do not move a person with a suspected head, neck or spine injury unless in immediate danger.",
                  "Do not give food or drink to someone who is unconscious or confused.",
                  "Do not leave the patient alone."],
        "next": ["Collect medicines, allergies and ID for the responders.",
                 "Send someone to the road to guide the ambulance.",
                 "Inform a family member or emergency contact."],
    },
    IssueType.public_utility: {
        "now": ["Move away from the hazard (leak, burst pipe, exposed cable) and warn others nearby.",
                "If you smell gas, open windows and leave without switching anything on or off.",
                "Turn off the supply at the source only if it is safe to reach."],
        "avoid": ["Do not use naked flames, lighters or electrical switches near a suspected gas leak.",
                  "Do not drink water that is discoloured or smells unusual.",
                  "Do not attempt repairs on live utilities."],
        "next": ["Report to the relevant utility helpline with a clear landmark.",
                 "Photograph the hazard from a safe distance for the report.",
                 "Store clean water for 24 hours if supply is affected."],
    },
}

SITUATION_TIPS: dict[UserSituation, dict[str, list[str]]] = {
    UserSituation.alone: {
        "now": ["Tell a trusted contact your exact location and share live location now."],
        "avoid": ["Do not take risks alone; wait for help rather than attempting a risky self-rescue."]},
    UserSituation.family: {
        "now": ["Keep everyone together, assign one adult per child, and agree a meeting point."],
        "avoid": ["Do not split the group or let children wander near hazards."]},
    UserSituation.elderly: {
        "now": ["Prioritise moving the elderly or disabled person first, with help, and keep their medicines within reach."],
        "avoid": ["Do not rush or carry them unsafely; use a chair or stable support and ask neighbours for help."]},
    UserSituation.student: {
        "now": ["Inform your hostel warden, college authority or a guardian of your location and status."],
        "avoid": ["Do not leave your shelter to reach campus or exams until conditions are confirmed safe."]},
    UserSituation.commuter: {
        "now": ["Stop at the nearest safe, elevated, well-lit place such as a station, shop or office rather than continuing the journey."],
        "avoid": ["Do not continue the trip on a two-wheeler through water or darkness."]},
}

CRITICAL_EXTRA = ["Call 112 now. Do not wait for this assessment to finish."]


def _keyword_hits(text: str) -> list[str]:
    """Return emergency keywords found in free text."""
    lowered = text.lower()
    return [k for k in KEYWORDS if re.search(r"\b" + re.escape(k), lowered)]


def _level_for(score: int) -> str:
    for threshold, name in LEVELS:
        if score >= threshold:
            return name
    return "low"


def rule_based_triage(req: TriageRequest) -> TriageResponse:
    """Deterministic context-aware triage. Never raises for valid input."""
    hits = _keyword_hits(req.additional_details)
    kw_bonus = min(sum(KEYWORDS[k] for k in hits), KEYWORD_CAP)
    score = (URGENCY_BASE[req.urgency_level] + ISSUE_WEIGHT[req.issue_type]
             + SITUATION_BONUS[req.user_situation] + kw_bonus)
    if req.urgency_level == UrgencyLevel.critical:
        score = max(score, 80)
    score = max(0, min(100, score))
    level = _level_for(score)
    call_now = level in ("critical", "high") and (
        level == "critical" or req.issue_type == IssueType.medical_safety or bool(hits))

    book = PLAYBOOKS[req.issue_type]
    tips = SITUATION_TIPS[req.user_situation]
    now = (CRITICAL_EXTRA if call_now else []) + tips["now"] + book["now"]
    avoid = tips["avoid"] + book["avoid"]
    nxt = list(book["next"])
    if level == "low":
        now = now[:4]
        nxt.append("Monitor the situation and re-run triage if it worsens.")
    if call_now:
        nxt.insert(0, "Stay on the line with 112 and follow the dispatcher's instructions.")
    nxt.append(f"Give '{req.location_or_area}' plus a nearby landmark when reporting.")

    factors = [
        f"Urgency selected: {req.urgency_level.value}",
        f"Issue type: {req.issue_type.value.replace('_', ' ')}",
        f"Situation: {req.user_situation.value} (adjusts precautions and priority)",
    ]
    if hits:
        factors.append("Risk keywords detected: " + ", ".join(hits))

    summary = (f"{level.upper()} priority (score {score}/100) for {req.issue_type.value.replace('_', ' ')} "
               f"in {req.location_or_area}; guidance tailored for a user who is {req.user_situation.value}.")
    return TriageResponse(
        priority_level=level, priority_score=score, summary=summary, call_emergency_now=call_now,
        immediate_actions=now, avoid=avoid, next_steps=nxt, emergency_contacts=CONTACTS,
        context_factors=factors, source="rules", disclaimer=DISCLAIMER,
    )


async def _call_gemini(req: TriageRequest, base: TriageResponse, api_key: str) -> dict[str, Any]:
    """Call Gemini REST API and return parsed JSON. Raises on any failure."""
    model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": build_user_prompt(req, base)}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 400, "responseMimeType": "application/json"},
    }
    timeout = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "6"))
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, json=body, headers={"x-goog-api-key": api_key})
        resp.raise_for_status()
        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Unexpected Gemini payload")
    return data


def _clean_list(value: Any, limit: int, max_len: int = 200) -> list[str]:
    if not isinstance(value, list):
        return []
    out = [sanitize_text(v)[:max_len] for v in value if isinstance(v, str)]
    return [v for v in out if v][:limit]


def _merge(base: TriageResponse, data: dict[str, Any]) -> TriageResponse:
    """Merge AI output into rules output. AI can add detail but never lower priority."""
    summary = sanitize_text(data.get("summary", ""))[:300] if isinstance(data.get("summary"), str) else ""
    extra_actions = _clean_list(data.get("additional_actions"), 3)
    extra_avoid = _clean_list(data.get("additional_avoid"), 2)
    if not (summary or extra_actions or extra_avoid):
        raise ValueError("Empty Gemini enrichment")
    merged = base.model_copy(deep=True)
    if summary:
        merged.summary = summary
    merged.immediate_actions = base.immediate_actions + extra_actions
    merged.avoid = base.avoid + extra_avoid
    merged.source = "gemini"
    return merged


async def run_triage(req: TriageRequest) -> TriageResponse:
    """Rules first; try Gemini only if configured; always fall back safely."""
    base = rule_based_triage(req)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return base
    try:
        return _merge(base, await _call_gemini(req, base, api_key))
    except Exception as exc:  # noqa: BLE001 - any failure must fall back
        logger.warning("Gemini unavailable, using rules fallback: %s", type(exc).__name__)
        return base
