"""Export the call-results & AI summary table to lead_call_results.xlsx."""

from __future__ import annotations

import io
from typing import Optional
from uuid import UUID

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from .schemas import CallResult, Lead

COLUMNS = [
    "Name",
    "Mobile",
    "Email",
    "Company",
    "City",
    "Service",
    "Original Budget",
    "Call Date",
    "Call Time",
    "Call Status",
    "Call Duration",
    "AI Summary",
    "Lead Score",
    "Interest Level",
    "Requirement",
    "Budget",
    "Timeline",
    "Follow-up Date",
    "Appointment Date",
    "Next Action",
    "Sales Status",
    "Recording Reference",
    "Attempts",
]


def export_call_results(
    results: list[CallResult],
    leads_by_id: Optional[dict[UUID, Lead]] = None,
) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Lead Call Results"

    sheet.append(COLUMNS)
    header_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.fill = header_fill

    leads_map = leads_by_id or {}

    for result in results:
        lead = leads_map.get(result.lead_id)
        sheet.append(
            [
                result.name,
                result.mobile,
                lead.email if lead and lead.email else "—",
                lead.company if lead and lead.company else "—",
                lead.city if lead and lead.city else "—",
                lead.service if lead and lead.service else "—",
                lead.budget if lead and lead.budget else "—",
                result.call_date or "—",
                result.call_time or "—",
                result.call_status.value,
                result.duration_display,
                result.ai_summary or "—",
                result.score if result.score is not None else "—",
                result.interest.value,
                result.requirement or "—",
                result.extracted_budget or "—",
                result.timeline or "—",
                result.follow_up_at.strftime("%Y-%m-%d %H:%M") if result.follow_up_at else "—",
                result.appointment_at.strftime("%Y-%m-%d %H:%M") if result.appointment_at else "—",
                result.next_action,
                result.sales_status or (lead.sales_status if lead and lead.sales_status else "—"),
                result.recording_ref or "—",
                result.attempt_number,
            ]
        )

    for column_cells in sheet.columns:
        length = max(len(str(cell.value or "")) for cell in column_cells)
        sheet.column_dimensions[column_cells[0].column_letter].width = min(48, max(12, length + 2))

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
