"""
End-to-end test suite for AI Call Automation from Excel.
"""

from __future__ import annotations

import io
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

# Make `ai/` importable as root for `lead_calling` and `main`
AI_DIR = Path(__file__).resolve().parents[1] / "ai"
if str(AI_DIR) not in sys.path:
    sys.path.insert(0, str(AI_DIR))


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_lead_calling.db"
    monkeypatch.setenv("LEAD_CALLING_DB_PATH", str(db_file))
    from lead_calling import storage

    storage.DB_PATH = str(db_file)
    storage.init_db()
    yield


def _build_xlsx(rows: list[list[object]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_excel_inspect_and_custom_mapping_with_validation():
    from lead_calling.excel_parser import inspect_excel, parse_leads_excel

    xlsx = _build_xlsx(
        [
            ["Full Name", "Phone Number", "Email", "Company", "City", "Service", "Budget", "Remarks", "DND"],
            ["Rahul", "9876543210", "rahul@email.com", "ABC Pvt Ltd", "Vijayawada", "Website", "₹50K", "Interested", "No"],
            ["Priya", "+91 98765 43211", "priya@email.com", "XYZ Ltd", "Hyderabad", "SEO", "₹30K", "New lead", ""],
            ["Dup Rahul", "09876543210", "dup@email.com", "", "", "Website", "", "", ""],
            [None, None, None, None, None, None, None, None, None],
            ["Bad Mobile", "12345", "bad@email.com", "", "", "SEO", "", "", ""],
            ["Bad Email", "9876543212", "not-an-email", "", "", "SEO", "", "", ""],
            ["DND Lead", "9876543213", "dnd@email.com", "", "", "SEO", "", "", "Yes"],
        ]
    )

    inspected = inspect_excel(xlsx, "leads.xlsx")
    assert inspected.total_rows == 7
    assert inspected.suggested_mapping["Full Name"] == "name"
    assert inspected.suggested_mapping["Phone Number"] == "mobile"

    summary = parse_leads_excel(xlsx, "leads.xlsx", column_mapping=inspected.suggested_mapping)
    assert summary.total_rows == 7
    assert summary.empty_rows == 1
    assert summary.valid_numbers == 5
    assert summary.invalid_numbers == 1
    assert summary.duplicates == 1
    assert summary.dnd_skipped == 1
    assert summary.imported == 3  # Rahul, Priya, DND Lead (Bad Email fails Pydantic email check)
    assert summary.leads[0].mobile == "+919876543210"
    assert summary.leads[2].is_dnd is True


def test_prompt_generation_includes_excel_and_campaign_context():
    from lead_calling.prompt_generator import build_prompt
    from lead_calling.schemas import Campaign, Lead

    lead = Lead(
        name="Rahul",
        mobile="9876543210",
        company="ABC Pvt Ltd",
        city="Vijayawada",
        service="Website Development",
        budget="₹50,000",
        remarks="Requested callback",
    )
    campaign = Campaign(name="Aug Campaign", ai_agent_script="Offer 10% launch discount.")
    prompt = build_prompt(lead, campaign=campaign)

    assert "Rahul" in prompt.opening_line
    assert "Website Development" in prompt.opening_line
    assert "ABC Pvt Ltd" in prompt.system_prompt
    assert "₹50,000" in prompt.system_prompt
    assert "Offer 10% launch discount." in prompt.system_prompt
    assert len(prompt.key_questions) >= 3


def test_ai_summary_and_followup_extraction():
    from lead_calling.ai_client import analyze_call
    from lead_calling.schemas import CallStatus, InterestLevel, Lead

    lead = Lead(name="Rahul", mobile="9876543210", service="Website Development")
    analysis = analyze_call(
        "Lead: Yes I'm interested, looking for a corporate website with admin panel. "
        "Budget is ₹40,000 - ₹60,000, timeline within 15 days. Can we schedule an appointment?",
        duration_seconds=261,
        lead=lead,
    )
    assert analysis.interest == InterestLevel.HIGH
    assert analysis.score >= 85
    assert analysis.suggested_status == CallStatus.APPOINTMENT
    assert analysis.extracted_budget is not None
    assert "15 days" in (analysis.timeline or "").lower()
    assert "corporate website" in (analysis.requirement or "").lower()

    fu = analyze_call("Lead: Call me tomorrow at 11 AM.", duration_seconds=40, lead=lead)
    assert fu.suggested_status == CallStatus.FOLLOW_UP
    assert fu.follow_up_at is not None
    assert fu.follow_up_at.hour == 11


def test_no_answer_retry_and_max_attempts_no_response():
    from lead_calling import call_service, storage
    from lead_calling.schemas import CallResultUpdate, CallStatus, Campaign, Lead

    campaign = storage.save_campaign(
        Campaign(name="Retry Test", max_attempts=2, retry_delay_minutes=30)
    )
    lead = Lead(name="Priya", mobile="9876543211", campaign_id=campaign.id)
    storage.save_lead(lead)

    # Attempt 1 -> No Answer -> schedules retry
    storage.update_lead_scheduling(lead.id, attempt_count=1)
    res1 = call_service.complete_call(lead.id, CallResultUpdate(call_status=CallStatus.NO_ANSWER))
    assert res1.call_status == CallStatus.NO_ANSWER
    assert len(storage.list_followups(status="pending")) == 1

    # Attempt 2 (reaches max_attempts=2) -> Calling Completed – No Response
    storage.update_lead_scheduling(lead.id, attempt_count=2)
    res2 = call_service.complete_call(lead.id, CallResultUpdate(call_status=CallStatus.NO_ANSWER))
    assert res2.call_status == CallStatus.NO_RESPONSE
    assert len(storage.list_followups(status="pending")) == 0


def test_dnd_prevents_calling_and_opt_out_adds_dnd():
    from lead_calling import call_service, storage
    from lead_calling.call_service import LeadDNDError
    from lead_calling.schemas import CallResultUpdate, CallStatus, Lead

    lead = Lead(name="Arjun", mobile="9876543212")
    storage.save_lead(lead)

    res = call_service.complete_call(
        lead.id,
        CallResultUpdate(
            call_status=CallStatus.CONNECTED,
            duration_seconds=25,
            transcript="Lead: Please remove my number and stop calling.",
        ),
    )
    assert res.call_status == CallStatus.DND_SKIPPED
    assert storage.is_dnd_mobile(lead.mobile)

    with pytest.raises(LeadDNDError):
        call_service.start_call(lead.id)


def test_fastapi_endpoints_and_excel_export():
    from fastapi.testclient import TestClient
    from main import app

    client = TestClient(app)

    # Create campaign
    camp_resp = client.post(
        "/api/v1/leads/campaigns",
        json={"name": "Q3 Leads", "start_time": "00:00", "end_time": "23:59", "max_attempts": 3},
    )
    assert camp_resp.status_code == 200
    campaign_id = camp_resp.json()["id"]

    # Upload Excel
    xlsx = _build_xlsx(
        [
            ["Name", "Mobile", "Service", "Budget", "City"],
            ["Rahul", "9876543210", "Website", "₹50K", "Vijayawada"],
            ["Kiran", "9876543219", "SEO", "₹30K", "Hyderabad"],
        ]
    )
    up_resp = client.post(
        "/api/v1/leads/upload",
        data={"campaign_id": campaign_id},
        files={"file": ("leads.xlsx", xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert up_resp.status_code == 200
    assert up_resp.json()["imported"] == 2

    # Run queue
    q_resp = client.post(f"/api/v1/leads/queue/run?campaign_id={campaign_id}&batch_size=5&ignore_window=true")
    assert q_resp.status_code == 200
    assert q_resp.json()["processed"] == 2

    # Dashboard stats
    dash_resp = client.get(f"/api/v1/leads/dashboard?campaign_id={campaign_id}")
    assert dash_resp.status_code == 200
    assert dash_resp.json()["total_leads"] == 2
    assert dash_resp.json()["calls_completed"] == 2

    # Export Excel
    exp_resp = client.get(f"/api/v1/leads/results/export?campaign_id={campaign_id}")
    assert exp_resp.status_code == 200
    wb = load_workbook(io.BytesIO(exp_resp.content))
    ws = wb.active
    headers = [cell.value for cell in ws[1]]
    assert "AI Summary" in headers
    assert "Lead Score" in headers
    assert "Recording Reference" in headers
    assert ws.max_row == 3
