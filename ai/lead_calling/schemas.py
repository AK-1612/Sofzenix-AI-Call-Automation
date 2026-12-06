"""
Pydantic schemas for the AI Call Automation from Excel feature.

Covers:
- Lead: a row imported from the sales/leads Excel sheet with validation & DND state.
- Campaign: configurable calling campaign (time window, rate limit, retries, script).
- CallStatus: the fixed lifecycle of a call attempt.
- CallResult: the record & AI call summary automatically saved after each AI call.
- ScheduledFollowUp: automatic follow-ups and no-answer retries.
- CampaignDashboardStats: KPI metrics for the Excel Call Campaign Dashboard.
"""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator


class CallStatus(str, Enum):
    """Fixed set of call statuses tracked for every lead."""

    NOT_CALLED = "Not Called"
    CALLING = "Calling"
    CONNECTED = "Connected"
    NO_ANSWER = "No Answer"
    BUSY = "Busy"
    FAILED = "Failed"
    INTERESTED = "Interested"
    NOT_INTERESTED = "Not Interested"
    FOLLOW_UP = "Follow-up"
    APPOINTMENT = "Appointment"
    CONVERTED = "Converted"
    NO_RESPONSE = "Calling Completed – No Response"
    DND_SKIPPED = "DND / Opted Out"


class InterestLevel(str, Enum):
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"
    NONE = "—"


class CampaignStatus(str, Enum):
    DRAFT = "Draft"
    RUNNING = "Running"
    PAUSED = "Paused"
    COMPLETED = "Completed"


# Statuses that represent "the phone never really connected" -> no interest/score yet.
NO_CONTACT_STATUSES = {
    CallStatus.NOT_CALLED,
    CallStatus.CALLING,
    CallStatus.NO_ANSWER,
    CallStatus.BUSY,
    CallStatus.FAILED,
    CallStatus.NO_RESPONSE,
    CallStatus.DND_SKIPPED,
}

RETRYABLE_STATUSES = {
    CallStatus.NO_ANSWER,
    CallStatus.BUSY,
    CallStatus.FAILED,
}

TERMINAL_STATUSES = {
    CallStatus.NOT_INTERESTED,
    CallStatus.CONVERTED,
    CallStatus.NO_RESPONSE,
    CallStatus.DND_SKIPPED,
}

# Default "Next Action" suggested per status, used when the AI scoring step
# does not override it explicitly.
DEFAULT_NEXT_ACTION = {
    CallStatus.NOT_CALLED: "Call Lead",
    CallStatus.CALLING: "Wait",
    CallStatus.CONNECTED: "Review Transcript",
    CallStatus.NO_ANSWER: "Retry",
    CallStatus.BUSY: "Retry",
    CallStatus.FAILED: "Retry",
    CallStatus.INTERESTED: "Sales Call",
    CallStatus.NOT_INTERESTED: "Close Lead",
    CallStatus.FOLLOW_UP: "Follow-up",
    CallStatus.APPOINTMENT: "Confirm Appointment",
    CallStatus.CONVERTED: "Onboard Client",
    CallStatus.NO_RESPONSE: "Stop Calling (Max Attempts)",
    CallStatus.DND_SKIPPED: "Do Not Call (Opt-Out)",
}

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def normalize_phone_number(value: str, default_country_code: str = "+91") -> str:
    """Normalize a phone number, preserving explicit country code or applying default."""
    raw = str(value).strip()
    if not raw:
        raise ValueError("Empty mobile number")

    has_plus = raw.startswith("+")
    digits = "".join(ch for ch in raw if ch.isdigit())

    # Handle leading '00' international prefix
    if not has_plus and digits.startswith("00") and len(digits) > 10:
        digits = digits[2:]
        has_plus = True

    # Handle leading single '0' on 11-digit local Indian number (e.g. 09876543210)
    if not has_plus and len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]

    if has_plus:
        if len(digits) < 10 or len(digits) > 15:
            raise ValueError(f"Invalid mobile number: {value!r}")
        return f"+{digits}"

    if len(digits) == 10:
        return f"{default_country_code}{digits}"
    if 11 <= len(digits) <= 15:
        return f"+{digits}"

    raise ValueError(f"Invalid mobile number: {value!r}")


class CampaignBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    start_time: str = Field("09:00", pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field("19:00", pattern=r"^\d{2}:\d{2}$")
    calls_per_hour: int = Field(30, ge=1, le=600)
    max_attempts: int = Field(3, ge=1, le=10)
    retry_delay_minutes: int = Field(60, ge=1, le=10080)
    delay_between_calls_seconds: int = Field(10, ge=0, le=3600)
    ai_agent_script: Optional[str] = None


class CampaignCreate(CampaignBase):
    pass


class CampaignUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    status: Optional[CampaignStatus] = None
    start_time: Optional[str] = Field(None, pattern=r"^\d{2}:\d{2}$")
    end_time: Optional[str] = Field(None, pattern=r"^\d{2}:\d{2}$")
    calls_per_hour: Optional[int] = Field(None, ge=1, le=600)
    max_attempts: Optional[int] = Field(None, ge=1, le=10)
    retry_delay_minutes: Optional[int] = Field(None, ge=1, le=10080)
    delay_between_calls_seconds: Optional[int] = Field(None, ge=0, le=3600)
    ai_agent_script: Optional[str] = None


class Campaign(CampaignBase):
    id: UUID = Field(default_factory=uuid4)
    status: CampaignStatus = CampaignStatus.DRAFT
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    class Config:
        from_attributes = True


class LeadBase(BaseModel):
    name: str = Field(..., min_length=1, description="Lead's full name")
    mobile: str = Field(..., description="Lead's mobile number")
    email: Optional[str] = Field(None, description="Lead's email address")
    company: Optional[str] = Field(None, description="Lead's company name")
    city: Optional[str] = Field(None, description="Lead's city / location")
    service: Optional[str] = Field(None, description="Service the lead enquired about")
    budget: Optional[str] = Field(None, description="Lead's stated budget, e.g. ₹50,000")
    remarks: Optional[str] = Field(None, description="Initial remarks / notes from Excel")
    is_dnd: bool = Field(False, description="Opt-out / Do Not Disturb flag")

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = str(value).strip()
        if not cleaned:
            raise ValueError("Missing lead name")
        return cleaned

    @field_validator("mobile")
    @classmethod
    def normalize_mobile(cls, value: str) -> str:
        return normalize_phone_number(value)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        if not cleaned:
            return None
        if not _EMAIL_RE.match(cleaned):
            raise ValueError(f"Invalid email address: {value!r}")
        return cleaned.lower()


class LeadCreate(LeadBase):
    campaign_id: Optional[UUID] = None


class Lead(LeadBase):
    id: UUID = Field(default_factory=uuid4)
    campaign_id: Optional[UUID] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    call_status: CallStatus = CallStatus.NOT_CALLED
    attempt_count: int = 0
    next_call_at: Optional[datetime] = None
    sales_status: Optional[str] = None

    class Config:
        from_attributes = True


class ExcelInspectResponse(BaseModel):
    headers: list[str]
    suggested_mapping: dict[str, str]
    sample_rows: list[dict[str, str]]
    total_rows: int


class LeadUploadSummary(BaseModel):
    total_rows: int
    imported: int
    valid_numbers: int = 0
    invalid_numbers: int = 0
    duplicates: int = 0
    dnd_skipped: int = 0
    empty_rows: int = 0
    skipped: int
    errors: list[str] = Field(default_factory=list)
    leads: list[Lead] = Field(default_factory=list)


class AIPromptPreview(BaseModel):
    """The structured prompt handed to the AI calling agent for one lead."""

    lead_id: UUID
    system_prompt: str
    opening_line: str
    key_questions: list[str]
    context: dict


class CallResult(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    lead_id: UUID
    campaign_id: Optional[UUID] = None
    name: str
    mobile: str
    call_status: CallStatus = CallStatus.NOT_CALLED
    duration_seconds: int = 0
    interest: InterestLevel = InterestLevel.NONE
    score: Optional[int] = Field(None, ge=0, le=100)
    next_action: str = DEFAULT_NEXT_ACTION[CallStatus.NOT_CALLED]
    transcript: Optional[str] = None
    notes: Optional[str] = None
    attempt_number: int = 1
    call_date: Optional[str] = None
    call_time: Optional[str] = None
    ai_summary: Optional[str] = None
    requirement: Optional[str] = None
    extracted_budget: Optional[str] = None
    timeline: Optional[str] = None
    follow_up_at: Optional[datetime] = None
    appointment_at: Optional[datetime] = None
    sales_status: Optional[str] = None
    recording_ref: Optional[str] = None
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    class Config:
        from_attributes = True

    @property
    def duration_display(self) -> str:
        minutes, seconds = divmod(max(self.duration_seconds, 0), 60)
        return f"{minutes:02d}:{seconds:02d}"


class CallResultUpdate(BaseModel):
    """Payload the telephony/AI voice webhook posts back after a call ends."""

    call_status: CallStatus
    duration_seconds: int = 0
    transcript: Optional[str] = None
    notes: Optional[str] = None
    recording_ref: Optional[str] = None
    sales_status: Optional[str] = None


class SalesStatusUpdate(BaseModel):
    sales_status: str = Field(..., min_length=1, max_length=120)


class ScheduledFollowUp(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    lead_id: UUID
    campaign_id: Optional[UUID] = None
    lead_name: str
    mobile: str
    scheduled_for: datetime
    reason: str
    kind: str = "follow_up"  # "follow_up" | "retry"
    status: str = "pending"   # "pending" | "completed" | "cancelled"
    created_at: datetime = Field(default_factory=datetime.utcnow)


class QueueItem(BaseModel):
    lead_id: UUID
    campaign_id: Optional[UUID] = None
    name: str
    mobile: str
    service: Optional[str] = None
    queue_state: str
    call_status: CallStatus
    attempt_count: int
    max_attempts: int
    next_call_at: Optional[datetime] = None
    is_dnd: bool = False


class CampaignDashboardStats(BaseModel):
    total_leads: int
    valid_leads: int
    calls_completed: int
    connected: int
    no_answer: int
    failed: int
    hot_leads: int
    appointments: int
    converted: int
    dnd_count: int
    pending_queue: int
    scheduled_followups: int


class QueueRunResult(BaseModel):
    processed: int
    called_lead_ids: list[UUID] = Field(default_factory=list)
    skipped_reason: Optional[str] = None
