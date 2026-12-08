import asyncio
import csv
import io
import re
import uuid
import zipfile
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Literal, Optional, Sequence
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.money import round_rub
from app.core.security import enforce_branch_scope, get_current_user, require_roles
from app.models.admin import User
from app.models.crm import CRMDeal
from app.models.enums import (
    AccountingSubjectEnum,
    ClientTypeEnum,
    EquipmentStatusEnum,
    EquipmentTypeEnum,
    OrderStatusEnum,
    ShiftStatusEnum,
    SystemRoleEnum,
)
from app.models.erp import RentalOrder
from app.models.fleet import Equipment
from app.models.forms import ShiftReport
from app.schemas.base import CamelModel
from app.services.analytics_service import build_consolidated_summary, serialize_equipment
from app.services.serializers import build_driver_profiles

router = APIRouter(prefix="/exchange/excel", tags=["Excel (.xlsx) Exchange"])

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_XLSX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_XLSX_UNCOMPRESSED_BYTES = 80 * 1024 * 1024
MAX_XLSX_ZIP_MEMBERS = 250
UPLOAD_CHUNK_BYTES = 64 * 1024
MAX_BUILD_SHEETS = 10
MAX_BUILD_ROWS_PER_SHEET = 5000
MAX_BUILD_COLS_PER_SHEET = 60
MAX_PARSE_ROWS_PER_SHEET = 2000

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
SHEET_FORBIDDEN_RE = re.compile(r"[\\/?*\[\]:]+")

TYPE_LABELS_RU = {
    "excavator": "Экскаватор",
    "crane": "Автокран",
    "dump_truck": "Самосвал",
    "loader": "Погрузчик",
    "bulldozer": "Бульдозер",
    "cherry_picker": "Автовышка",
}

REVERSE_TYPE_LABELS = {
    "экскаватор": EquipmentTypeEnum.excavator,
    "excavator": EquipmentTypeEnum.excavator,
    "автокран": EquipmentTypeEnum.crane,
    "кран": EquipmentTypeEnum.crane,
    "crane": EquipmentTypeEnum.crane,
    "самосвал": EquipmentTypeEnum.dump_truck,
    "dump_truck": EquipmentTypeEnum.dump_truck,
    "погрузчик": EquipmentTypeEnum.loader,
    "loader": EquipmentTypeEnum.loader,
    "бульдозер": EquipmentTypeEnum.bulldozer,
    "bulldozer": EquipmentTypeEnum.bulldozer,
    "автовышка": EquipmentTypeEnum.cherry_picker,
    "вышка": EquipmentTypeEnum.cherry_picker,
    "cherry_picker": EquipmentTypeEnum.cherry_picker,
}

STATUS_LABELS_RU = {
    "rented": "В аренде (в работе)",
    "available": "Свободна",
    "maintenance": "В ТО / Ремонте",
    "reserve": "Резерв",
}

REVERSE_STATUS_LABELS = {
    "в аренде (в работе)": EquipmentStatusEnum.rented,
    "в аренде": EquipmentStatusEnum.rented,
    "в работе": EquipmentStatusEnum.rented,
    "rented": EquipmentStatusEnum.rented,
    "свободна": EquipmentStatusEnum.available,
    "свободен": EquipmentStatusEnum.available,
    "available": EquipmentStatusEnum.available,
    "в то / ремонте": EquipmentStatusEnum.maintenance,
    "в ремонте": EquipmentStatusEnum.maintenance,
    "то": EquipmentStatusEnum.maintenance,
    "ремонт": EquipmentStatusEnum.maintenance,
    "maintenance": EquipmentStatusEnum.maintenance,
    "резерв": EquipmentStatusEnum.reserve,
    "reserve": EquipmentStatusEnum.reserve,
}


class BuildExcelSheetRequest(CamelModel):
    name: str = Field(..., min_length=1, max_length=64)
    rows: List[Dict[str, Any]] = Field(default_factory=list)
    columns: Optional[List[str]] = None
    col_widths: Optional[List[int]] = None


class BuildExcelRequest(CamelModel):
    filename: str = Field(default="export.xlsx", min_length=1, max_length=160)
    sheets: List[BuildExcelSheetRequest] = Field(..., min_length=1, max_length=MAX_BUILD_SHEETS)


def _sanitize_excel_cell(value: Any) -> Any:
    """Neutralizes spreadsheet formula injection on string cells before writing to .xlsx."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    text = str(value)
    if text and text[0] in FORMULA_PREFIXES:
        return f"'{text}"
    return text


def _safe_append(ws: Any, row: Iterable[Any]) -> None:
    ws.append([_sanitize_excel_cell(v) for v in row])


def _safe_sheet_title(raw: str, fallback: str, used: set[str]) -> str:
    cleaned = SHEET_FORBIDDEN_RE.sub("_", (raw or fallback).strip()).strip("'")
    base = (cleaned or fallback)[:31]
    candidate = base
    suffix = 1
    while candidate.lower() in used:
        tag = f"_{suffix}"
        candidate = f"{base[: 31 - len(tag)]}{tag}"
        suffix += 1
    used.add(candidate.lower())
    return candidate


def _apply_col_widths(ws: Any, widths: Optional[Sequence[int]] = None) -> None:
    if widths:
        for idx, width in enumerate(widths[:MAX_BUILD_COLS_PER_SHEET], start=1):
            ws.column_dimensions[get_column_letter(idx)].width = max(8, min(120, int(width)))
        return
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val_len = len(str(cell.value or ""))
            if val_len > max_len:
                max_len = val_len
        ws.column_dimensions[col_letter].width = max(10, min(52, max_len + 3))


def _xlsx_response(raw_bytes: bytes, filename: str) -> Response:
    clean_name = Path(filename or "export.xlsx").name
    clean_name = re.sub(r'[\r\n"\\/:*?<>|]+', "_", clean_name).strip() or "export.xlsx"
    if not clean_name.lower().endswith(".xlsx"):
        clean_name = f"{clean_name}.xlsx"
    ascii_fallback = re.sub(r"[^A-Za-z0-9._-]+", "_", clean_name) or "export.xlsx"
    if not ascii_fallback.lower().endswith(".xlsx"):
        ascii_fallback = f"{ascii_fallback}.xlsx"
    return Response(
        content=raw_bytes,
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_fallback}"; '
                f"filename*=UTF-8''{quote(clean_name, safe='')}"
            ),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


def _save_workbook_bytes(wb: Workbook) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def _read_upload_chunks(file: UploadFile, max_bytes: int = MAX_XLSX_UPLOAD_BYTES) -> bytes:
    chunks: List[bytes] = []
    total = 0
    while True:
        chunk = await file.read(UPLOAD_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Размер файла превышает допустимый лимит ({max_bytes // (1024 * 1024)} МБ)",
            )
        chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Загруженный файл пуст")
    return raw


def _validate_xlsx_zip_safety(raw: bytes) -> None:
    if not raw.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Некорректная сигнатура файла: ожидается валидный документ .xlsx (OOXML/ZIP)",
        )
    try:
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_XLSX_ZIP_MEMBERS:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Слишком сложная структура архива .xlsx",
                )
            total_uncompressed = sum(max(0, info.file_size) for info in infos)
            if total_uncompressed > MAX_XLSX_UNCOMPRESSED_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail="Распакованный объём .xlsx превышает безопасный лимит (80 МБ)",
                )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Повреждённый архив .xlsx",
        ) from exc


def _normalize_cell_value(val: Any) -> Any:
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, (int, float, bool)):
        return val
    return str(val).strip()


def _parse_xlsx_sheets_sync(raw: bytes, max_rows: int = MAX_PARSE_ROWS_PER_SHEET) -> Dict[str, List[Dict[str, Any]]]:
    _validate_xlsx_zip_safety(raw)
    wb = load_workbook(filename=io.BytesIO(raw), read_only=True, data_only=True)
    try:
        result: Dict[str, List[Dict[str, Any]]] = {}
        for sheet_name in wb.sheetnames[:MAX_BUILD_SHEETS]:
            ws = wb[sheet_name]
            rows_iter = ws.iter_rows(values_only=True)
            header_row = next(rows_iter, None)
            if not header_row:
                result[sheet_name] = []
                continue
            headers: List[str] = []
            for idx, h in enumerate(header_row[:MAX_BUILD_COLS_PER_SHEET]):
                label = str(h).strip() if h is not None and str(h).strip() else f"Колонка_{idx + 1}"
                headers.append(label)
            sheet_rows: List[Dict[str, Any]] = []
            for row_values in rows_iter:
                if len(sheet_rows) >= max_rows:
                    break
                if not row_values or all(v is None or str(v).strip() == "" for v in row_values):
                    continue
                row_dict: Dict[str, Any] = {}
                for idx, header in enumerate(headers):
                    val = row_values[idx] if idx < len(row_values) else ""
                    row_dict[header] = _normalize_cell_value(val)
                sheet_rows.append(row_dict)
            result[sheet_name] = sheet_rows
        return result
    finally:
        wb.close()


def _parse_csv_sync(raw: bytes, max_rows: int = MAX_PARSE_ROWS_PER_SHEET) -> Dict[str, List[Dict[str, Any]]]:
    text: Optional[str] = None
    for encoding in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise HTTPException(status_code=400, detail="Не удалось определить кодировку CSV (поддерживаются UTF-8 и CP1251)")
    sample = text[:4096]
    delimiter = ";" if sample.count(";") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    rows: List[Dict[str, Any]] = []
    for row in reader:
        if len(rows) >= max_rows:
            break
        clean = {str(k).strip(): str(v or "").strip() for k, v in row.items() if k is not None}
        if any(clean.values()):
            rows.append(clean)
    return {"CSV": rows}


def _find_sheet_rows(sheets: Dict[str, List[Dict[str, Any]]], keywords: Sequence[str]) -> Optional[List[Dict[str, Any]]]:
    for name, rows in sheets.items():
        low = name.lower()
        if any(k in low for k in keywords):
            return rows
    return None


def _pick_str(row: Dict[str, Any], keys: Sequence[str], default: str = "") -> str:
    lower_map = {k.lower().strip(): v for k, v in row.items()}
    for key in keys:
        val = row.get(key)
        if val is None or val == "":
            val = lower_map.get(key.lower().strip())
        if val is not None and str(val).strip() != "":
            return str(val).strip()
    return default


def _pick_float(row: Dict[str, Any], keys: Sequence[str], default: float = 0.0) -> float:
    raw = _pick_str(row, keys, "")
    if not raw:
        return default
    cleaned = raw.replace("\xa0", "").replace(" ", "").replace("₽", "").replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return default


def _pick_int(row: Dict[str, Any], keys: Sequence[str], default: int = 0) -> int:
    return int(round(_pick_float(row, keys, float(default))))


def _pick_date(row: Dict[str, Any], keys: Sequence[str], default: Optional[date] = None) -> date:
    raw = _pick_str(row, keys, "")
    if not raw:
        return default or date.today()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(raw[:10], fmt).date()
        except ValueError:
            continue
    return default or date.today()


def _parse_equipment_type(raw: str) -> EquipmentTypeEnum:
    low = (raw or "").strip().lower()
    return REVERSE_TYPE_LABELS.get(low, EquipmentTypeEnum.excavator)


def _parse_equipment_status(raw: str) -> EquipmentStatusEnum:
    low = (raw or "").strip().lower()
    return REVERSE_STATUS_LABELS.get(low, EquipmentStatusEnum.available)


def _extract_equipment_preview(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for row in rows:
        inv = _pick_str(row, ("Инв. номер", "Инв. №", "Инвентарный номер", "InventoryNumber"))
        name = _pick_str(row, ("Наименование", "Название", "Модель", "Name"))
        if not inv and not name:
            continue
        eq_type = _parse_equipment_type(_pick_str(row, ("Тип", "Type"), "excavator"))
        st = _parse_equipment_status(_pick_str(row, ("Статус", "Status"), "available"))
        month_hours = _pick_float(row, ("Часы за месяц", "Часы мес.", "Наработка за месяц", "MonthHours"), 0.0)
        hourly_rate = round_rub(_pick_float(row, ("Ставка (₽/ч)", "Ставка", "HourlyRate"), 3200.0))
        revenue = round_rub(
            _pick_float(
                row,
                ("Выручка за месяц (₽)", "Выручка, ₽", "Выручка", "RevenueMonth"),
                float(round_rub(month_hours * hourly_rate)),
            )
        )
        items.append(
            {
                "inventoryNumber": inv or f"EQ-{len(items) + 1:02d}",
                "name": name or inv or "Спецтехника",
                "type": eq_type.value,
                "brand": _pick_str(row, ("Марка", "Brand"), (name or "СпецМаш").split()[0]),
                "plateNumber": _pick_str(row, ("Гос. номер", "Госномер", "PlateNumber"), "Б/Н"),
                "status": st.value,
                "assignedSite": _pick_str(row, ("Текущий объект", "Объект", "AssignedSite"), ""),
                "assignedOperator": _pick_str(row, ("Машинист", "Экипаж", "AssignedOperator"), ""),
                "monthHours": month_hours,
                "hourlyRate": hourly_rate,
                "revenueMonth": revenue,
            }
        )
    return items


@router.get("/template")
async def download_excel_template(
    _current_user: User = Depends(get_current_user),
) -> Response:
    """Downloads a clean formula-safe .xlsx template ready for import."""

    def _build_template() -> bytes:
        wb = Workbook()
        ws_fleet = wb.active
        ws_fleet.title = "Парк техники"
        fleet_headers = [
            "Инв. номер",
            "Наименование",
            "Тип",
            "Марка",
            "Гос. номер",
            "VIN",
            "Год",
            "Собственник",
            "Балансовая ст-ть (₽)",
            "Статус",
            "Текущий объект",
            "Машинист",
            "Моточасы (всего)",
            "Часы за месяц",
            "Ставка (₽/ч)",
            "Расход ГСМ (л/ч)",
            "Выручка за месяц (₽)",
            "Топливо (₽)",
            "Зарплата машиниста (₽)",
            "ТО и ремонт (₽)",
            "Трал / доставка (₽)",
            "Накладные (₽)",
            "До ТО (м/ч)",
            "Примечание",
        ]
        _safe_append(ws_fleet, fleet_headers)
        _safe_append(
            ws_fleet,
            [
                "EXC-28",
                "Hitachi ZX200-5G (Гусеничный)",
                "Экскаватор",
                "Hitachi",
                "M 781 TT 777",
                "JHMZX200X00192841",
                2023,
                "ООО «SpecialTech»",
                14800000,
                "В аренде (в работе)",
                "ЖК «Северный парк»",
                "Макаров Е. В.",
                1840,
                160,
                3500,
                16.8,
                560000,
                174720,
                88000,
                24000,
                20000,
                40000,
                160,
                "Пример строки — замените на реальные данные участка",
            ],
        )
        _safe_append(
            ws_fleet,
            [
                "CRN-14",
                "Zoomlion ZTC300V (30т)",
                "Автокран",
                "Zoomlion",
                "C 334 MK 799",
                "LZTC300V9928174",
                2023,
                "Собственный парк",
                13200000,
                "Свободна",
                "База Южная",
                "Смирнов В. А.",
                1250,
                140,
                3200,
                14.2,
                448000,
                129220,
                77000,
                18000,
                15000,
                35000,
                250,
                "Готов к подаче на объект",
            ],
        )
        _apply_col_widths(ws_fleet)

        ws_shifts = wb.create_sheet("Смены ЭСМ-7")
        _safe_append(
            ws_shifts,
            [
                "№ Рапорта",
                "Дата смены",
                "Инв. номер",
                "Машинист",
                "Объект",
                "Счётчик старт",
                "Счётчик финиш",
                "Отработано часов",
                "Простой (ч)",
                "Заправлено (л)",
                "З/П машиниста (₽)",
                "Статус проверки",
            ],
        )
        _safe_append(
            ws_shifts,
            [
                "SH-IMP-001",
                date.today().isoformat(),
                "EXC-28",
                "Макаров Е. В.",
                "ЖК «Северный парк»",
                1840,
                1850,
                10,
                0,
                165,
                5500,
                "Утверждено",
            ],
        )
        _apply_col_widths(ws_shifts)
        return _save_workbook_bytes(wb)

    raw = await asyncio.to_thread(_build_template)
    return _xlsx_response(raw, "SpecialTech_Шаблон_Импорта_Техники.xlsx")


@router.post("/build")
async def build_custom_excel(
    payload: BuildExcelRequest,
    _current_user: User = Depends(get_current_user),
) -> Response:
    """Builds a formula-safe .xlsx workbook from structured JSON tables sent by authenticated UI views."""
    if len(payload.sheets) > MAX_BUILD_SHEETS:
        raise HTTPException(status_code=400, detail=f"Максимум {MAX_BUILD_SHEETS} листов в одном файле")
    for sh in payload.sheets:
        if len(sh.rows) > MAX_BUILD_ROWS_PER_SHEET:
            raise HTTPException(
                status_code=400,
                detail=f"Лист «{sh.name}» превышает лимит ({MAX_BUILD_ROWS_PER_SHEET} строк)",
            )

    def _build_sync() -> bytes:
        wb = Workbook()
        default_ws = wb.active
        used_titles: set[str] = set()
        for sheet_idx, sh in enumerate(payload.sheets):
            title = _safe_sheet_title(sh.name, f"Лист_{sheet_idx + 1}", used_titles)
            ws = default_ws if sheet_idx == 0 else wb.create_sheet(title)
            ws.title = title

            if sh.columns:
                cols = [str(c) for c in sh.columns[:MAX_BUILD_COLS_PER_SHEET]]
            else:
                seen_cols: List[str] = []
                seen_set: set[str] = set()
                for row in sh.rows:
                    for key in row.keys():
                        k = str(key)
                        if k not in seen_set:
                            seen_set.add(k)
                            seen_cols.append(k)
                        if len(seen_cols) >= MAX_BUILD_COLS_PER_SHEET:
                            break
                    if len(seen_cols) >= MAX_BUILD_COLS_PER_SHEET:
                        break
                cols = seen_cols

            if cols:
                _safe_append(ws, cols)
                for row in sh.rows:
                    _safe_append(ws, [row.get(col, "") for col in cols])
            _apply_col_widths(ws, sh.col_widths)
        return _save_workbook_bytes(wb)

    raw = await asyncio.to_thread(_build_sync)
    return _xlsx_response(raw, payload.filename)


@router.post("/parse-preview")
async def parse_excel_preview(
    file: UploadFile = File(...),
    _current_user: User = Depends(
        require_roles(
            SystemRoleEnum.admin,
            SystemRoleEnum.top_manager,
            SystemRoleEnum.fleet_manager,
            SystemRoleEnum.accountant,
            SystemRoleEnum.lawyer,
        )
    ),
) -> dict:
    """Safely parses an uploaded .xlsx (or .csv) on the server without mutating the database."""
    orig_name = Path(file.filename or "upload.xlsx").name
    ext = Path(orig_name).suffix.lower()
    if ext not in (".xlsx", ".csv"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Поддерживаются только файлы .xlsx (и .csv для импорта реестров). Старый бинарный .xls сохраните как .xlsx.",
        )

    raw = await _read_upload_chunks(file, MAX_XLSX_UPLOAD_BYTES)
    try:
        sheets = await asyncio.to_thread(
            _parse_csv_sync if ext == ".csv" else _parse_xlsx_sheets_sync,
            raw,
            MAX_PARSE_ROWS_PER_SHEET,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Не удалось прочитать файл Excel — проверьте целостность .xlsx") from exc

    sheet_names = list(sheets.keys())
    if not sheet_names:
        raise HTTPException(status_code=400, detail="Файл Excel не содержит листов")

    fleet_rows = _find_sheet_rows(sheets, ("парк", "техник", "fleet", "equipment"))
    if fleet_rows is None and ext == ".xlsx":
        fleet_rows = sheets[sheet_names[0]]
    shift_rows = _find_sheet_rows(sheets, ("смен", "рапорт", "эсм", "shift", "timesheet")) or []
    order_rows = _find_sheet_rows(sheets, ("заказ", "договор", "наряд", "order", "contract")) or []

    preview_equipment = _extract_equipment_preview(fleet_rows or [])
    capped_sheets = {name: rows[:500] for name, rows in sheets.items()}

    return {
        "success": True,
        "fileName": orig_name,
        "sheetNames": sheet_names,
        "sheets": capped_sheets,
        "summary": {
            "equipmentCount": len(preview_equipment),
            "shiftsCount": len(shift_rows),
            "ordersCount": len(order_rows),
            "firstSheetRows": len(sheets[sheet_names[0]]),
        },
        "previewEquipment": preview_equipment[:50],
    }


@router.get("/export")
async def export_excel(
    scope: Literal["all", "fleet", "shifts", "orders", "branches_summary", "timesheet_t13"] = Query(default="all"),
    branch_id: Optional[str] = Query(default=None),
    period_label: str = Query(default="Текущий месяц"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    today_str = date.today().isoformat()

    if scope == "branches_summary":
        summary = await build_consolidated_summary(db, period_label=period_label)

        def _build_summary() -> bytes:
            wb = Workbook()
            ws1 = wb.active
            ws1.title = "Прибыли по участкам"
            _safe_append(
                ws1,
                [
                    "Код",
                    "Участок",
                    "Техники",
                    "В аренде",
                    "Часы",
                    "Выручка, ₽",
                    "Валовая прибыль, ₽",
                    "Опер. прибыль, ₽",
                    "Маржа %",
                ],
            )
            for row in summary.branch_rows:
                _safe_append(
                    ws1,
                    [
                        row.branch_code,
                        row.branch_name,
                        row.equipment_count,
                        row.rented_count,
                        float(row.hours),
                        float(row.revenue),
                        float(row.gross_profit),
                        float(row.operating_profit),
                        float(row.operating_margin_pct),
                    ],
                )
            _apply_col_widths(ws1)

            ws2 = wb.create_sheet("Расходы по филиалам")
            _safe_append(
                ws2,
                [
                    "Код",
                    "Участок",
                    "ГСМ, ₽",
                    "ФОТ машинистов, ₽",
                    "Ремонт, ₽",
                    "Трал, ₽",
                    "Субподряд, ₽",
                    "Постоянные, ₽",
                    "Накладные, ₽",
                    "Всего расходов, ₽",
                ],
            )
            for row in summary.branch_rows:
                _safe_append(
                    ws2,
                    [
                        row.branch_code,
                        row.branch_name,
                        float(row.fuel_cost),
                        float(row.salary_cost),
                        float(row.repair_cost),
                        float(row.transport_cost),
                        float(row.subcontract_cost),
                        float(row.fixed_overheads_total),
                        float(row.equipment_overheads),
                        float(row.total_expenses),
                    ],
                )
            _apply_col_widths(ws2)

            ws3 = wb.create_sheet("Сводный расчёт")
            _safe_append(ws3, ["Показатель", "Значение"])
            _safe_append(ws3, ["Период", summary.period_label])
            _safe_append(ws3, ["Единиц техники", summary.totals.equipment_count])
            _safe_append(ws3, ["Отработано часов", float(summary.totals.hours)])
            _safe_append(ws3, ["Общая выручка, ₽", round_rub(summary.totals.revenue)])
            _safe_append(ws3, ["Прямые расходы, ₽", round_rub(summary.totals.direct_costs)])
            _safe_append(ws3, ["Постоянные расходы, ₽", round_rub(summary.totals.fixed_overheads_total)])
            _safe_append(ws3, ["Операционная прибыль, ₽", round_rub(summary.totals.operating_profit)])
            _apply_col_widths(ws3)
            return _save_workbook_bytes(wb)

        raw = await asyncio.to_thread(_build_summary)
        return _xlsx_response(raw, f"SpecialTech_Сводный_Расчёт_Участки_{today_str}.xlsx")

    if not branch_id or branch_id == "all":
        raise HTTPException(
            status_code=400,
            detail="Операционная выгрузка Excel разрешена строго по одному конкретному branch_id (режим 'all' запрещён)",
        )
    scoped = enforce_branch_scope(current_user, branch_id)

    eqs: List[Equipment] = []
    shifts: List[ShiftReport] = []
    orders: List[RentalOrder] = []
    drivers = []

    if scope in ("all", "fleet", "shifts", "orders"):
        eqs = list((await db.execute(select(Equipment).where(Equipment.branch_id == scoped))).scalars().all())
    if scope in ("all", "shifts"):
        shifts = list((await db.execute(select(ShiftReport).where(ShiftReport.branch_id == scoped))).scalars().all())
    if scope in ("all", "orders"):
        orders = list((await db.execute(select(RentalOrder).where(RentalOrder.branch_id == scoped))).scalars().all())
    if scope == "timesheet_t13":
        drivers, _ = await build_driver_profiles(db, scoped)

    eq_inv_map = {e.id: e.inventory_number for e in eqs}
    eq_name_map = {e.id: e.name for e in eqs}
    eq_dtos = [(eq, serialize_equipment(eq)) for eq in eqs]

    def _build_branch_wb() -> bytes:
        wb = Workbook()
        default_ws = wb.active
        first_used = False

        def next_sheet(title: str):
            nonlocal first_used
            if not first_used:
                first_used = True
                default_ws.title = title
                return default_ws
            return wb.create_sheet(title)

        if scope in ("all", "fleet"):
            ws = next_sheet("Парк техники")
            _safe_append(
                ws,
                [
                    "Инв. номер",
                    "Наименование",
                    "Тип",
                    "Марка",
                    "Гос. номер",
                    "VIN",
                    "Год",
                    "Собственник",
                    "Балансовая ст-ть (₽)",
                    "Статус",
                    "Текущий объект",
                    "Машинист",
                    "Моточасы (всего)",
                    "Часы за месяц",
                    "Ставка (₽/ч)",
                    "Расход ГСМ (л/ч)",
                    "Выручка за месяц (₽)",
                    "Топливо (₽)",
                    "Зарплата машиниста (₽)",
                    "ТО и ремонт (₽)",
                    "Трал / доставка (₽)",
                    "Накладные (₽)",
                    "Чистая прибыль (₽)",
                    "До ТО (м/ч)",
                    "Примечание",
                ],
            )
            for eq, dto in eq_dtos:
                _safe_append(
                    ws,
                    [
                        eq.inventory_number,
                        eq.name,
                        TYPE_LABELS_RU.get(eq.equipment_type.value, eq.equipment_type.value),
                        eq.brand,
                        eq.plate_number,
                        eq.vin,
                        int(eq.year),
                        eq.owner,
                        round_rub(eq.current_value),
                        STATUS_LABELS_RU.get(eq.status.value, eq.status.value),
                        eq.assigned_site or "",
                        eq.assigned_operator or "",
                        float(eq.current_hours),
                        float(eq.month_hours),
                        round_rub(eq.hourly_rate),
                        float(eq.fuel_rate_hour),
                        round_rub(eq.revenue_month),
                        round_rub(eq.fuel_cost_month),
                        round_rub(eq.driver_salary_month),
                        round_rub(eq.repair_cost_month),
                        round_rub(eq.transport_cost_month),
                        round_rub(eq.overheads_allocated),
                        round_rub(dto.operating_profit_month),
                        float(eq.next_maintenance_in_hours),
                        eq.notes or "",
                    ],
                )
            _apply_col_widths(ws)

        if scope in ("all", "shifts"):
            ws = next_sheet("Смены ЭСМ-7")
            _safe_append(
                ws,
                [
                    "№ Рапорта",
                    "Дата смены",
                    "Инв. номер",
                    "Техника",
                    "Машинист",
                    "Карта водителя",
                    "Заказчик",
                    "Объект",
                    "Счётчик старт",
                    "Счётчик финиш",
                    "Отработано часов",
                    "Простой (ч)",
                    "Заправлено (л)",
                    "Удельный расход (л/ч)",
                    "З/П машиниста (₽)",
                    "Статус проверки",
                ],
            )
            for s in shifts:
                _safe_append(
                    ws,
                    [
                        s.shift_number,
                        s.doc_date.isoformat(),
                        eq_inv_map.get(s.equipment_id, s.equipment_id),
                        eq_name_map.get(s.equipment_id, ""),
                        s.operator_name,
                        f"**** {s.card_last4}" if s.card_last4 else "",
                        s.client_name or "",
                        s.site_name,
                        float(s.start_hours),
                        float(s.end_hours),
                        float(s.work_hours),
                        float(s.downtime_hours),
                        float(s.fuel_liters_added),
                        float(s.fuel_hourly_calculated),
                        round_rub(s.calculated_salary),
                        "Аномалия" if s.status == ShiftStatusEnum.anomaly else "Утверждено",
                    ],
                )
            _apply_col_widths(ws)

        if scope in ("all", "orders"):
            ws = next_sheet("Заказы-наряды")
            _safe_append(
                ws,
                [
                    "№ заказа",
                    "Заказчик",
                    "Инв. номер",
                    "Техника",
                    "Машинист",
                    "Адрес объекта",
                    "Начало",
                    "Окончание",
                    "План ч",
                    "Факт ч",
                    "Ставка (₽/ч)",
                    "Сумма, ₽",
                    "Оплачено, ₽",
                    "Дебиторка, ₽",
                    "Акт подписан",
                    "Статус",
                ],
            )
            for o in orders:
                total_amt = round_rub(o.total_amount or 0)
                paid_amt = round_rub(o.paid_amount or 0)
                _safe_append(
                    ws,
                    [
                        o.order_number,
                        o.client_name,
                        eq_inv_map.get(o.equipment_id, o.equipment_id),
                        eq_name_map.get(o.equipment_id, ""),
                        o.operator_name,
                        o.site_address,
                        o.doc_date.isoformat(),
                        o.end_date.isoformat(),
                        int(o.planned_hours),
                        float(o.actual_hours),
                        round_rub(o.hourly_rate or 0),
                        total_amt,
                        paid_amt,
                        round_rub(total_amt - paid_amt),
                        "Да" if o.act_signed else "Нет",
                        o.status.value,
                    ],
                )
            _apply_col_widths(ws)

        if scope == "all":
            ws = next_sheet("Сводка P&L")
            total_rev = sum(float(e.revenue_month) for e in eqs)
            total_fuel = sum(float(e.fuel_cost_month) for e in eqs)
            total_salary = sum(float(e.driver_salary_month) for e in eqs)
            total_repair = sum(float(e.repair_cost_month) for e in eqs)
            total_transport = sum(float(e.transport_cost_month) for e in eqs)
            total_direct = total_fuel + total_salary + total_repair + total_transport
            total_overheads = sum(float(e.overheads_allocated) for e in eqs)
            total_profit = total_rev - total_direct - total_overheads
            total_hours = sum(float(e.month_hours) for e in eqs)
            margin_pct = round((total_profit / total_rev) * 100.0, 1) if total_rev > 0 else 0.0

            _safe_append(ws, ["Финансовый показатель", "Значение", "Методика расчёта"])
            _safe_append(ws, ["Количество техники в парке", len(eqs), "Фактический реестр ОС участка"])
            _safe_append(ws, ["Отработано моточасов за месяц", round(total_hours, 1), "Сумма по парку"])
            _safe_append(ws, ["Валовая выручка (₽)", round_rub(total_rev), "Часы × ставка"])
            _safe_append(ws, ["Прямые затраты: ГСМ (₽)", round_rub(total_fuel), "Фактический расход"])
            _safe_append(ws, ["Прямые затраты: ФОТ машинистов (₽)", round_rub(total_salary), "По рапортам ЭСМ-7"])
            _safe_append(ws, ["Прямые затраты: ТО и ремонт (₽)", round_rub(total_repair), "Сервис и запчасти"])
            _safe_append(ws, ["Прямые затраты: трал / перегон (₽)", round_rub(total_transport), "Перебазировка"])
            _safe_append(ws, ["Итого прямых расходов (₽)", round_rub(total_direct), "ГСМ + ФОТ + ТО + Трал"])
            _safe_append(ws, ["Накладные расходы (₽)", round_rub(total_overheads), "Аллоцировано на парк"])
            _safe_append(ws, ["Операционная прибыль (₽)", round_rub(total_profit), "Выручка − Прямые − Накладные"])
            _safe_append(ws, ["Рентабельность (%)", margin_pct, "(Прибыль / Выручка) × 100"])
            _apply_col_widths(ws)

        if scope == "timesheet_t13":
            ws = next_sheet("Табель Т-13")
            _safe_append(ws, ["ID", "ФИО машиниста", "Телефон", "Карта *", "Смена", "Нужна замена", "Коды дней"])
            for d in drivers:
                days_str = ", ".join(f"{k}:{v.value}" for k, v in sorted(d.timesheet_days.items()))
                _safe_append(
                    ws,
                    [
                        d.id,
                        d.name,
                        d.phone,
                        d.card_last4 or "",
                        d.shift_roster.value,
                        "Да" if d.needs_replacement else "Нет",
                        days_str,
                    ],
                )
            _apply_col_widths(ws)

        return _save_workbook_bytes(wb)

    raw = await asyncio.to_thread(_build_branch_wb)
    return _xlsx_response(raw, f"SpecialTech_ERP_{scoped}_{scope}_{today_str}.xlsx")


@router.post("/import")
async def import_excel(
    file: UploadFile = File(...),
    mode: Literal["merge", "replace"] = Form("merge"),
    branch_id: str = Form(...),
    current_user: User = Depends(
        require_roles(
            SystemRoleEnum.admin,
            SystemRoleEnum.fleet_manager,
            SystemRoleEnum.accountant,
        )
    ),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if not branch_id or branch_id == "all":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Импорт Excel разрешён строго в конкретный участок branch_id (значение 'all' запрещено)",
        )
    if mode == "replace" and current_user.role != SystemRoleEnum.admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Полная замена данных участка (mode=replace) разрешена только администратору (admin)",
        )

    enforce_branch_scope(current_user, branch_id)

    orig_name = Path(file.filename or "import.xlsx").name
    if Path(orig_name).suffix.lower() != ".xlsx":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Для импорта в базу данных допускаются только файлы формата .xlsx",
        )

    raw = await _read_upload_chunks(file, MAX_XLSX_UPLOAD_BYTES)
    try:
        sheets = await asyncio.to_thread(_parse_xlsx_sheets_sync, raw, MAX_PARSE_ROWS_PER_SHEET)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Некорректный формат файла .xlsx") from exc

    if not sheets:
        raise HTTPException(status_code=400, detail="Файл .xlsx не содержит данных")

    if mode == "replace":
        # Strictly scoped to target branch_id and guarded by admin role above
        await db.execute(delete(ShiftReport).where(ShiftReport.branch_id == branch_id))
        await db.execute(delete(RentalOrder).where(RentalOrder.branch_id == branch_id))
        await db.execute(delete(CRMDeal).where(CRMDeal.branch_id == branch_id))
        await db.execute(delete(Equipment).where(Equipment.branch_id == branch_id))
        await db.flush()

    imported_units = 0
    imported_shifts = 0
    imported_orders = 0

    existing_eq_rows = (
        await db.execute(select(Equipment).where(Equipment.branch_id == branch_id))
    ).scalars().all()
    eq_by_inv: Dict[str, Equipment] = {e.inventory_number.lower(): e for e in existing_eq_rows}
    eq_by_id: Dict[str, Equipment] = {e.id: e for e in existing_eq_rows}

    fleet_rows = _find_sheet_rows(sheets, ("парк", "техник", "fleet", "equipment"))
    if fleet_rows is None and len(sheets) == 1:
        fleet_rows = next(iter(sheets.values()))

    for row in fleet_rows or []:
        inv = _pick_str(row, ("Инв. номер", "Инв. №", "Инвентарный номер", "InventoryNumber"))
        name = _pick_str(row, ("Наименование", "Название", "Модель", "Name"))
        if not inv and not name:
            continue
        inv = inv or f"EQ-{uuid.uuid4().hex[:6].upper()}"
        name = name or inv
        eq_type = _parse_equipment_type(_pick_str(row, ("Тип", "Type"), "excavator"))
        st = _parse_equipment_status(_pick_str(row, ("Статус", "Status"), "available"))
        brand = _pick_str(row, ("Марка", "Brand"), name.split()[0])[:100]
        plate = _pick_str(row, ("Гос. номер", "Госномер", "PlateNumber"), "Б/Н")[:50]
        vin = _pick_str(row, ("VIN",), f"VIN-{uuid.uuid4().hex[:12].upper()}")[:32]
        year = max(1970, min(2035, _pick_int(row, ("Год", "Год выпуска", "Year"), 2023)))
        owner = _pick_str(row, ("Собственник", "Owner"), "ООО «SpecialTech»")[:255]
        site = _pick_str(row, ("Текущий объект", "Объект", "AssignedSite"), "") or None
        operator = _pick_str(row, ("Машинист", "Экипаж", "AssignedOperator"), "") or None
        current_value = float(max(0, round_rub(_pick_float(row, ("Балансовая ст-ть (₽)", "Балансовая стоимость", "CurrentValue"), 0.0))))
        purchase_price = float(
            max(
                0,
                round_rub(_pick_float(row, ("Цена покупки", "Покупная стоимость", "PurchasePrice"), current_value)),
            )
        )
        current_hours = max(0.0, _pick_float(row, ("Моточасы (всего)", "Моточасы", "CurrentHours"), 0.0))
        month_hours = max(0.0, _pick_float(row, ("Часы за месяц", "Часы мес.", "Наработка за месяц", "MonthHours"), 0.0))
        hourly_rate = float(max(0, round_rub(_pick_float(row, ("Ставка (₽/ч)", "Ставка", "HourlyRate"), 0.0))))
        fuel_rate = max(0.0, _pick_float(row, ("Расход ГСМ (л/ч)", "Норма ГСМ", "FuelRateHour"), 15.0))
        revenue_month = float(
            max(
                0,
                round_rub(
                    _pick_float(
                        row,
                        ("Выручка за месяц (₽)", "Выручка, ₽", "Выручка", "RevenueMonth"),
                        float(round_rub(month_hours * hourly_rate)),
                    )
                ),
            )
        )
        fuel_cost = float(max(0, round_rub(_pick_float(row, ("Топливо (₽)", "FuelCostMonth"), 0.0))))
        driver_salary = float(max(0, round_rub(_pick_float(row, ("Зарплата машиниста (₽)", "DriverSalaryMonth"), 0.0))))
        repair_cost = float(max(0, round_rub(_pick_float(row, ("ТО и ремонт (₽)", "RepairCostMonth"), 0.0))))
        transport_cost = float(max(0, round_rub(_pick_float(row, ("Трал / доставка (₽)", "TransportCostMonth"), 0.0))))
        overheads = float(max(0, round_rub(_pick_float(row, ("Накладные (₽)", "OverheadsAllocated"), 0.0))))
        downtime = max(0.0, _pick_float(row, ("Простой (ч)", "DowntimeHoursMonth"), 0.0))
        next_maint = max(0.0, _pick_float(row, ("До ТО (м/ч)", "До ТО", "NextMaintenanceInHours"), 250.0))
        notes = _pick_str(row, ("Примечание", "Notes"), "") or None

        existing_eq = eq_by_inv.get(inv.lower())
        if existing_eq:
            existing_eq.name = name[:255]
            existing_eq.equipment_type = eq_type
            existing_eq.brand = brand
            existing_eq.plate_number = plate
            existing_eq.status = st
            existing_eq.assigned_site = site
            if operator is not None:
                existing_eq.assigned_operator = operator
            existing_eq.month_hours = month_hours
            if current_hours > 0:
                existing_eq.current_hours = current_hours
            if hourly_rate > 0:
                existing_eq.hourly_rate = hourly_rate
            if revenue_month > 0:
                existing_eq.revenue_month = revenue_month
            if fuel_cost > 0:
                existing_eq.fuel_cost_month = fuel_cost
            if driver_salary > 0:
                existing_eq.driver_salary_month = driver_salary
            if repair_cost > 0:
                existing_eq.repair_cost_month = repair_cost
            if transport_cost > 0:
                existing_eq.transport_cost_month = transport_cost
            if overheads > 0:
                existing_eq.overheads_allocated = overheads
            if notes is not None:
                existing_eq.notes = notes
        else:
            new_eq = Equipment(
                id=f"eq-{uuid.uuid4().hex[:10]}",
                branch_id=branch_id,
                inventory_number=inv[:50],
                name=name[:255],
                equipment_type=eq_type,
                brand=brand,
                plate_number=plate,
                vin=vin,
                year=year,
                owner=owner,
                purchase_price=purchase_price,
                current_value=current_value,
                status=st,
                assigned_site=site,
                assigned_operator=operator,
                current_hours=current_hours,
                month_hours=month_hours,
                hourly_rate=hourly_rate,
                fuel_rate_hour=fuel_rate,
                fuel_cost_month=fuel_cost,
                driver_salary_month=driver_salary,
                repair_cost_month=repair_cost,
                transport_cost_month=transport_cost,
                overheads_allocated=overheads,
                revenue_month=revenue_month,
                downtime_hours_month=downtime,
                next_maintenance_in_hours=next_maint,
                notes=notes,
            )
            db.add(new_eq)
            eq_by_inv[inv.lower()] = new_eq
            eq_by_id[new_eq.id] = new_eq
        imported_units += 1

    await db.flush()

    shift_rows = _find_sheet_rows(sheets, ("смен", "рапорт", "эсм", "shift", "timesheet")) or []
    for idx, row in enumerate(shift_rows):
        shift_num = _pick_str(row, ("№ Рапорта", "№ смены", "Рапорт", "ShiftNumber"))
        if not shift_num:
            continue
        inv_ref = _pick_str(row, ("Инв. номер", "Инв. №", "Техника ID", "InventoryNumber"))
        matched_eq = eq_by_inv.get(inv_ref.lower()) or eq_by_id.get(inv_ref)
        if not matched_eq and eq_by_id:
            matched_eq = next(iter(eq_by_id.values()))
        if not matched_eq:
            continue

        start_h = max(0.0, _pick_float(row, ("Счётчик старт", "Нач. м/ч", "Старт", "StartHours"), 0.0))
        end_h = max(start_h, _pick_float(row, ("Счётчик финиш", "Кон. м/ч", "Финиш", "EndHours"), start_h))
        work_h = max(0.0, _pick_float(row, ("Отработано часов", "Часы", "WorkHours"), round(end_h - start_h, 2)))
        downtime_h = max(0.0, _pick_float(row, ("Простой (ч)", "DowntimeHours"), 0.0))
        fuel_l = max(0.0, _pick_float(row, ("Заправлено (л)", "ГСМ, л", "FuelLitersAdded"), 0.0))
        fuel_hourly = round(fuel_l / work_h, 2) if work_h > 0 else 0.0
        salary = float(
            max(
                0,
                round_rub(
                    _pick_float(
                        row,
                        ("З/П машиниста (₽)", "ЗП, ₽", "CalculatedSalary"),
                        float(round_rub(work_h * 550.0)),
                    )
                ),
            )
        )
        status_str = _pick_str(row, ("Статус проверки", "Статус", "Status"), "").lower()
        sh_status = ShiftStatusEnum.anomaly if "аномал" in status_str or status_str == "anomaly" else ShiftStatusEnum.approved

        existing_shift = (
            await db.execute(
                select(ShiftReport).where(
                    ShiftReport.branch_id == branch_id,
                    ShiftReport.shift_number == shift_num,
                )
            )
        ).scalar_one_or_none()
        doc_d = _pick_date(row, ("Дата смены", "Дата", "Date"))
        op_name = _pick_str(row, ("Машинист", "OperatorName"), "Машинист")[:150]
        site_name = _pick_str(row, ("Объект", "SiteName"), "Объект")[:255]
        client_name = _pick_str(row, ("Заказчик", "ClientName"), "") or None

        if existing_shift:
            existing_shift.doc_date = doc_d
            existing_shift.operator_name = op_name
            existing_shift.site_name = site_name
            existing_shift.start_hours = start_h
            existing_shift.end_hours = end_h
            existing_shift.work_hours = work_h
            existing_shift.downtime_hours = downtime_h
            existing_shift.fuel_liters_added = fuel_l
            existing_shift.fuel_hourly_calculated = fuel_hourly
            existing_shift.calculated_salary = salary
            existing_shift.status = sh_status
        else:
            db.add(
                ShiftReport(
                    id=f"sh-{uuid.uuid4().hex[:10]}",
                    branch_id=branch_id,
                    equipment_id=matched_eq.id,
                    client_name=client_name,
                    shift_number=shift_num[:64],
                    doc_date=doc_d,
                    operator_name=op_name,
                    site_name=site_name,
                    start_hours=start_h,
                    end_hours=end_h,
                    work_hours=work_h,
                    downtime_hours=downtime_h,
                    fuel_liters_added=fuel_l,
                    fuel_hourly_calculated=fuel_hourly,
                    calculated_salary=salary,
                    status=sh_status,
                )
            )
        imported_shifts += 1

    order_rows = _find_sheet_rows(sheets, ("заказ", "договор", "наряд", "order", "contract")) or []
    for row in order_rows:
        order_num = _pick_str(row, ("№ заказа", "№ Договора / Заказа", "Номер", "OrderNumber"))
        if not order_num:
            continue
        client_name = _pick_str(row, ("Заказчик", "Контрагент", "ClientName"), "Контрагент")[:255]
        eq_ref = _pick_str(row, ("Инв. номер", "Инв. номер техники", "Техника ID"))
        matched_eq = eq_by_inv.get(eq_ref.lower()) or eq_by_id.get(eq_ref)
        if not matched_eq and eq_by_id:
            matched_eq = next(iter(eq_by_id.values()))
        if not matched_eq:
            continue
        site = _pick_str(row, ("Адрес объекта", "Объект", "SiteAddress"), "Объект")[:255]
        start_d = _pick_date(row, ("Начало", "Дата начала"))
        end_d = _pick_date(row, ("Окончание", "Дата окончания"), start_d)
        planned_h = max(1, _pick_int(row, ("План ч", "План часов"), 8))
        actual_h = max(0.0, _pick_float(row, ("Факт ч", "Факт часов"), 0.0))
        rate = float(max(0, round_rub(_pick_float(row, ("Ставка (₽/ч)", "Ставка"), float(matched_eq.hourly_rate or 0)))))
        total_amt = float(
            max(
                0,
                round_rub(
                    _pick_float(row, ("Сумма, ₽", "Сумма заказа (₽)", "Сумма"), float(round_rub(planned_h * rate)))
                ),
            )
        )
        paid_amt = float(max(0, round_rub(_pick_float(row, ("Оплачено, ₽", "Оплачено (₽)"), 0.0))))
        act_str = _pick_str(row, ("Акт подписан", "Акт КС-2 подписан"), "").lower()
        act_signed = act_str in ("да", "yes", "true", "1")

        existing_order = (
            await db.execute(
                select(RentalOrder).where(
                    RentalOrder.branch_id == branch_id,
                    RentalOrder.order_number == order_num,
                )
            )
        ).scalar_one_or_none()
        if existing_order:
            existing_order.client_name = client_name
            existing_order.site_address = site
            existing_order.planned_hours = planned_h
            existing_order.actual_hours = actual_h
            existing_order.total_amount = total_amt
            existing_order.paid_amount = paid_amt
            existing_order.act_signed = act_signed
        else:
            db.add(
                RentalOrder(
                    id=f"ro-{uuid.uuid4().hex[:10]}",
                    branch_id=branch_id,
                    equipment_id=matched_eq.id,
                    order_number=order_num[:64],
                    client_name=client_name,
                    client_type=ClientTypeEnum.legal_entity,
                    accounting_subject=AccountingSubjectEnum.ooo_specialtech,
                    operator_name=_pick_str(row, ("Машинист",), "Машинист")[:150],
                    site_address=site,
                    doc_date=start_d,
                    end_date=end_d,
                    planned_hours=planned_h,
                    actual_hours=actual_h,
                    hourly_rate=rate,
                    total_amount=total_amt,
                    paid_amount=paid_amt,
                    act_signed=act_signed,
                    status=OrderStatusEnum.active,
                )
            )
        imported_orders += 1

    if imported_units == 0 and imported_shifts == 0 and imported_orders == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="В загруженном файле .xlsx не найдено подходящих строк техники, смен или заказов",
        )

    await db.commit()
    return {
        "success": True,
        "branchId": branch_id,
        "importedUnits": imported_units,
        "importedShifts": imported_shifts,
        "importedOrders": imported_orders,
        "mode": mode,
    }
