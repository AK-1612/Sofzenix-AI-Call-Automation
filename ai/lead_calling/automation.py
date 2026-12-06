"""
Calling Queue, Campaign Scheduler, Retry & Follow-up Automation, and Dashboard KPIs.
"""

from __future__ import annotations

from datetime import datetime, time
from typing import Optional
from uuid import UUID

from . import call_service, storage
from .schemas import (
    CallStatus,
    Campaign,
    CampaignDashboardStats,
    InterestLevel,
    Lead,
    QueueItem,
    QueueRunResult,
    RETRYABLE_STATUSES,
    TERMINAL_STATUSES,
)


def _parse_hhmm(value: str) -> time:
    parts = value.split(":")
    return time(hour=int(parts[0]), minute=int(parts[1]))


def is_within_calling_window(campaign: Optional[Campaign], now: Optional[datetime] = None) -> bool:
    if campaign is None:
        return True
    current = (now or datetime.utcnow()).time()
    start = _parse_hhmm(campaign.start_time)
    end = _parse_hhmm(campaign.end_time)
    if start <= end:
        return start <= current <= end
    return current >= start or current <= end


def _queue_state_for_lead(lead: Lead, max_attempts: int) -> str:
    if lead.is_dnd or lead.call_status == CallStatus.DND_SKIPPED:
        return "DND"
    if lead.call_status == CallStatus.CALLING:
        return "CALLING"
    if lead.call_status in TERMINAL_STATUSES:
        return "NO_RESPONSE" if lead.call_status == CallStatus.NO_RESPONSE else "COMPLETED"
    if lead.call_status == CallStatus.NOT_CALLED:
        return "READY"
    if lead.call_status in RETRYABLE_STATUSES:
        if (lead.attempt_count or 0) >= max_attempts:
            return "NO_RESPONSE"
        return "RETRY_SCHEDULED"
    if lead.call_status == CallStatus.FOLLOW_UP and lead.next_call_at is not None:
        return "FOLLOW_UP_SCHEDULED"
    return "COMPLETED"


def get_calling_queue(campaign_id: Optional[UUID] = None) -> list[QueueItem]:
    leads = storage.list_leads(campaign_id=campaign_id)
    campaigns = {c.id: c for c in storage.list_campaigns()}

    items: list[QueueItem] = []
    for lead in reversed(leads):  # FIFO import order for queue display
        camp = campaigns.get(lead.campaign_id) if lead.campaign_id else None
        max_attempts = camp.max_attempts if camp else 3
        items.append(
            QueueItem(
                lead_id=lead.id,
                campaign_id=lead.campaign_id,
                name=lead.name,
                mobile=lead.mobile,
                service=lead.service,
                queue_state=_queue_state_for_lead(lead, max_attempts),
                call_status=lead.call_status,
                attempt_count=lead.attempt_count or 0,
                max_attempts=max_attempts,
                next_call_at=lead.next_call_at,
                is_dnd=lead.is_dnd,
            )
        )
    return items


def run_queue_step(
    campaign_id: Optional[UUID] = None,
    batch_size: int = 5,
    ignore_window: bool = False,
    now: Optional[datetime] = None,
) -> QueueRunResult:
    """Process due follow-ups/retries and READY leads in the calling queue."""
    current_time = now or datetime.utcnow()
    campaign = storage.get_campaign(campaign_id) if campaign_id else None

    if campaign and not ignore_window and not is_within_calling_window(campaign, current_time):
        return QueueRunResult(
            processed=0,
            called_lead_ids=[],
            skipped_reason=f"Outside campaign calling window ({campaign.start_time}–{campaign.end_time}).",
        )

    effective_batch = batch_size
    if campaign:
        effective_batch = min(batch_size, max(1, campaign.calls_per_hour))

    leads = storage.list_leads(campaign_id=campaign_id)
    due_scheduled: list[Lead] = []
    ready_fresh: list[Lead] = []

    for lead in reversed(leads):
        if lead.is_dnd or lead.call_status == CallStatus.DND_SKIPPED:
            continue
        if lead.call_status in TERMINAL_STATUSES or lead.call_status == CallStatus.CALLING:
            continue

        if lead.call_status == CallStatus.NOT_CALLED:
            ready_fresh.append(lead)
        elif (
            lead.call_status in RETRYABLE_STATUSES or lead.call_status == CallStatus.FOLLOW_UP
        ) and lead.next_call_at is not None and lead.next_call_at <= current_time:
            due_scheduled.append(lead)

    candidates = (due_scheduled + ready_fresh)[:effective_batch]
    called_ids: list[UUID] = []

    for lead in candidates:
        try:
            call_service.start_call(lead.id)
            called_ids.append(lead.id)
        except call_service.LeadDNDError:
            continue

    return QueueRunResult(processed=len(called_ids), called_lead_ids=called_ids)


def get_dashboard_stats(campaign_id: Optional[UUID] = None) -> CampaignDashboardStats:
    leads = storage.list_leads(campaign_id=campaign_id)
    results = storage.list_call_results(campaign_id=campaign_id)
    followups = storage.list_followups(status="pending", campaign_id=campaign_id)

    total_leads = len(leads)
    dnd_count = sum(1 for l in leads if l.is_dnd or l.call_status == CallStatus.DND_SKIPPED)
    valid_leads = total_leads - dnd_count

    calls_completed = sum(
        1
        for r in results
        if r.attempt_number >= 1 and r.call_status not in (CallStatus.NOT_CALLED, CallStatus.CALLING)
    )
    connected = sum(
        1
        for r in results
        if r.call_status
        in (
            CallStatus.CONNECTED,
            CallStatus.INTERESTED,
            CallStatus.NOT_INTERESTED,
            CallStatus.FOLLOW_UP,
            CallStatus.APPOINTMENT,
            CallStatus.CONVERTED,
        )
    )
    no_answer = sum(
        1 for r in results if r.call_status in (CallStatus.NO_ANSWER, CallStatus.BUSY, CallStatus.NO_RESPONSE)
    )
    failed = sum(1 for r in results if r.call_status == CallStatus.FAILED)
    hot_leads = sum(
        1
        for r in results
        if r.interest == InterestLevel.HIGH or (r.score is not None and r.score >= 75)
    )
    appointments = sum(1 for r in results if r.call_status == CallStatus.APPOINTMENT)
    converted = sum(1 for r in results if r.call_status == CallStatus.CONVERTED)

    pending_queue = sum(
        1
        for l in leads
        if not l.is_dnd
        and l.call_status not in TERMINAL_STATUSES
        and l.call_status in (CallStatus.NOT_CALLED, CallStatus.NO_ANSWER, CallStatus.BUSY, CallStatus.FAILED, CallStatus.FOLLOW_UP)
    )

    return CampaignDashboardStats(
        total_leads=total_leads,
        valid_leads=valid_leads,
        calls_completed=calls_completed,
        connected=connected,
        no_answer=no_answer,
        failed=failed,
        hot_leads=hot_leads,
        appointments=appointments,
        converted=converted,
        dnd_count=dnd_count,
        pending_queue=pending_queue,
        scheduled_followups=len(followups),
    )
