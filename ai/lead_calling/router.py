"""
REST API for the AI Call Automation from Excel feature.
"""

from __future__ import annotations

import io
import json
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse

from . import automation, call_service, storage
from .call_service import LeadDNDError, LeadNotFoundError
from .excel_export import export_call_results
from .excel_parser import inspect_excel, parse_leads_excel
from .schemas import (
    AIPromptPreview,
    CallResult,
    CallResultUpdate,
    CallStatus,
    Campaign,
    CampaignCreate,
    CampaignDashboardStats,
    CampaignUpdate,
    ExcelInspectResponse,
    Lead,
    LeadUploadSummary,
    QueueItem,
    QueueRunResult,
    SalesStatusUpdate,
    ScheduledFollowUp,
)

router = APIRouter(prefix="/api/v1/leads", tags=["Lead Calling Automation"])

_ALLOWED_EXTENSIONS = (".xlsx", ".xlsm", ".xls", ".csv")


@router.on_event("startup")
def _startup() -> None:
    storage.init_db()


# ---------------------------------------------------------------------------
# Excel Inspect & Upload
# ---------------------------------------------------------------------------

@router.post("/inspect", response_model=ExcelInspectResponse)
async def inspect_leads_file(file: UploadFile = File(...)) -> ExcelInspectResponse:
    """Inspect uploaded Excel/CSV headers and suggest column mappings."""
    filename = file.filename or "leads.xlsx"
    if not filename.lower().endswith(_ALLOWED_EXTENSIONS):
        raise HTTPException(400, "Please upload an .xlsx, .xlsm, .xls, or .csv file.")
    contents = await file.read()
    try:
        return inspect_excel(contents, filename=filename)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/upload", response_model=LeadUploadSummary)
async def upload_leads(
    file: UploadFile = File(...),
    campaign_id: Optional[UUID] = Form(default=None),
    column_mapping: Optional[str] = Form(default=None),
) -> LeadUploadSummary:
    """Upload Excel/CSV leads with optional campaign_id and JSON column_mapping."""
    filename = file.filename or "leads.xlsx"
    if not filename.lower().endswith(_ALLOWED_EXTENSIONS):
        raise HTTPException(400, "Please upload an .xlsx, .xlsm, .xls, or .csv file.")

    parsed_mapping: Optional[dict[str, str]] = None
    if column_mapping:
        try:
            raw_map = json.loads(column_mapping)
            if isinstance(raw_map, dict):
                parsed_mapping = {str(k): str(v) for k, v in raw_map.items() if v}
        except json.JSONDecodeError as exc:
            raise HTTPException(400, "Invalid column_mapping JSON.") from exc

    contents = await file.read()
    existing = storage.existing_mobiles_in_scope(campaign_id=campaign_id)
    dnd_set = storage.list_dnd_mobiles()

    summary = parse_leads_excel(
        contents,
        filename=filename,
        column_mapping=parsed_mapping,
        campaign_id=campaign_id,
        existing_mobiles=existing,
        dnd_mobiles=dnd_set,
    )

    for lead in summary.leads:
        storage.save_lead(lead)

    return summary


# ---------------------------------------------------------------------------
# Campaigns & Automation Queue / Follow-ups / Dashboard
# ---------------------------------------------------------------------------

@router.post("/campaigns", response_model=Campaign)
def create_campaign(payload: CampaignCreate) -> Campaign:
    campaign = Campaign(**payload.model_dump())
    return storage.save_campaign(campaign)


@router.get("/campaigns", response_model=list[Campaign])
def list_campaigns() -> list[Campaign]:
    return storage.list_campaigns()


@router.patch("/campaigns/{campaign_id}", response_model=Campaign)
def update_campaign(campaign_id: UUID, payload: CampaignUpdate) -> Campaign:
    campaign = storage.get_campaign(campaign_id)
    if not campaign:
        raise HTTPException(404, "Campaign not found")
    data = payload.model_dump(exclude_unset=True)
    updated = campaign.model_copy(update=data)
    return storage.save_campaign(updated)


@router.get("/queue", response_model=list[QueueItem])
def get_queue(campaign_id: Optional[UUID] = Query(default=None)) -> list[QueueItem]:
    return automation.get_calling_queue(campaign_id=campaign_id)


@router.post("/queue/run", response_model=QueueRunResult)
def run_queue(
    campaign_id: Optional[UUID] = Query(default=None),
    batch_size: int = Query(default=5, ge=1, le=50),
    ignore_window: bool = Query(default=True),
) -> QueueRunResult:
    return automation.run_queue_step(
        campaign_id=campaign_id,
        batch_size=batch_size,
        ignore_window=ignore_window,
    )


@router.get("/followups", response_model=list[ScheduledFollowUp])
def list_followups(
    status: Optional[str] = Query(default=None),
    campaign_id: Optional[UUID] = Query(default=None),
) -> list[ScheduledFollowUp]:
    return storage.list_followups(status=status, campaign_id=campaign_id)


@router.get("/dashboard", response_model=CampaignDashboardStats)
def get_dashboard(campaign_id: Optional[UUID] = Query(default=None)) -> CampaignDashboardStats:
    return automation.get_dashboard_stats(campaign_id=campaign_id)


# ---------------------------------------------------------------------------
# Results & Export
# ---------------------------------------------------------------------------

@router.get("/results", response_model=list[CallResult])
def list_results(
    status: Optional[CallStatus] = Query(default=None),
    campaign_id: Optional[UUID] = Query(default=None),
) -> list[CallResult]:
    return storage.list_call_results(status=status, campaign_id=campaign_id)


@router.get("/results/export")
def export_results(campaign_id: Optional[UUID] = Query(default=None)) -> StreamingResponse:
    results = storage.list_call_results(campaign_id=campaign_id)
    leads = storage.list_leads(campaign_id=campaign_id)
    leads_by_id = {lead.id: lead for lead in leads}
    file_bytes = export_call_results(results, leads_by_id=leads_by_id)
    return StreamingResponse(
        io.BytesIO(file_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=lead_call_results.xlsx"},
    )


# ---------------------------------------------------------------------------
# Individual Lead Actions
# ---------------------------------------------------------------------------

@router.get("", response_model=list[Lead])
def list_leads(campaign_id: Optional[UUID] = Query(default=None)) -> list[Lead]:
    return storage.list_leads(campaign_id=campaign_id)


@router.get("/{lead_id}/prompt", response_model=AIPromptPreview)
def preview_prompt(lead_id: UUID) -> AIPromptPreview:
    try:
        return call_service.get_prompt_for_lead(lead_id)
    except LeadNotFoundError as exc:
        raise HTTPException(404, "Lead not found") from exc


@router.post("/{lead_id}/call", response_model=CallResult)
def start_call(lead_id: UUID) -> CallResult:
    try:
        return call_service.start_call(lead_id)
    except LeadNotFoundError as exc:
        raise HTTPException(404, "Lead not found") from exc
    except LeadDNDError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/{lead_id}/result", response_model=CallResult)
def post_call_result(lead_id: UUID, update: CallResultUpdate) -> CallResult:
    try:
        return call_service.complete_call(lead_id, update)
    except LeadNotFoundError as exc:
        raise HTTPException(404, "Lead not found") from exc


@router.post("/{lead_id}/dnd", response_model=Lead)
def toggle_dnd(lead_id: UUID, dnd: bool = Query(default=True)) -> Lead:
    lead = storage.get_lead(lead_id)
    if not lead:
        raise HTTPException(404, "Lead not found")
    if dnd:
        storage.add_dnd(lead.mobile, reason="Marked DND by admin")
        storage.update_lead_scheduling(
            lead_id,
            is_dnd=True,
            clear_next_call=True,
            call_status=CallStatus.DND_SKIPPED,
        )
    else:
        storage.update_lead_scheduling(lead_id, is_dnd=False)
    return storage.get_lead(lead_id)  # type: ignore[return-value]


@router.patch("/{lead_id}/sales-status", response_model=CallResult)
def update_sales_status(lead_id: UUID, payload: SalesStatusUpdate) -> CallResult:
    lead = storage.get_lead(lead_id)
    if not lead:
        raise HTTPException(404, "Lead not found")
    storage.update_lead_scheduling(lead_id, sales_status=payload.sales_status)
    result = storage.get_call_result(lead_id)
    if not result:
        raise HTTPException(404, "Call result not found")
    result.sales_status = payload.sales_status
    storage.upsert_call_result(result)
    return result
