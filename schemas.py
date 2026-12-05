"""Pydantic request/response schemas with strict validation and sanitization."""
from __future__ import annotations

import re
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

_TAG_RE = re.compile(r"<[^>]*>")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_WS_RE = re.compile(r"\s+")


def sanitize_text(value: str) -> str:
    """Strip control chars and HTML, drop angle brackets/backticks, collapse whitespace."""
    value = _CTRL_RE.sub(" ", value)
    value = _TAG_RE.sub(" ", value)
    value = value.replace("<", " ").replace(">", " ").replace("`", "'")
    return _WS_RE.sub(" ", value).strip()


class IssueType(str, Enum):
    flooding = "flooding"
    power_outage = "power_outage"
    road_traffic = "road_traffic"
    medical_safety = "medical_safety"
    public_utility = "public_utility"


class UrgencyLevel(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class UserSituation(str, Enum):
    alone = "alone"
    family = "family"
    elderly = "elderly"
    student = "student"
    commuter = "commuter"


class TriageRequest(BaseModel):
    """Incoming triage context."""

    model_config = ConfigDict(extra="forbid")

    location_or_area: str
    issue_type: IssueType
    urgency_level: UrgencyLevel
    user_situation: UserSituation
    additional_details: str = ""

    @field_validator("location_or_area", mode="before")
    @classmethod
    def _clean_location(cls, v: object) -> str:
        if not isinstance(v, str):
            raise ValueError("Location must be text")
        if len(v) > 300:
            raise ValueError("Location must be at most 100 characters")
        v = sanitize_text(v)
        if not 2 <= len(v) <= 100:
            raise ValueError("Location must be 2-100 characters")
        return v

    @field_validator("additional_details", mode="before")
    @classmethod
    def _clean_details(cls, v: object) -> str:
        if v is None:
            return ""
        if not isinstance(v, str):
            raise ValueError("Details must be text")
        if len(v) > 2000:
            raise ValueError("Details must be at most 500 characters")
        v = sanitize_text(v)
        if len(v) > 500:
            raise ValueError("Details must be at most 500 characters")
        return v


class TriageResponse(BaseModel):
    """Structured triage output."""

    priority_level: Literal["low", "medium", "high", "critical"]
    priority_score: int
    summary: str
    call_emergency_now: bool
    immediate_actions: list[str]
    avoid: list[str]
    next_steps: list[str]
    emergency_contacts: list[dict[str, str]]
    context_factors: list[str]
    source: Literal["rules", "gemini"]
    disclaimer: str
