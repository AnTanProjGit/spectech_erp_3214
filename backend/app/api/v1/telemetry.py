import hmac
import ipaddress
import os
import re
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.money import round_rub
from app.core.security import decode_token, enforce_branch_scope, get_current_user, require_roles
from app.models.admin import SystemAdminConfigModel, User
from app.models.audit import AnomalyAlert, FuelAuditLog
from app.models.enums import AnomalyCategoryEnum, AnomalySeverityEnum, SystemRoleEnum
from app.models.fleet import Equipment, EquipmentTelemetryBinding, EquipmentTelemetryDaily
from app.schemas.admin_legal import (
    TelemetryConnectionTestRequest,
    TelemetryConnectionTestResponse,
    TelemetryEquipmentBinding,
    TelemetrySensorsAdminSettings,
)
from app.schemas.base import CamelModel

router = APIRouter(prefix="/telemetry", tags=["GLONASS, DUT & CAN Telemetry"])

_optional_bearer = HTTPBearer(auto_error=False)
_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9\-]{1,64}$")

CONNECTOR_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "wialon_ips",
        "label": "Wialon Hosting / IPS v2",
        "provider": "wialon_ips",
        "protocol": "wialon_ips_v2",
        "defaultUrl": "https://hst-api.wialon.com/wialon/ajax.html",
        "defaultPort": 20332,
        "authMode": "bearer_token",
        "description": "Координаты ГЛОНАСС/GPS, моточасы CAN, ДУТ, пробег и геозоны",
    },
    {
        "id": "omnicomm",
        "label": "Omnicomm Online (ГЛОНАСС + ДУТ LLS)",
        "provider": "omnicomm",
        "protocol": "rest_json",
        "defaultUrl": "https://online.omnicomm.ru/ls/api/v1",
        "defaultPort": 443,
        "authMode": "bearer_token",
        "description": "Точный контроль топлива по RS-485 LLS, заправки, сливы, моточасы",
    },
    {
        "id": "galileosky",
        "label": "Galileosky / Навтелеком",
        "provider": "galileosky",
        "protocol": "rest_json",
        "defaultUrl": "https://api.galileosky.local/v1/telemetry",
        "defaultPort": 30100,
        "authMode": "api_key_header",
        "description": "Бортовые терминалы ГЛОНАСС, CAN-шина SAE J1939, Easy Logic",
    },
    {
        "id": "scout_api",
        "label": "СКАУТ-Платформа (API)",
        "provider": "scout_api",
        "protocol": "rest_json",
        "defaultUrl": "https://api.scout-gps.ru/v2",
        "defaultPort": 443,
        "authMode": "bearer_token",
        "description": "Интеграция со СКАУТ-Платформой: треки, пробег, ДУТ, моточасы",
    },
    {
        "id": "egts_ru",
        "label": "ЕГТС (ЭРА-ГЛОНАСС / РНИС)",
        "provider": "egts_ru",
        "protocol": "egts",
        "defaultUrl": "https://rnis.example.ru/egts/api",
        "defaultPort": 20900,
        "authMode": "api_key_header",
        "description": "Ретрансляция по Приказу Минтранса № 285 (ЕГТС)",
    },
    {
        "id": "custom_gateway",
        "label": "Пользовательский шлюз (MQTT / Modbus / CAN / RS-485)",
        "provider": "custom_gateway",
        "protocol": "mqtt_telemetry",
        "defaultUrl": "https://sensors.company.local/api/telemetry",
        "defaultPort": 1883,
        "authMode": "api_key_header",
        "description": "Промышленные датчики: осевая нагрузка, гидродавление, одометр, температура ДВС",
    },
]


class TelemetryWebhookPacket(CamelModel):
    equipment_id: str
    doc_date: Optional[date] = None
    can_engine_hours: float = 0.0
    gps_mileage_km: float = 0.0
    dut_fuel_consumed_l: float = 0.0
    dut_fuel_drained_l: float = 0.0
    idle_engine_minutes: int = 0
    geofence_violations: int = 0


def _is_safe_telemetry_url(raw_url: str) -> bool:
    try:
        parsed = urlparse(raw_url.strip())
    except Exception:
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in {"0.0.0.0", "metadata.google.internal", "169.254.169.254"}:
        return False
    allow_lan = get_settings().allow_local_network_probes
    if host in {"localhost", "127.0.0.1", "::1"} and not allow_lan:
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            return False
        if (ip.is_loopback or ip.is_private) and not allow_lan:
            return False
    except ValueError:
        pass
    return True


def _resolve_env_secret(var_name: str, fallback: str = "") -> str:
    clean = (var_name or "").strip()
    if clean and re.fullmatch(r"[A-Z][A-Z0-9_]{1,63}", clean):
        return (os.environ.get(clean) or fallback or "").strip()
    return (fallback or "").strip()


@router.get("/connectors/presets")
async def get_telemetry_connector_presets(
    _user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    settings = get_settings()
    return {
        "presets": CONNECTOR_PRESETS,
        "webhookPath": "/api/v1/telemetry/webhook",
        "webhookSecretConfigured": bool(settings.telemetry_webhook_secret.strip()),
        "glonassTokenConfigured": bool(settings.glonass_api_token.strip()),
        "allowLocalNetworkProbes": bool(settings.allow_local_network_probes),
    }


@router.get("/settings", response_model=TelemetrySensorsAdminSettings)
async def get_telemetry_settings(
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TelemetrySensorsAdminSettings:
    cfg = (await db.execute(select(SystemAdminConfigModel).where(SystemAdminConfigModel.id == 1))).scalar_one_or_none()
    if cfg and cfg.telemetry_sensors_config:
        return TelemetrySensorsAdminSettings.model_validate(cfg.telemetry_sensors_config)
    return TelemetrySensorsAdminSettings()


@router.put("/settings", response_model=TelemetrySensorsAdminSettings)
async def update_telemetry_settings(
    payload: TelemetrySensorsAdminSettings,
    _user: User = Depends(require_roles(SystemRoleEnum.admin)),
    db: AsyncSession = Depends(get_db),
) -> TelemetrySensorsAdminSettings:
    if payload.endpoint_url.strip():
        parsed = urlparse(payload.endpoint_url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise HTTPException(
                status_code=422,
                detail="URL сервера телематики должен начинаться с http:// или https:// и содержать имя хоста.",
            )
    for conn in payload.custom_connectors:
        if conn.endpoint_url.strip():
            cp = urlparse(conn.endpoint_url.strip())
            if cp.scheme not in {"http", "https", "mqtt", "mqtts", "tcp"} or not cp.hostname:
                raise HTTPException(
                    status_code=422,
                    detail=f"Некорректный адрес датчика «{conn.name}»: укажите схему (http/https/mqtt/tcp) и хост.",
                )

    cfg = (await db.execute(select(SystemAdminConfigModel).where(SystemAdminConfigModel.id == 1))).scalar_one_or_none()
    if not cfg:
        cfg = SystemAdminConfigModel(id=1)
        db.add(cfg)
    cfg.telemetry_sensors_config = payload.model_dump(by_alias=True)
    await db.commit()
    return payload


@router.post("/test-connection", response_model=TelemetryConnectionTestResponse)
async def test_telemetry_connection(
    payload: TelemetryConnectionTestRequest,
    _user: User = Depends(require_roles(SystemRoleEnum.admin, SystemRoleEnum.fleet_manager)),
    db: AsyncSession = Depends(get_db),
) -> TelemetryConnectionTestResponse:
    checked_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    if not _is_safe_telemetry_url(payload.endpoint_url):
        raise HTTPException(
            status_code=400,
            detail=(
                "Укажите корректный URL шлюза телематики ГЛОНАСС (https://... или http://...). "
                "Для локальных адресов (192.168.x.x / localhost) включите ALLOW_LOCAL_NETWORK_PROBES=true в backend/.env."
            ),
        )

    settings = get_settings()
    cfg = (await db.execute(select(SystemAdminConfigModel).where(SystemAdminConfigModel.id == 1))).scalar_one_or_none()
    token_env = (cfg.telemetry_sensors_config or {}).get("serverTokenEnvVar", "GLONASS_API_TOKEN") if cfg else "GLONASS_API_TOKEN"
    api_token = _resolve_env_secret(str(token_env), settings.glonass_api_token)

    headers: Dict[str, str] = {"User-Agent": "SpecialTech-ERP-Telemetry/1.6"}
    if api_token and payload.auth_mode == "bearer_token":
        headers["Authorization"] = f"Bearer {api_token}"
    elif api_token and payload.auth_mode == "api_key_header":
        hdr = payload.api_key_header.strip() or "X-API-Key"
        if _HEADER_NAME_RE.fullmatch(hdr):
            headers[hdr] = api_token

    try:
        async with httpx.AsyncClient(timeout=4.0, verify=payload.tls_verify, follow_redirects=False) as client:
            probe = await client.head(payload.endpoint_url.strip(), headers=headers)
            if probe.status_code == 405:
                probe = await client.get(payload.endpoint_url.strip(), headers=headers)
        reachable = probe.is_success or probe.status_code in (401, 403)
        auth_note = ""
        if probe.status_code in (401, 403):
            auth_note = " Сервер доступен, но требует валидный токен (проверьте переменную в backend/.env)."
        return TelemetryConnectionTestResponse(
            connected=reachable,
            checked_at=checked_at,
            status_code=probe.status_code,
            message=(
                f"Сервер ГЛОНАСС ({payload.provider.value}, {payload.protocol.value}, порт {payload.server_port}) "
                f"ответил HTTP {probe.status_code}.{auth_note} Интервал опроса: {payload.poll_interval_sec} сек."
            ),
        )
    except httpx.TimeoutException:
        return TelemetryConnectionTestResponse(
            connected=False,
            checked_at=checked_at,
            status_code=None,
            message=(
                f"Таймаут подключения к шлюзу ГЛОНАСС ({payload.endpoint_url}, порт {payload.server_port}). "
                "Проверьте доступность сервера, VPN и правила файрвола."
            ),
        )
    except httpx.ConnectError:
        return TelemetryConnectionTestResponse(
            connected=False,
            checked_at=checked_at,
            status_code=None,
            message=(
                f"Не удалось установить соединение с сервером ГЛОНАСС ({payload.endpoint_url}). "
                "Проверьте DNS-имя, порт, сертификат TLS или включите VPN."
            ),
        )
    except Exception:
        return TelemetryConnectionTestResponse(
            connected=False,
            checked_at=checked_at,
            status_code=None,
            message=(
                f"Шлюз телематики ({payload.provider.value} · {payload.protocol.value}) недоступен. "
                "Проверьте адрес, порт и сетевой доступ с сервера FastAPI."
            ),
        )


@router.put("/bindings/{equipment_id}", response_model=TelemetryEquipmentBinding)
async def upsert_telemetry_binding(
    equipment_id: str,
    payload: TelemetryEquipmentBinding,
    current_user: User = Depends(require_roles(SystemRoleEnum.admin, SystemRoleEnum.fleet_manager)),
    db: AsyncSession = Depends(get_db),
) -> TelemetryEquipmentBinding:
    eq = (await db.execute(select(Equipment).where(Equipment.id == equipment_id))).scalar_one_or_none()
    if not eq:
        raise HTTPException(status_code=404, detail="Техника не найдена")
    enforce_branch_scope(current_user, eq.branch_id)

    row = (
        await db.execute(select(EquipmentTelemetryBinding).where(EquipmentTelemetryBinding.equipment_id == equipment_id))
    ).scalar_one_or_none()
    if row:
        row.tracker_imei = payload.tracker_imei
        row.dut_enabled = payload.dut_enabled
        row.can_enabled = payload.can_enabled
        row.status = payload.status
        row.last_packet_at = datetime.now(timezone.utc)
    else:
        db.add(
            EquipmentTelemetryBinding(
                equipment_id=equipment_id,
                tracker_imei=payload.tracker_imei,
                dut_enabled=payload.dut_enabled,
                can_enabled=payload.can_enabled,
                status=payload.status,
                last_packet_at=datetime.now(timezone.utc),
            )
        )
    await db.commit()
    return payload


@router.post("/webhook")
async def ingest_telemetry_packet(
    payload: TelemetryWebhookPacket,
    x_telemetry_secret: Optional[str] = Header(default=None, alias="X-Telemetry-Secret"),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_optional_bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Ingest a telemetry packet authenticated via X-Telemetry-Secret OR admin/fleet_manager JWT."""
    settings = get_settings()
    configured_secret = settings.telemetry_webhook_secret.strip()
    authenticated_by_secret = False
    auth_user: Optional[User] = None

    if configured_secret and x_telemetry_secret:
        if hmac.compare_digest(x_telemetry_secret.strip(), configured_secret):
            authenticated_by_secret = True

    if not authenticated_by_secret:
        if not credentials or not credentials.credentials:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Требуется заголовок X-Telemetry-Secret или JWT-токен администратора/руководителя участка.",
            )
        token_data = decode_token(credentials.credentials)
        sub = token_data.get("sub")
        if not sub or token_data.get("type") != "access":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Недействительный токен.")
        try:
            user_id = int(sub)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Недействительный токен.") from exc
        auth_user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if not auth_user or not auth_user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Пользователь не найден или отключён.")
        if auth_user.role not in {SystemRoleEnum.admin, SystemRoleEnum.fleet_manager}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Отправка телематических пакетов разрешена только шлюзу (X-Telemetry-Secret), admin или fleet_manager.",
            )

    eq = (await db.execute(select(Equipment).where(Equipment.id == payload.equipment_id))).scalar_one_or_none()
    if not eq:
        raise HTTPException(status_code=404, detail="Единица техники не найдена")
    if auth_user is not None:
        enforce_branch_scope(auth_user, eq.branch_id)

    d = payload.doc_date or date.today()
    daily = (
        await db.execute(
            select(EquipmentTelemetryDaily).where(
                EquipmentTelemetryDaily.equipment_id == eq.id,
                EquipmentTelemetryDaily.doc_date == d,
            )
        )
    ).scalar_one_or_none()
    if daily:
        daily.can_engine_hours = payload.can_engine_hours
        daily.gps_mileage_km = payload.gps_mileage_km
        daily.dut_fuel_consumed_l = payload.dut_fuel_consumed_l
        daily.dut_fuel_drained_l = payload.dut_fuel_drained_l
        daily.idle_engine_minutes = payload.idle_engine_minutes
        daily.geofence_violations = payload.geofence_violations
    else:
        db.add(
            EquipmentTelemetryDaily(
                branch_id=eq.branch_id,
                equipment_id=eq.id,
                doc_date=d,
                can_engine_hours=payload.can_engine_hours,
                gps_mileage_km=payload.gps_mileage_km,
                dut_fuel_consumed_l=payload.dut_fuel_consumed_l,
                dut_fuel_drained_l=payload.dut_fuel_drained_l,
                idle_engine_minutes=payload.idle_engine_minutes,
                geofence_violations=payload.geofence_violations,
            )
        )

    cfg = (await db.execute(select(SystemAdminConfigModel).where(SystemAdminConfigModel.id == 1))).scalar_one_or_none()
    drain_threshold = float(str((cfg.telemetry_sensors_config or {}).get("fuelDrainThresholdLiters", 15.0))) if cfg else 15.0
    alert_created = False
    if payload.dut_fuel_drained_l >= drain_threshold:
        alert_created = True
        db.add(
            AnomalyAlert(
                id=f"ano-{uuid.uuid4().hex[:10]}",
                branch_id=eq.branch_id,
                equipment_id=eq.id,
                severity=AnomalySeverityEnum.critical,
                category=AnomalyCategoryEnum.fuel,
                title=f"ДУТ: подозрение на слив ГСМ ({payload.dut_fuel_drained_l} л)",
                description=f"По данным телематики зафиксировано падение уровня топлива на {payload.dut_fuel_drained_l} л.",
                equipment_name=f"[{eq.inventory_number}] {eq.name}",
                doc_date=d,
                impact_rubles=float(round_rub(payload.dut_fuel_drained_l * 65.0)),
            )
        )
        db.add(
            FuelAuditLog(
                branch_id=eq.branch_id,
                equipment_id=eq.id,
                doc_date=d,
                norm_liters=0.0,
                fact_liters=payload.dut_fuel_drained_l,
                deviation_rub=float(round_rub(payload.dut_fuel_drained_l * 65.0)),
                driver_notified=True,
                driver_reported=False,
            )
        )

    await db.commit()
    return {"ingested": True, "alertCreated": alert_created}
