"""
Call orchestration: starts an AI-driven call for a lead using the prompt
built in prompt_generator.py, and processes the outcome into the
automatically-saved call result, AI call summary, DND enforcement,
no-answer retry scheduling, and automatic follow-up creation.
"""

from __future__ import annotations

import os
import random
from datetime import datetime, timedelta
from typing import Optional
from uuid import UUID

from . import storage
from .ai_client import analyze_call
from .prompt_generator import build_prompt
from .schemas import (
    AIPromptPreview,
    CallResult,
    CallResultUpdate,
    CallStatus,
    DEFAULT_NEXT_ACTION,
    InterestLevel,
    RETRYABLE_STATUSES,
    ScheduledFollowUp,
)

TELEPHONY_PROVIDER = os.getenv("TELEPHONY_PROVIDER", "MOCK").upper()


class LeadNotFoundError(Exception):
    pass


class LeadDNDError(Exception):
    pass


def get_prompt_for_lead(lead_id: UUID) -> AIPromptPreview:
    lead = storage.get_lead(lead_id)
    if not lead:
        raise LeadNotFoundError(str(lead_id))
    campaign = storage.get_campaign(lead.campaign_id) if lead.campaign_id else None
    return build_prompt(lead, campaign=campaign)


def _mark_calling(lead_id: UUID, lead_name: str, lead_mobile: str, campaign_id: Optional[UUID], attempt_number: int) -> None:
    result = storage.get_call_result(lead_id) or CallResult(
        lead_id=lead_id, campaign_id=campaign_id, name=lead_name, mobile=lead_mobile
    )
    result.call_status = CallStatus.CALLING
    result.attempt_number = attempt_number
    result.next_action = DEFAULT_NEXT_ACTION[CallStatus.CALLING]
    result.updated_at = datetime.utcnow()
    storage.upsert_call_result(result)


def _dial_out(lead_id: UUID, prompt: AIPromptPreview, service_name: Optional[str] = None) -> None:
    """Place the outbound call. Swap this body for a real provider SDK call."""

    if TELEPHONY_PROVIDER == "MOCK":
        outcome = random.choices(
            [CallStatus.CONNECTED, CallStatus.NO_ANSWER, CallStatus.BUSY, CallStatus.FAILED],
            weights=[0.7, 0.15, 0.1, 0.05],
        )[0]

        if outcome != CallStatus.CONNECTED:
            complete_call(
                lead_id,
                CallResultUpdate(call_status=outcome, duration_seconds=0, transcript=None),
            )
            return

        duration = random.randint(45, 260)
        svc = service_name or "website development"
        sample_replies = [
            f"Yes I'm definitely interested! Looking for a corporate {svc} with admin panel. Budget is ₹45,000 - ₹60,000, timeline within 15 days. Can we schedule an appointment?",
            "I am interested, please call me tomorrow at 11 AM to discuss the proposal.",
            "Sounds good, send me the details and pricing. My budget is around ₹30,000.",
            "Not interested right now, maybe next month.",
            "Not interested, please remove my number from your list.",
        ]
        transcript = (
            f"AI: {prompt.opening_line}\n"
            f"Lead: {random.choice(sample_replies)}"
        )
        complete_call(
            lead_id,
            CallResultUpdate(
                call_status=CallStatus.CONNECTED,
                duration_seconds=duration,
                transcript=transcript,
                recording_ref=f"rec://{lead_id}/attempt.wav",
            ),
        )
        return

    raise NotImplementedError(f"Telephony provider '{TELEPHONY_PROVIDER}' is not wired up yet.")


def start_call(lead_id: UUID) -> CallResult:
    lead = storage.get_lead(lead_id)
    if not lead:
        raise LeadNotFoundError(str(lead_id))

    if lead.is_dnd or storage.is_dnd_mobile(lead.mobile):
        storage.update_lead_scheduling(
            lead_id,
            is_dnd=True,
            clear_next_call=True,
            call_status=CallStatus.DND_SKIPPED,
        )
        raise LeadDNDError(f"Lead {lead.name} ({lead.mobile}) is on DND / opted out and cannot be called.")

    campaign = storage.get_campaign(lead.campaign_id) if lead.campaign_id else None
    new_attempt = (lead.attempt_count or 0) + 1
    storage.update_lead_scheduling(lead_id, attempt_count=new_attempt, clear_next_call=True)

    prompt = build_prompt(lead, campaign=campaign)
    _mark_calling(lead_id, lead.name, lead.mobile, lead.campaign_id, new_attempt)
    _dial_out(lead_id, prompt, service_name=lead.service)
    return storage.get_call_result(lead_id)  # type: ignore[return-value]


def complete_call(lead_id: UUID, update: CallResultUpdate) -> CallResult:
    """Process call completion: AI summary, scoring, DND opt-out, retry & follow-up scheduling."""

    lead = storage.get_lead(lead_id)
    if not lead:
        raise LeadNotFoundError(str(lead_id))

    campaign = storage.get_campaign(lead.campaign_id) if lead.campaign_id else None
    max_attempts = campaign.max_attempts if campaign else 3
    retry_delay_minutes = campaign.retry_delay_minutes if campaign else 60
    attempt_num = max(lead.attempt_count or 1, 1)

    now = datetime.utcnow()
    result = storage.get_call_result(lead_id) or CallResult(
        lead_id=lead_id,
        campaign_id=lead.campaign_id,
        name=lead.name,
        mobile=lead.mobile,
    )

    result.campaign_id = lead.campaign_id
    result.attempt_number = attempt_num
    result.call_date = now.strftime("%Y-%m-%d")
    result.call_time = now.strftime("%H:%M:%S")
    result.call_status = update.call_status
    result.duration_seconds = update.duration_seconds
    result.transcript = update.transcript
    result.notes = update.notes
    if update.recording_ref:
        result.recording_ref = update.recording_ref
    elif update.call_status == CallStatus.CONNECTED and not result.recording_ref:
        result.recording_ref = f"rec://{lead_id}/attempt-{attempt_num}.wav"
    if update.sales_status:
        result.sales_status = update.sales_status
    result.updated_at = now

    storage.mark_followups_completed(lead_id)

    if update.call_status == CallStatus.CONNECTED and update.transcript:
        analysis = analyze_call(update.transcript, update.duration_seconds, lead=lead)
        result.interest = analysis.interest
        result.score = analysis.score
        result.call_status = analysis.suggested_status
        result.next_action = analysis.next_action
        result.ai_summary = analysis.ai_summary
        result.requirement = analysis.requirement
        result.extracted_budget = analysis.extracted_budget
        result.timeline = analysis.timeline
        result.follow_up_at = analysis.follow_up_at
        result.appointment_at = analysis.appointment_at

        if analysis.opted_out:
            storage.add_dnd(lead.mobile, reason="Opted out during AI call")
            storage.update_lead_scheduling(lead_id, is_dnd=True, clear_next_call=True)
        elif analysis.follow_up_at:
            storage.update_lead_scheduling(lead_id, next_call_at=analysis.follow_up_at)
            storage.save_followup(
                ScheduledFollowUp(
                    lead_id=lead_id,
                    campaign_id=lead.campaign_id,
                    lead_name=lead.name,
                    mobile=lead.mobile,
                    scheduled_for=analysis.follow_up_at,
                    reason=analysis.ai_summary,
                    kind="follow_up",
                )
            )
        else:
            storage.update_lead_scheduling(lead_id, clear_next_call=True)

    elif update.call_status in RETRYABLE_STATUSES:
        result.interest = InterestLevel.NONE
        result.score = None
        if attempt_num >= max_attempts:
            result.call_status = CallStatus.NO_RESPONSE
            result.next_action = DEFAULT_NEXT_ACTION[CallStatus.NO_RESPONSE]
            result.ai_summary = (
                f"Completed {attempt_num}/{max_attempts} call attempts ({update.call_status.value}). "
                "Marked as Calling Completed – No Response."
            )
            storage.update_lead_scheduling(lead_id, clear_next_call=True)
        else:
            retry_at = now + timedelta(minutes=retry_delay_minutes)
            result.next_action = f"Retry #{attempt_num + 1} at {retry_at.strftime('%H:%M')}"
            result.ai_summary = (
                f"Attempt {attempt_num}/{max_attempts} ended with {update.call_status.value}. "
                f"Next retry scheduled for {retry_at.strftime('%Y-%m-%d %H:%M')}."
            )
            storage.update_lead_scheduling(lead_id, next_call_at=retry_at)
            storage.save_followup(
                ScheduledFollowUp(
                    lead_id=lead_id,
                    campaign_id=lead.campaign_id,
                    lead_name=lead.name,
                    mobile=lead.mobile,
                    scheduled_for=retry_at,
                    reason=f"Auto-retry after {update.call_status.value} (attempt {attempt_num}/{max_attempts})",
                    kind="retry",
                )
            )
    else:
        result.interest = InterestLevel.NONE
        result.score = None
        result.next_action = DEFAULT_NEXT_ACTION.get(update.call_status, "Review")
        storage.update_lead_scheduling(lead_id, clear_next_call=True)

    storage.upsert_call_result(result)
    return result
