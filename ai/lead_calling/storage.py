"""
Persistence layer for AI Call Automation from Excel.

Uses SQLite by default (zero external dependencies, works out of the box for local
dev, tests, and demos). In production, point DATABASE_URL at Postgres and swap
this module against `database/schema/V2__create_lead_calling_schema.sql` and V3.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Iterator, Optional
from uuid import UUID

from .schemas import (
    CallResult,
    CallStatus,
    Campaign,
    CampaignStatus,
    DEFAULT_NEXT_ACTION,
    InterestLevel,
    Lead,
    ScheduledFollowUp,
)

DB_PATH = os.getenv("LEAD_CALLING_DB_PATH", "lead_calling.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS campaigns (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Draft',
    start_time TEXT NOT NULL DEFAULT '09:00',
    end_time TEXT NOT NULL DEFAULT '19:00',
    calls_per_hour INTEGER NOT NULL DEFAULT 30,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    retry_delay_minutes INTEGER NOT NULL DEFAULT 60,
    delay_between_calls_seconds INTEGER NOT NULL DEFAULT 10,
    ai_agent_script TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS leads (
    id TEXT PRIMARY KEY,
    campaign_id TEXT,
    name TEXT NOT NULL,
    mobile TEXT NOT NULL,
    email TEXT,
    company TEXT,
    city TEXT,
    service TEXT,
    budget TEXT,
    remarks TEXT,
    is_dnd INTEGER NOT NULL DEFAULT 0,
    call_status TEXT NOT NULL DEFAULT 'Not Called',
    attempt_count INTEGER NOT NULL DEFAULT 0,
    next_call_at TEXT,
    sales_status TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS call_results (
    id TEXT PRIMARY KEY,
    lead_id TEXT NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    campaign_id TEXT,
    name TEXT NOT NULL,
    mobile TEXT NOT NULL,
    call_status TEXT NOT NULL DEFAULT 'Not Called',
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    interest TEXT NOT NULL DEFAULT '—',
    score INTEGER,
    next_action TEXT NOT NULL,
    transcript TEXT,
    notes TEXT,
    attempt_number INTEGER NOT NULL DEFAULT 1,
    call_date TEXT,
    call_time TEXT,
    ai_summary TEXT,
    requirement TEXT,
    extracted_budget TEXT,
    timeline TEXT,
    follow_up_at TEXT,
    appointment_at TEXT,
    sales_status TEXT,
    recording_ref TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scheduled_followups (
    id TEXT PRIMARY KEY,
    lead_id TEXT NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    campaign_id TEXT,
    lead_name TEXT NOT NULL,
    mobile TEXT NOT NULL,
    scheduled_for TEXT NOT NULL,
    reason TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'follow_up',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dnd_registry (
    mobile TEXT PRIMARY KEY,
    reason TEXT,
    created_at TEXT NOT NULL
);
"""

_LEAD_MIGRATIONS = [
    ("campaign_id", "TEXT"),
    ("email", "TEXT"),
    ("company", "TEXT"),
    ("remarks", "TEXT"),
    ("is_dnd", "INTEGER NOT NULL DEFAULT 0"),
    ("attempt_count", "INTEGER NOT NULL DEFAULT 0"),
    ("next_call_at", "TEXT"),
    ("sales_status", "TEXT"),
]

_CALL_RESULT_MIGRATIONS = [
    ("campaign_id", "TEXT"),
    ("attempt_number", "INTEGER NOT NULL DEFAULT 1"),
    ("call_date", "TEXT"),
    ("call_time", "TEXT"),
    ("ai_summary", "TEXT"),
    ("requirement", "TEXT"),
    ("extracted_budget", "TEXT"),
    ("timeline", "TEXT"),
    ("follow_up_at", "TEXT"),
    ("appointment_at", "TEXT"),
    ("sales_status", "TEXT"),
    ("recording_ref", "TEXT"),
]


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        yield conn
        conn.commit()
    finally:
        conn.close()


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: list[tuple[str, str]]) -> None:
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for col_name, col_def in columns:
        if col_name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")


def init_db() -> None:
    with _connect() as conn:
        conn.executescript(_SCHEMA)
        _ensure_columns(conn, "leads", _LEAD_MIGRATIONS)
        _ensure_columns(conn, "call_results", _CALL_RESULT_MIGRATIONS)


# ---------------------------------------------------------------------------
# Campaigns
# ---------------------------------------------------------------------------

def _row_to_campaign(row: sqlite3.Row) -> Campaign:
    return Campaign(
        id=row["id"],
        name=row["name"],
        status=CampaignStatus(row["status"]),
        start_time=row["start_time"],
        end_time=row["end_time"],
        calls_per_hour=row["calls_per_hour"],
        max_attempts=row["max_attempts"],
        retry_delay_minutes=row["retry_delay_minutes"],
        delay_between_calls_seconds=row["delay_between_calls_seconds"],
        ai_agent_script=row["ai_agent_script"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


def save_campaign(campaign: Campaign) -> Campaign:
    campaign.updated_at = datetime.utcnow()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO campaigns (
                id, name, status, start_time, end_time, calls_per_hour,
                max_attempts, retry_delay_minutes, delay_between_calls_seconds,
                ai_agent_script, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                status=excluded.status,
                start_time=excluded.start_time,
                end_time=excluded.end_time,
                calls_per_hour=excluded.calls_per_hour,
                max_attempts=excluded.max_attempts,
                retry_delay_minutes=excluded.retry_delay_minutes,
                delay_between_calls_seconds=excluded.delay_between_calls_seconds,
                ai_agent_script=excluded.ai_agent_script,
                updated_at=excluded.updated_at
            """,
            (
                str(campaign.id),
                campaign.name,
                campaign.status.value,
                campaign.start_time,
                campaign.end_time,
                campaign.calls_per_hour,
                campaign.max_attempts,
                campaign.retry_delay_minutes,
                campaign.delay_between_calls_seconds,
                campaign.ai_agent_script,
                campaign.created_at.isoformat(),
                campaign.updated_at.isoformat(),
            ),
        )
    return campaign


def get_campaign(campaign_id: UUID) -> Campaign | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (str(campaign_id),)).fetchone()
    return _row_to_campaign(row) if row else None


def list_campaigns() -> list[Campaign]:
    with _connect() as conn:
        rows = conn.execute("SELECT * FROM campaigns ORDER BY created_at DESC").fetchall()
    return [_row_to_campaign(r) for r in rows]


# ---------------------------------------------------------------------------
# DND Registry
# ---------------------------------------------------------------------------

def add_dnd(mobile: str, reason: str = "User opted out") -> None:
    with _connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO dnd_registry (mobile, reason, created_at) VALUES (?, ?, ?)",
            (mobile, reason, datetime.utcnow().isoformat()),
        )
        conn.execute(
            "UPDATE leads SET is_dnd = 1, call_status = ? WHERE mobile = ? AND call_status IN (?, ?, ?, ?)",
            (
                CallStatus.DND_SKIPPED.value,
                mobile,
                CallStatus.NOT_CALLED.value,
                CallStatus.NO_ANSWER.value,
                CallStatus.BUSY.value,
                CallStatus.FAILED.value,
            ),
        )


def is_dnd_mobile(mobile: str) -> bool:
    with _connect() as conn:
        row = conn.execute("SELECT 1 FROM dnd_registry WHERE mobile = ?", (mobile,)).fetchone()
    return row is not None


def list_dnd_mobiles() -> set[str]:
    with _connect() as conn:
        rows = conn.execute("SELECT mobile FROM dnd_registry").fetchall()
    return {r["mobile"] for r in rows}


# ---------------------------------------------------------------------------
# Leads
# ---------------------------------------------------------------------------

def _row_to_lead(r: sqlite3.Row) -> Lead:
    return Lead(
        id=r["id"],
        campaign_id=r["campaign_id"],
        name=r["name"],
        mobile=r["mobile"],
        email=r["email"],
        company=r["company"],
        city=r["city"],
        service=r["service"],
        budget=r["budget"],
        remarks=r["remarks"],
        is_dnd=bool(r["is_dnd"]),
        call_status=CallStatus(r["call_status"]),
        attempt_count=r["attempt_count"] or 0,
        next_call_at=datetime.fromisoformat(r["next_call_at"]) if r["next_call_at"] else None,
        sales_status=r["sales_status"],
        created_at=datetime.fromisoformat(r["created_at"]),
    )


def save_lead(lead: Lead) -> None:
    with _connect() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO leads (
                id, campaign_id, name, mobile, email, company, city, service,
                budget, remarks, is_dnd, call_status, attempt_count,
                next_call_at, sales_status, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(lead.id),
                str(lead.campaign_id) if lead.campaign_id else None,
                lead.name,
                lead.mobile,
                lead.email,
                lead.company,
                lead.city,
                lead.service,
                lead.budget,
                lead.remarks,
                1 if lead.is_dnd else 0,
                lead.call_status.value,
                lead.attempt_count,
                lead.next_call_at.isoformat() if lead.next_call_at else None,
                lead.sales_status,
                lead.created_at.isoformat(),
            ),
        )
        initial_status = CallStatus.DND_SKIPPED if lead.is_dnd else CallStatus.NOT_CALLED
        conn.execute(
            """
            INSERT OR IGNORE INTO call_results
                (id, lead_id, campaign_id, name, mobile, call_status, duration_seconds,
                 interest, score, next_action, attempt_number, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, NULL, ?, 0, ?)
            """,
            (
                str(lead.id),
                str(lead.id),
                str(lead.campaign_id) if lead.campaign_id else None,
                lead.name,
                lead.mobile,
                initial_status.value,
                InterestLevel.NONE.value,
                DEFAULT_NEXT_ACTION[initial_status],
                datetime.utcnow().isoformat(),
            ),
        )


def get_lead(lead_id: UUID) -> Lead | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM leads WHERE id = ?", (str(lead_id),)).fetchone()
    return _row_to_lead(row) if row else None


def list_leads(campaign_id: Optional[UUID] = None) -> list[Lead]:
    with _connect() as conn:
        if campaign_id:
            rows = conn.execute(
                "SELECT * FROM leads WHERE campaign_id = ? ORDER BY created_at DESC",
                (str(campaign_id),),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM leads ORDER BY created_at DESC").fetchall()
    return [_row_to_lead(r) for r in rows]


def existing_mobiles_in_scope(campaign_id: Optional[UUID] = None) -> set[str]:
    with _connect() as conn:
        if campaign_id:
            rows = conn.execute(
                "SELECT mobile FROM leads WHERE campaign_id = ?",
                (str(campaign_id),),
            ).fetchall()
        else:
            rows = conn.execute("SELECT mobile FROM leads").fetchall()
    return {r["mobile"] for r in rows}


def update_lead_scheduling(
    lead_id: UUID,
    *,
    attempt_count: Optional[int] = None,
    next_call_at: Optional[datetime] = None,
    clear_next_call: bool = False,
    is_dnd: Optional[bool] = None,
    sales_status: Optional[str] = None,
    call_status: Optional[CallStatus] = None,
) -> None:
    updates: list[str] = []
    params: list[object] = []

    if attempt_count is not None:
        updates.append("attempt_count = ?")
        params.append(attempt_count)
    if clear_next_call:
        updates.append("next_call_at = NULL")
    elif next_call_at is not None:
        updates.append("next_call_at = ?")
        params.append(next_call_at.isoformat())
    if is_dnd is not None:
        updates.append("is_dnd = ?")
        params.append(1 if is_dnd else 0)
    if sales_status is not None:
        updates.append("sales_status = ?")
        params.append(sales_status)
    if call_status is not None:
        updates.append("call_status = ?")
        params.append(call_status.value)

    if not updates:
        return

    params.append(str(lead_id))
    with _connect() as conn:
        conn.execute(f"UPDATE leads SET {', '.join(updates)} WHERE id = ?", params)


# ---------------------------------------------------------------------------
# Call Results
# ---------------------------------------------------------------------------

def _row_to_result(row: sqlite3.Row) -> CallResult:
    return CallResult(
        id=row["id"],
        lead_id=row["lead_id"],
        campaign_id=row["campaign_id"],
        name=row["name"],
        mobile=row["mobile"],
        call_status=CallStatus(row["call_status"]),
        duration_seconds=row["duration_seconds"],
        interest=InterestLevel(row["interest"]),
        score=row["score"],
        next_action=row["next_action"],
        transcript=row["transcript"],
        notes=row["notes"],
        attempt_number=row["attempt_number"] if row["attempt_number"] is not None else 1,
        call_date=row["call_date"],
        call_time=row["call_time"],
        ai_summary=row["ai_summary"],
        requirement=row["requirement"],
        extracted_budget=row["extracted_budget"],
        timeline=row["timeline"],
        follow_up_at=datetime.fromisoformat(row["follow_up_at"]) if row["follow_up_at"] else None,
        appointment_at=datetime.fromisoformat(row["appointment_at"]) if row["appointment_at"] else None,
        sales_status=row["sales_status"],
        recording_ref=row["recording_ref"],
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


def upsert_call_result(result: CallResult) -> None:
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO call_results (
                id, lead_id, campaign_id, name, mobile, call_status, duration_seconds,
                interest, score, next_action, transcript, notes, attempt_number,
                call_date, call_time, ai_summary, requirement, extracted_budget,
                timeline, follow_up_at, appointment_at, sales_status, recording_ref, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                campaign_id=excluded.campaign_id,
                call_status=excluded.call_status,
                duration_seconds=excluded.duration_seconds,
                interest=excluded.interest,
                score=excluded.score,
                next_action=excluded.next_action,
                transcript=excluded.transcript,
                notes=excluded.notes,
                attempt_number=excluded.attempt_number,
                call_date=excluded.call_date,
                call_time=excluded.call_time,
                ai_summary=excluded.ai_summary,
                requirement=excluded.requirement,
                extracted_budget=excluded.extracted_budget,
                timeline=excluded.timeline,
                follow_up_at=excluded.follow_up_at,
                appointment_at=excluded.appointment_at,
                sales_status=COALESCE(excluded.sales_status, call_results.sales_status),
                recording_ref=excluded.recording_ref,
                updated_at=excluded.updated_at
            """,
            (
                str(result.id),
                str(result.lead_id),
                str(result.campaign_id) if result.campaign_id else None,
                result.name,
                result.mobile,
                result.call_status.value,
                result.duration_seconds,
                result.interest.value,
                result.score,
                result.next_action,
                result.transcript,
                result.notes,
                result.attempt_number,
                result.call_date,
                result.call_time,
                result.ai_summary,
                result.requirement,
                result.extracted_budget,
                result.timeline,
                result.follow_up_at.isoformat() if result.follow_up_at else None,
                result.appointment_at.isoformat() if result.appointment_at else None,
                result.sales_status,
                result.recording_ref,
                result.updated_at.isoformat(),
            ),
        )
        conn.execute(
            "UPDATE leads SET call_status = ? WHERE id = ?",
            (result.call_status.value, str(result.lead_id)),
        )


def get_call_result(lead_id: UUID) -> CallResult | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM call_results WHERE lead_id = ?", (str(lead_id),)).fetchone()
    return _row_to_result(row) if row else None


def list_call_results(
    status: Optional[CallStatus] = None,
    campaign_id: Optional[UUID] = None,
) -> list[CallResult]:
    clauses: list[str] = []
    params: list[object] = []

    if status:
        clauses.append("call_status = ?")
        params.append(status.value)
    if campaign_id:
        clauses.append("campaign_id = ?")
        params.append(str(campaign_id))

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM call_results {where} ORDER BY updated_at DESC",
            params,
        ).fetchall()
    return [_row_to_result(r) for r in rows]


# ---------------------------------------------------------------------------
# Scheduled Follow-Ups & Retries
# ---------------------------------------------------------------------------

def _row_to_followup(r: sqlite3.Row) -> ScheduledFollowUp:
    return ScheduledFollowUp(
        id=r["id"],
        lead_id=r["lead_id"],
        campaign_id=r["campaign_id"],
        lead_name=r["lead_name"],
        mobile=r["mobile"],
        scheduled_for=datetime.fromisoformat(r["scheduled_for"]),
        reason=r["reason"],
        kind=r["kind"],
        status=r["status"],
        created_at=datetime.fromisoformat(r["created_at"]),
    )


def save_followup(followup: ScheduledFollowUp) -> ScheduledFollowUp:
    with _connect() as conn:
        # Cancel any older pending followups for the same lead so we don't double-schedule
        conn.execute(
            "UPDATE scheduled_followups SET status = 'cancelled' WHERE lead_id = ? AND status = 'pending'",
            (str(followup.lead_id),),
        )
        conn.execute(
            """
            INSERT INTO scheduled_followups
                (id, lead_id, campaign_id, lead_name, mobile, scheduled_for, reason, kind, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(followup.id),
                str(followup.lead_id),
                str(followup.campaign_id) if followup.campaign_id else None,
                followup.lead_name,
                followup.mobile,
                followup.scheduled_for.isoformat(),
                followup.reason,
                followup.kind,
                followup.status,
                followup.created_at.isoformat(),
            ),
        )
    return followup


def list_followups(
    status: Optional[str] = None,
    campaign_id: Optional[UUID] = None,
) -> list[ScheduledFollowUp]:
    clauses: list[str] = []
    params: list[object] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if campaign_id:
        clauses.append("campaign_id = ?")
        params.append(str(campaign_id))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM scheduled_followups {where} ORDER BY scheduled_for ASC",
            params,
        ).fetchall()
    return [_row_to_followup(r) for r in rows]


def mark_followups_completed(lead_id: UUID) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE scheduled_followups SET status = 'completed' WHERE lead_id = ? AND status = 'pending'",
            (str(lead_id),),
        )
