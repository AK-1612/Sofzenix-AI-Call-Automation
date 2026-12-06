"""
Excel Upload, Configurable Column Mapping, Validation & Deduplication.

Supports .xlsx, .xlsm, .xls (when xlrd is installed), and .csv files.
Validates mobile numbers & country codes, email format, missing names,
empty rows, duplicate phone numbers (in-sheet and against existing leads),
and DND / opt-out flags.
"""

from __future__ import annotations

import csv
import io
from typing import Any, Optional
from uuid import UUID

from openpyxl import load_workbook

from .schemas import (
    CallStatus,
    ExcelInspectResponse,
    Lead,
    LeadCreate,
    LeadUploadSummary,
    normalize_phone_number,
)

# Maps accepted header spellings -> canonical field name.
HEADER_ALIASES: dict[str, str] = {
    "name": "name",
    "lead name": "name",
    "customer name": "name",
    "full name": "name",
    "mobile": "mobile",
    "phone": "mobile",
    "phone number": "mobile",
    "mobile number": "mobile",
    "contact": "mobile",
    "contact number": "mobile",
    "email": "email",
    "email address": "email",
    "e-mail": "email",
    "company": "company",
    "company name": "company",
    "organization": "company",
    "city": "city",
    "location": "city",
    "service": "service",
    "service required": "service",
    "service interested in": "service",
    "budget": "budget",
    "budget (inr)": "budget",
    "remarks": "remarks",
    "notes": "remarks",
    "comment": "remarks",
    "comments": "remarks",
    "dnd": "is_dnd",
    "opt out": "is_dnd",
    "opt-out": "is_dnd",
    "opted out": "is_dnd",
    "do not call": "is_dnd",
}

REQUIRED_FIELDS = {"name", "mobile"}
_DND_TRUTHY = {"yes", "true", "1", "y", "dnd", "opt-out", "opt out", "opted out"}


def _normalize_header(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    key = str(raw).strip().lower()
    return HEADER_ALIASES.get(key)


def _read_tabular_rows(file_bytes: bytes, filename: str = "leads.xlsx") -> list[list[Any]]:
    lower = filename.lower()
    if lower.endswith(".csv"):
        text = file_bytes.decode("utf-8-sig", errors="replace")
        reader = csv.reader(io.StringIO(text))
        return [list(row) for row in reader]

    if lower.endswith(".xls") and not lower.endswith((".xlsx", ".xlsm")):
        try:
            import xlrd  # type: ignore[import-untyped]
        except ImportError as exc:
            raise ValueError(
                "Reading legacy .xls files requires the 'xlrd' package. "
                "Please install xlrd or save the file as .xlsx."
            ) from exc
        book = xlrd.open_workbook(file_contents=file_bytes)
        sheet = book.sheet_by_index(0)
        return [sheet.row_values(r) for r in range(sheet.nrows)]

    workbook = load_workbook(io.BytesIO(file_bytes), data_only=True)
    sheet = workbook.active
    return [list(row) for row in sheet.iter_rows(values_only=True)]


def inspect_excel(file_bytes: bytes, filename: str = "leads.xlsx") -> ExcelInspectResponse:
    """Read headers, suggest canonical column mappings, and return sample rows."""
    rows = _read_tabular_rows(file_bytes, filename)
    if not rows:
        return ExcelInspectResponse(headers=[], suggested_mapping={}, sample_rows=[], total_rows=0)

    raw_headers = [str(h).strip() if h is not None else f"Column_{i + 1}" for i, h in enumerate(rows[0])]
    suggested: dict[str, str] = {}
    used_targets: set[str] = set()
    for header in raw_headers:
        canonical = _normalize_header(header)
        if canonical and canonical not in used_targets:
            suggested[header] = canonical
            used_targets.add(canonical)

    sample_rows: list[dict[str, str]] = []
    for row in rows[1:6]:
        if row is None or all(cell in (None, "") for cell in row):
            continue
        sample_rows.append(
            {
                raw_headers[idx]: ("" if idx >= len(row) or row[idx] is None else str(row[idx]).strip())
                for idx in range(len(raw_headers))
            }
        )

    return ExcelInspectResponse(
        headers=raw_headers,
        suggested_mapping=suggested,
        sample_rows=sample_rows,
        total_rows=max(len(rows) - 1, 0),
    )


def _cell_to_str(cell: Any) -> str:
    if cell is None:
        return ""
    if isinstance(cell, float) and cell.is_integer():
        return str(int(cell))
    return str(cell).strip()


def parse_leads_excel(
    file_bytes: bytes,
    filename: str = "leads.xlsx",
    column_mapping: Optional[dict[str, str]] = None,
    campaign_id: Optional[UUID] = None,
    existing_mobiles: Optional[set[str]] = None,
    dnd_mobiles: Optional[set[str]] = None,
    default_country_code: str = "+91",
) -> LeadUploadSummary:
    """Parse an uploaded Excel/CSV file into validated, deduplicated Lead records."""
    try:
        rows = _read_tabular_rows(file_bytes, filename)
    except ValueError as exc:
        return LeadUploadSummary(total_rows=0, imported=0, skipped=0, errors=[str(exc)])

    if not rows:
        return LeadUploadSummary(total_rows=0, imported=0, skipped=0, errors=["Sheet is empty."])

    header_row = rows[0]
    raw_headers = [str(h).strip() if h is not None else f"Column_{i + 1}" for i, h in enumerate(header_row)]

    if column_mapping:
        field_by_column = {
            idx: column_mapping.get(raw_headers[idx])
            for idx in range(len(raw_headers))
            if column_mapping.get(raw_headers[idx])
        }
    else:
        field_by_column = {}
        for idx, value in enumerate(header_row):
            canonical = _normalize_header(value)
            if canonical:
                field_by_column[idx] = canonical

    mapped_fields = set(field_by_column.values())
    if not REQUIRED_FIELDS.issubset(mapped_fields):
        missing = REQUIRED_FIELDS - mapped_fields
        data_count = max(len(rows) - 1, 0)
        return LeadUploadSummary(
            total_rows=data_count,
            imported=0,
            skipped=data_count,
            errors=[f"Missing required column(s): {', '.join(sorted(missing))}"],
        )

    seen_mobiles: set[str] = set(existing_mobiles or set())
    known_dnd: set[str] = set(dnd_mobiles or set())

    imported: list[Lead] = []
    errors: list[str] = []
    data_rows = rows[1:]

    valid_numbers = 0
    invalid_numbers = 0
    duplicates = 0
    dnd_skipped = 0
    empty_rows = 0

    for row_number, row in enumerate(data_rows, start=2):
        if row is None or all(cell in (None, "") for cell in row):
            empty_rows += 1
            continue

        record: dict[str, Any] = {}
        for idx, cell in enumerate(row):
            field = field_by_column.get(idx)
            if not field:
                continue
            val = _cell_to_str(cell)
            if val != "":
                record[field] = val

        if not record.get("name"):
            errors.append(f"Row {row_number}: Missing lead name.")
            continue

        raw_mobile = record.get("mobile", "")
        try:
            normalized_mobile = normalize_phone_number(raw_mobile, default_country_code=default_country_code)
        except ValueError as exc:
            invalid_numbers += 1
            errors.append(f"Row {row_number}: {exc}")
            continue

        valid_numbers += 1

        if normalized_mobile in seen_mobiles:
            duplicates += 1
            errors.append(f"Row {row_number}: Duplicate mobile number {normalized_mobile}.")
            continue

        seen_mobiles.add(normalized_mobile)

        raw_dnd = str(record.pop("is_dnd", "")).strip().lower()
        is_dnd = (raw_dnd in _DND_TRUTHY) or (normalized_mobile in known_dnd)

        try:
            lead_create = LeadCreate(
                **record,
                is_dnd=is_dnd,
                campaign_id=campaign_id,
            )
            lead = Lead(
                **lead_create.model_dump(),
                call_status=CallStatus.DND_SKIPPED if is_dnd else CallStatus.NOT_CALLED,
            )
            if is_dnd:
                dnd_skipped += 1
            imported.append(lead)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Row {row_number}: {exc}")

    return LeadUploadSummary(
        total_rows=len(data_rows),
        imported=len(imported),
        valid_numbers=valid_numbers,
        invalid_numbers=invalid_numbers,
        duplicates=duplicates,
        dnd_skipped=dnd_skipped,
        empty_rows=empty_rows,
        skipped=len(data_rows) - len(imported),
        errors=errors,
        leads=imported,
    )
