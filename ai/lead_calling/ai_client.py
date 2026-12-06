"""
AI client used to score a finished call, generate a structured AI Call Summary,
extract requirement / budget / timeline, detect opt-out (DND), and parse
requested follow-up / appointment date-times.

If AI_API_KEY / OPENAI_API_KEY is configured, the transcript is sent to the
LLM. Otherwise a deterministic rule/regex-based analyzer is used so the entire
pipeline runs end-to-end without any external API key.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from .schemas import CallStatus, InterestLevel, Lead

AI_API_KEY = os.getenv("AI_API_KEY") or os.getenv("OPENAI_API_KEY")
AI_MODEL = os.getenv("AI_SCORING_MODEL", "gpt-4o-mini")

POSITIVE_WORDS = {
    "interested", "yes", "sounds good", "sure", "definitely", "book",
    "appointment", "proceed", "go ahead", "when can", "how much", "send proposal",
    "quote", "demo",
}
NEGATIVE_WORDS = {
    "not interested", "no thanks", "already have", "don't need", "do not need",
}
OPT_OUT_PHRASES = {
    "remove my number", "stop calling", "do not call", "don't call", "dnd", "opt out",
}
FOLLOW_UP_PHRASES = {
    "call me", "follow up", "follow-up", "call back", "callback", "later", "tomorrow", "next week", "next month",
}

_BUDGET_RE = re.compile(
    r"(?:₹|rs\.?|inr|\$)\s?[\d,]+(?:\s*(?:-|to|–)\s*(?:₹|rs\.?|inr|\$)?\s?[\d,]+)?(?:\s*[kKlL])?",
    re.IGNORECASE,
)
_TIMELINE_RE = re.compile(
    r"(within\s+\d+\s+(?:days?|weeks?|months?)|next\s+(?:week|month)|this\s+(?:week|month)|immediately|asap)",
    re.IGNORECASE,
)
_TIME_OF_DAY_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", re.IGNORECASE)


@dataclass
class CallAnalysis:
    interest: InterestLevel
    score: int
    suggested_status: CallStatus
    next_action: str
    ai_summary: str
    requirement: Optional[str] = None
    extracted_budget: Optional[str] = None
    timeline: Optional[str] = None
    follow_up_at: Optional[datetime] = None
    appointment_at: Optional[datetime] = None
    opted_out: bool = False


def extract_followup_datetime(transcript: str, now: Optional[datetime] = None) -> Optional[datetime]:
    """Extract a requested follow-up or appointment datetime from natural language."""
    if not transcript:
        return None
    text = transcript.lower()
    base = now or datetime.utcnow()

    target_date: Optional[datetime] = None
    if "tomorrow" in text:
        target_date = base + timedelta(days=1)
    elif "day after tomorrow" in text:
        target_date = base + timedelta(days=2)
    elif "next week" in text:
        target_date = base + timedelta(days=7)
    elif "next month" in text:
        target_date = base + timedelta(days=30)
    else:
        in_days = re.search(r"in\s+(\d+)\s+days?", text)
        if in_days:
            target_date = base + timedelta(days=int(in_days.group(1)))

    time_match = _TIME_OF_DAY_RE.search(text)
    if target_date is None and time_match is None:
        return None

    if target_date is None:
        target_date = base

    hour = 11
    minute = 0
    if time_match:
        hour = int(time_match.group(1))
        minute = int(time_match.group(2) or 0)
        ampm = time_match.group(3).lower()
        if ampm == "pm" and hour < 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0

    candidate = target_date.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= base and "tomorrow" not in text and "next" not in text:
        candidate = candidate + timedelta(days=1)
    return candidate


def _extract_details(transcript: str, lead: Optional[Lead] = None) -> tuple[Optional[str], Optional[str], Optional[str]]:
    budget_match = _BUDGET_RE.search(transcript or "")
    extracted_budget = budget_match.group(0).strip() if budget_match else (lead.budget if lead else None)

    timeline_match = _TIMELINE_RE.search(transcript or "")
    timeline = timeline_match.group(0).strip() if timeline_match else None

    requirement = lead.service if lead and lead.service else None
    req_match = re.search(
        r"(?:looking for|need|require|want)\s+(?:a|an)?\s*([^.,;\n]{4,60})",
        transcript or "",
        re.IGNORECASE,
    )
    if req_match:
        requirement = req_match.group(1).strip()

    return requirement, extracted_budget, timeline


def _heuristic_analysis(
    transcript: str,
    duration_seconds: int,
    lead: Optional[Lead] = None,
) -> CallAnalysis:
    text = (transcript or "").lower()
    lead_name = lead.name if lead else "Lead"
    requirement, extracted_budget, timeline = _extract_details(transcript or "", lead)
    scheduled_dt = extract_followup_datetime(transcript or "")

    if any(phrase in text for phrase in OPT_OUT_PHRASES):
        return CallAnalysis(
            interest=InterestLevel.LOW,
            score=0,
            suggested_status=CallStatus.DND_SKIPPED,
            next_action="Do Not Call (Opted Out)",
            ai_summary=f"{lead_name} requested to opt out and stop receiving calls.",
            requirement=requirement,
            extracted_budget=extracted_budget,
            timeline=timeline,
            opted_out=True,
        )

    if any(phrase in text for phrase in NEGATIVE_WORDS):
        return CallAnalysis(
            interest=InterestLevel.LOW,
            score=15,
            suggested_status=CallStatus.NOT_INTERESTED,
            next_action="Close Lead",
            ai_summary=f"{lead_name} indicated they are not interested at this time.",
            requirement=requirement,
            extracted_budget=extracted_budget,
            timeline=timeline,
        )

    positive_hits = sum(1 for phrase in POSITIVE_WORDS if phrase in text)
    has_followup_request = any(phrase in text for phrase in FOLLOW_UP_PHRASES) or scheduled_dt is not None

    if "appointment" in text or "schedule" in text or "demo" in text or positive_hits >= 3:
        appt_dt = scheduled_dt or (datetime.utcnow() + timedelta(days=1)).replace(hour=11, minute=0, second=0, microsecond=0)
        score = min(98, 82 + positive_hits * 4)
        return CallAnalysis(
            interest=InterestLevel.HIGH,
            score=score,
            suggested_status=CallStatus.APPOINTMENT,
            next_action="Sales manager should confirm appointment within 30 minutes.",
            ai_summary=(
                f"{lead_name} showed high interest"
                + (f" in {requirement}" if requirement else "")
                + (f" (budget: {extracted_budget})" if extracted_budget else "")
                + (f", timeline: {timeline}" if timeline else "")
                + ". Appointment requested."
            ),
            requirement=requirement,
            extracted_budget=extracted_budget,
            timeline=timeline,
            appointment_at=appt_dt,
        )

    if has_followup_request and positive_hits == 0:
        fu_dt = scheduled_dt or (datetime.utcnow() + timedelta(days=1)).replace(hour=11, minute=0, second=0, microsecond=0)
        return CallAnalysis(
            interest=InterestLevel.MEDIUM,
            score=62,
            suggested_status=CallStatus.FOLLOW_UP,
            next_action=f"Auto follow-up scheduled for {fu_dt.strftime('%d-%b-%Y %I:%M %p')}",
            ai_summary=f"{lead_name} asked for a follow-up call on {fu_dt.strftime('%d-%b-%Y at %I:%M %p')}.",
            requirement=requirement,
            extracted_budget=extracted_budget,
            timeline=timeline,
            follow_up_at=fu_dt,
        )

    if positive_hits >= 1:
        base = 65 + min(positive_hits * 8, 28)
        interest = InterestLevel.HIGH if base >= 78 else InterestLevel.MEDIUM
        fu_dt = scheduled_dt
        status = CallStatus.FOLLOW_UP if fu_dt else CallStatus.INTERESTED
        return CallAnalysis(
            interest=interest,
            score=base,
            suggested_status=status,
            next_action="Sales Call" if not fu_dt else f"Follow-up on {fu_dt.strftime('%d-%b %I:%M %p')}",
            ai_summary=(
                f"{lead_name} is interested"
                + (f" in {requirement}" if requirement else "")
                + (f" with budget {extracted_budget}" if extracted_budget else "")
                + (f", timeline {timeline}" if timeline else "")
                + "."
            ),
            requirement=requirement,
            extracted_budget=extracted_budget,
            timeline=timeline,
            follow_up_at=fu_dt,
        )

    if duration_seconds >= 60:
        fu_dt = scheduled_dt or (datetime.utcnow() + timedelta(days=2)).replace(hour=11, minute=0, second=0, microsecond=0)
        return CallAnalysis(
            interest=InterestLevel.MEDIUM,
            score=55,
            suggested_status=CallStatus.FOLLOW_UP,
            next_action=f"Follow-up on {fu_dt.strftime('%d-%b-%Y %I:%M %p')}",
            ai_summary=f"Spoke with {lead_name} for {duration_seconds}s; scheduled follow-up to share more details.",
            requirement=requirement,
            extracted_budget=extracted_budget,
            timeline=timeline,
            follow_up_at=fu_dt,
        )

    return CallAnalysis(
        interest=InterestLevel.LOW,
        score=30,
        suggested_status=CallStatus.FOLLOW_UP,
        next_action="Follow-up",
        ai_summary=f"Brief call with {lead_name}; needs follow-up qualification.",
        requirement=requirement,
        extracted_budget=extracted_budget,
        timeline=timeline,
    )


def _llm_analysis(
    transcript: str,
    duration_seconds: int,
    lead: Optional[Lead] = None,
) -> CallAnalysis | None:
    if not AI_API_KEY:
        return None
    try:
        import urllib.request

        lead_ctx = (
            f"Lead: {lead.name}, Service: {lead.service}, Budget: {lead.budget}, City: {lead.city}"
            if lead
            else ""
        )
        payload = {
            "model": AI_MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You analyze a sales call transcript. Respond ONLY with JSON: "
                        '{"interest": "High|Medium|Low", "score": 0-100, '
                        '"status": "Interested|Not Interested|Follow-up|Appointment|Converted|DND / Opted Out", '
                        '"next_action": "short string", '
                        '"ai_summary": "2-sentence summary", '
                        '"requirement": "string or null", '
                        '"extracted_budget": "string or null", '
                        '"timeline": "string or null", '
                        '"opted_out": false}'
                    ),
                },
                {"role": "user", "content": f"{lead_ctx}\nDuration: {duration_seconds}s\nTranscript:\n{transcript or '(none)'}"},
            ],
            "max_tokens": 350,
        }
        request = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps(payload).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {AI_API_KEY}",
            },
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            body = json.loads(response.read().decode())
        content = body["choices"][0]["message"]["content"]
        parsed = json.loads(re.search(r"\{.*\}", content, re.S).group())
        scheduled_dt = extract_followup_datetime(transcript or "")
        status = CallStatus(parsed.get("status", "Follow-up"))
        return CallAnalysis(
            interest=InterestLevel(parsed.get("interest", "Medium")),
            score=int(parsed.get("score", 50)),
            suggested_status=status,
            next_action=parsed.get("next_action", "Follow-up"),
            ai_summary=parsed.get("ai_summary") or "Call completed.",
            requirement=parsed.get("requirement"),
            extracted_budget=parsed.get("extracted_budget"),
            timeline=parsed.get("timeline"),
            follow_up_at=scheduled_dt if status == CallStatus.FOLLOW_UP else None,
            appointment_at=scheduled_dt if status == CallStatus.APPOINTMENT else None,
            opted_out=bool(parsed.get("opted_out", False)),
        )
    except Exception:
        return None


def analyze_call(
    transcript: str,
    duration_seconds: int,
    lead: Optional[Lead] = None,
) -> CallAnalysis:
    """Score a call transcript and extract structured AI Call Summary + follow-up."""
    return _llm_analysis(transcript, duration_seconds, lead=lead) or _heuristic_analysis(
        transcript, duration_seconds, lead=lead
    )
