"""PostgreSQL 17 integration tests covering auth, branch isolation, RBAC, 5-link shifts, and closing docs.

Requires TEST_DATABASE_URL pointing to a seeded test copy of buildingmachinedb and test credentials via env vars:
  TEST_ADMIN_EMAIL / TEST_ADMIN_PASSWORD
  TEST_FM_MSK_EMAIL / TEST_FM_MSK_PASSWORD
  TEST_DRIVER_EMAIL / TEST_DRIVER_PASSWORD
"""

from __future__ import annotations

import os
from datetime import date

import pytest

pytestmark = pytest.mark.integration


async def _login(client, email: str, password: str) -> dict:
    resp = await client.post("/api/v1/auth/login", json={"username": email, "password": password})
    assert resp.status_code == 200, f"Login failed for {email}: {resp.status_code} {resp.text}"
    return resp.json()


def _require_cred(email_env: str, pass_env: str) -> tuple[str, str]:
    email = os.getenv(email_env, "").strip()
    pwd = os.getenv(pass_env, "").strip()
    if not email or not pwd:
        pytest.skip(f"Задайте {email_env} и {pass_env} для запуска интеграционного теста")
    return email, pwd


async def test_health_probes_and_request_id(api_client) -> None:
    live = await api_client.get("/api/v1/health/live", headers={"X-Request-ID": "ci-probe-01"})
    assert live.status_code == 200
    assert live.json()["status"] == "alive"
    assert live.headers.get("X-Request-ID") == "ci-probe-01"

    ready = await api_client.get("/api/v1/health/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    assert ready.json()["database"] == "connected"
    assert ready.headers.get("X-Request-ID")


async def test_auth_wrong_password_refresh_rotation_and_logout(api_client) -> None:
    email, password = _require_cred("TEST_ADMIN_EMAIL", "TEST_ADMIN_PASSWORD")

    bad = await api_client.post("/api/v1/auth/login", json={"email": email, "password": "wrong-password-xyz"})
    assert bad.status_code == 401

    tokens = await _login(api_client, email, password)
    first_refresh = tokens["refreshToken"]

    # Refresh rotates token (one-time use)
    refreshed = await api_client.post("/api/v1/auth/refresh", json={"refreshToken": first_refresh})
    assert refreshed.status_code == 200
    new_tokens = refreshed.json()
    assert new_tokens["refreshToken"] != first_refresh

    # Reusing already rotated token must fail and revoke user sessions
    reuse = await api_client.post("/api/v1/auth/refresh", json={"refreshToken": first_refresh})
    assert reuse.status_code == 401

    # Fresh login + explicit logout revokes refresh token
    fresh = await _login(api_client, email, password)
    logout_resp = await api_client.post(
        "/api/v1/auth/logout",
        json={"refreshToken": fresh["refreshToken"]},
        headers={"Authorization": f"Bearer {fresh['accessToken']}"},
    )
    assert logout_resp.status_code == 200
    after_logout = await api_client.post("/api/v1/auth/refresh", json={"refreshToken": fresh["refreshToken"]})
    assert after_logout.status_code == 401


async def test_deactivated_user_cannot_login(api_client) -> None:
    email, password = _require_cred("TEST_DISABLED_EMAIL", "TEST_DISABLED_PASSWORD")
    resp = await api_client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code in (401, 403)


async def test_branch_isolation_contour_a(api_client) -> None:
    email, password = _require_cred("TEST_FM_MSK_EMAIL", "TEST_FM_MSK_PASSWORD")
    tokens = await _login(api_client, email, password)
    headers = {"Authorization": f"Bearer {tokens['accessToken']}"}

    # Fleet manager of Moscow branch must not access Kazan branch equipment or deals
    forbidden = await api_client.get("/api/v1/fleet/equipment?branch_id=branch-kzn", headers=headers)
    assert forbidden.status_code == 403

    forbidden_crm = await api_client.get("/api/v1/crm/deals/kanban?branch_id=branch-kzn", headers=headers)
    assert forbidden_crm.status_code == 403


async def test_driver_rbac_restrictions(api_client) -> None:
    email, password = _require_cred("TEST_DRIVER_EMAIL", "TEST_DRIVER_PASSWORD")
    tokens = await _login(api_client, email, password)
    headers = {"Authorization": f"Bearer {tokens['accessToken']}"}

    assert (await api_client.get("/api/v1/customers", headers=headers)).status_code == 403
    assert (await api_client.get("/api/v1/integrations/1c/sync-logs", headers=headers)).status_code == 403
    assert (
        await api_client.post(
            "/api/v1/exchange/excel/import",
            data={"mode": "merge", "branch_id": "branch-msk"},
            files={"file": ("test.xlsx", b"PK\x03\x04", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            headers=headers,
        )
    ).status_code == 403
    assert (await api_client.patch("/api/v1/ai/anomalies/ano-nonexistent/resolve", headers=headers)).status_code == 403


async def test_cross_branch_fuel_transfer_blocked(api_client) -> None:
    email, password = _require_cred("TEST_ADMIN_EMAIL", "TEST_ADMIN_PASSWORD")
    tokens = await _login(api_client, email, password)
    headers = {"Authorization": f"Bearer {tokens['accessToken']}"}

    msk_eq = (await api_client.get("/api/v1/fleet/equipment?branch_id=branch-msk", headers=headers)).json()
    kzn_eq = (await api_client.get("/api/v1/fleet/equipment?branch_id=branch-kzn", headers=headers)).json()
    if not msk_eq or not kzn_eq:
        pytest.skip("В тестовой БД должны быть единицы техники на участках branch-msk и branch-kzn")

    resp = await api_client.post(
        "/api/v1/timesheets/shifts",
        json={
            "branchId": "branch-msk",
            "equipmentId": msk_eq[0]["id"],
            "operatorName": "Тест Машинист",
            "siteName": "Тестовый объект",
            "date": date.today().isoformat(),
            "startHours": 100.0,
            "endHours": 108.0,
            "fuelLitersAdded": 50.0,
            "paymentCategory": "fuel_for_equipment",
            "paymentTargetEquipmentId": kzn_eq[0]["id"],
        },
        headers=headers,
    )
    assert resp.status_code == 422


async def test_closing_docs_whole_rubles_vat(api_client) -> None:
    email, password = _require_cred("TEST_ADMIN_EMAIL", "TEST_ADMIN_PASSWORD")
    tokens = await _login(api_client, email, password)
    headers = {"Authorization": f"Bearer {tokens['accessToken']}"}

    docs_resp = await api_client.get("/api/v1/closing-docs", headers=headers)
    assert docs_resp.status_code == 200
    for doc in docs_resp.json():
        assert float(doc["totalAmountRub"]).is_integer()
        assert float(doc["vatAmountRub"]).is_integer()
        if doc.get("accountingSubject") == "ip_specialtechnica":
            assert doc["vatAmountRub"] == 0
