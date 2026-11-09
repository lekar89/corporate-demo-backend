"""Behavioral tests for the mock corporate website's trust boundary."""

import json
import hashlib
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.verification_client import VerificationClient, VerificationServiceError


class FakeVerificationService:
    def __init__(self):
        self.requests: dict[str, tuple[str, str]] = {}
        self.outcomes: dict[str, tuple[int, dict]] = {}
        self.reject_create = False

    def create(self, resource_label: str, session_ref: str) -> dict:
        if self.reject_create:
            raise VerificationServiceError("test failure")
        verification_id = str(uuid4())
        self.requests[verification_id] = (resource_label, session_ref)
        return {
            "verification_id": verification_id,
            "qr_payload": f"reauth:v1:{uuid4().hex}",
            "qr_expires_at": (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat(),
            "attempt_expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
        }

    def result(self, verification_id: str, session_ref: str) -> tuple[int, dict]:
        if verification_id not in self.outcomes:
            return 202, {"verification_id": verification_id, "state": "created"}
        return self.outcomes[verification_id]

    def finish(
        self,
        verification_id: str,
        *,
        identity: str = "match",
        liveness: str = "passed",
        duress_signal: str = "not_detected",
        subject_user_id: str = "employee-1",
    ) -> None:
        _, session_ref = self.requests[verification_id]
        self.outcomes[verification_id] = (
            200,
            {
                "verification_id": verification_id,
                "client_id": "demo-portal",
                "subject_user_id": subject_user_id,
                "session_ref": session_ref,
                "state": "completed",
                "identity": identity,
                "liveness": liveness,
                "duress_signal": duress_signal,
            },
        )


@pytest.fixture
def demo(tmp_path: Path):
    settings = Settings(
        database_path=tmp_path / "sessions.sqlite3",
        verification_service_url="http://verification.test",
        verification_service_api_key="test-corporate-key",
        corporate_client_id="demo-portal",
    )
    service = FakeVerificationService()
    with TestClient(create_app(settings, service)) as client:
        yield client, service


def begin(client: TestClient, employee_id: str = "employee-1") -> str:
    login = client.post("/api/sessions", json={"employee_id": employee_id})
    assert login.status_code == 201
    created = client.post(f"/api/employees/{employee_id}/verifications")
    assert created.status_code == 201
    return created.json()["verification_id"]


def test_pending_then_normal_result_releases_all_profiles(demo):
    client, service = demo
    listing = client.get("/api/employees")
    assert listing.status_code == 200
    assert list(listing.json()["employees"][0]) == ["id", "surname", "initials"]
    verification_id = begin(client)
    assert client.get("/api/employees/employee-1/profile").status_code == 403
    assert client.get(f"/api/verifications/{verification_id}/status").json() == {"status": "pending"}
    service.finish(verification_id)
    assert client.get(f"/api/verifications/{verification_id}/status").json() == {"status": "verified"}
    assert client.get("/api/employees/employee-1/profile").json()["position"] == "Керівниця відділу закупівель"
    assert client.get("/api/employees/employee-2/profile").json()["position"] == "Аналітик"
    assert client.delete("/api/sessions/current").status_code == 204
    assert client.get("/api/employees/employee-2/profile").status_code == 401


def test_verified_visitor_can_open_another_employees_selected_profile(demo):
    client, service = demo
    verification_id = begin(client, "employee-2")
    assert "Мельник" in service.requests[verification_id][0]
    assert client.get("/api/employees/employee-2/profile").status_code == 403
    service.finish(verification_id, subject_user_id="employee-1")
    assert client.get(f"/api/verifications/{verification_id}/status").json() == {"status": "verified"}
    assert client.get("/api/employees/employee-2/profile").json()["position"] == "Аналітик"
    assert client.get("/api/employees/employee-1/profile").json()["position"] == "Керівниця відділу закупівель"
    assert client.get("/api/sessions/current").json()["employee_id"] == "employee-2"


def test_any_enrolled_subject_can_unlock_all_profiles_after_match(demo):
    client, service = demo
    verification_id = begin(client, "employee-2")
    service.finish(verification_id, subject_user_id="12345")
    assert client.get(f"/api/verifications/{verification_id}/status").json() == {"status": "verified"}
    assert client.get("/api/employees/employee-2/profile").status_code == 200
    assert client.get("/api/employees/employee-1/profile").status_code == 200
    assert client.get("/api/employees/employee-3/profile").status_code == 200
    assert client.get("/api/employees/unknown/profile").status_code == 404


def test_unassessed_signal_does_not_block_confirmed_identity(demo, tmp_path):
    client, service = demo
    verification_id = begin(client, "employee-2")
    service.finish(verification_id, subject_user_id="12345", duress_signal="not_assessed")
    # A previous deployment may already have stored this completed result as failed.
    with sqlite3.connect(tmp_path / "sessions.sqlite3") as db:
        db.execute(
            "UPDATE sessions SET decision = 'failed' WHERE verification_id = ?",
            (verification_id,),
        )
    assert client.get(f"/api/verifications/{verification_id}/status").json() == {"status": "verified"}
    assert client.get("/api/sessions/current").json()["status"] == "verified"
    for employee_id in ("employee-1", "employee-2", "employee-3"):
        assert client.get(f"/api/employees/{employee_id}/profile").status_code == 200


def test_inconclusive_identity_still_cannot_unlock_profile(demo):
    client, service = demo
    verification_id = begin(client, "employee-2")
    service.finish(verification_id, subject_user_id="12345", identity="inconclusive")
    assert client.get(f"/api/verifications/{verification_id}/status").json() == {"status": "failed"}
    assert client.get("/api/employees/employee-2/profile").status_code == 403


def test_existing_demo_sessions_are_upgraded_without_retaining_old_access(tmp_path):
    database_path = tmp_path / "existing.sqlite3"
    with sqlite3.connect(database_path) as db:
        db.execute(
            """CREATE TABLE sessions (
                token_hash TEXT PRIMARY KEY, employee_id TEXT NOT NULL,
                session_ref TEXT NOT NULL UNIQUE, verification_id TEXT,
                decision TEXT NOT NULL DEFAULT 'locked', expires_at REAL NOT NULL
            )"""
        )
        db.execute(
            "INSERT INTO sessions (token_hash, employee_id, session_ref, verification_id, decision, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
            (hashlib.sha256(b"old-token").hexdigest(), "employee-2", "old-ref", "old-verification", "real", time.time() + 3600),
        )
    settings = Settings(
        database_path=database_path,
        verification_service_url="http://verification.test",
        verification_service_api_key="test-corporate-key",
        corporate_client_id="demo-portal",
    )
    with TestClient(create_app(settings, FakeVerificationService())) as client:
        client.cookies.set("demo_session", "old-token")
        assert client.get("/api/sessions/current").json()["status"] == "verification_required"
        assert client.get("/api/employees/employee-2/profile").status_code == 403
        verification_id = begin(client, "employee-2")
        assert client.get(f"/api/verifications/{verification_id}/status").json() == {"status": "pending"}
    with sqlite3.connect(database_path) as db:
        assert "subject_user_id" in {row[1] for row in db.execute("PRAGMA table_info(sessions)")}


def test_duress_has_same_visible_status_and_profile_shape(demo):
    client, service = demo
    verification_id = begin(client)
    service.finish(verification_id, duress_signal="detected")
    status = client.get(f"/api/verifications/{verification_id}/status")
    assert status.status_code == 200
    assert status.json() == {"status": "verified"}
    decoy = client.get("/api/employees/employee-1/profile").json()
    assert decoy["position"] == "Фахівчиня відділу закупівель"
    assert client.get("/api/employees/employee-2/profile").json()["position"] == "Молодший аналітик"
    assert set(decoy) == {"full_name", "position", "department", "email", "phone", "internal_note"}
    assert "duress" not in str(status.json()).lower()
    assert "decoy" not in str(decoy).lower()


@pytest.mark.parametrize(
    ("identity", "liveness", "duress_signal"),
    [
        ("no_match", "passed", "not_assessed"),
        ("match", "failed", "not_assessed"),
    ],
)
def test_negative_results_keep_profile_locked(demo, identity, liveness, duress_signal):
    client, service = demo
    verification_id = begin(client)
    service.finish(verification_id, identity=identity, liveness=liveness, duress_signal=duress_signal)
    assert client.get(f"/api/verifications/{verification_id}/status").json() == {"status": "failed"}
    assert client.get("/api/employees/employee-1/profile").status_code == 403


def test_new_details_request_relocks_profile_and_replaces_old_verification(demo):
    client, service = demo
    first_id = begin(client)
    service.finish(first_id)
    assert client.get(f"/api/verifications/{first_id}/status").json() == {"status": "verified"}
    second = client.post("/api/employees/employee-1/verifications")
    assert second.status_code == 201
    assert second.json()["verification_id"] != first_id
    assert client.get("/api/employees/employee-1/profile").status_code == 403
    assert client.get(f"/api/verifications/{first_id}/status").status_code == 404


def test_service_failure_and_wrong_result_context_fail_closed(demo):
    client, service = demo
    verification_id = begin(client)
    service.finish(verification_id)
    code, payload = service.outcomes[verification_id]
    payload["session_ref"] = "another-session"
    response = client.get(f"/api/verifications/{verification_id}/status")
    assert response.status_code == 503
    assert client.get("/api/employees/employee-1/profile").status_code == 403
    service.reject_create = True
    assert client.post("/api/employees/employee-1/verifications").status_code == 503
    assert client.get("/api/employees/employee-1/profile").status_code == 403


def test_expired_and_session_logout(demo):
    client, service = demo
    verification_id = begin(client)
    service.outcomes[verification_id] = (410, {})
    assert client.get(f"/api/verifications/{verification_id}/status").json() == {"status": "expired"}
    assert client.get("/api/employees/employee-1/profile").status_code == 403
    assert client.delete("/api/sessions/current").status_code == 204
    assert client.get("/api/sessions/current").status_code == 401


def test_result_cannot_be_reused_by_another_web_session(demo):
    first, service = demo
    verification_id = begin(first)
    with TestClient(first.app) as second:
        assert second.post("/api/sessions", json={"employee_id": "employee-1"}).status_code == 201
        service.finish(verification_id)
        assert second.get(f"/api/verifications/{verification_id}/status").status_code == 404
        assert second.get("/api/employees/employee-1/profile").status_code == 403
        assert first.get(f"/api/verifications/{verification_id}/status").json() == {"status": "verified"}
        assert second.get("/api/employees/employee-1/profile").status_code == 403


def test_real_http_client_uses_corporate_credential_and_session_reference(tmp_path):
    observed = []

    def answer(request: httpx.Request) -> httpx.Response:
        observed.append(request)
        if request.method == "POST":
            assert request.headers["Authorization"] == "Bearer private-test-key"
            assert request.url.path == "/v1/corporate/verifications"
            payload = json.loads(request.content)
            assert "expected_user_id" not in payload
            assert payload["resource_label"] == "Профіль: Мельник Іван Петрович"
            assert payload["session_ref"] == "session-ref"
            return httpx.Response(201, json={"verification_id": "v-1"})
        assert request.headers["Authorization"] == "Bearer private-test-key"
        assert request.headers["X-Session-Ref"] == "session-ref"
        assert request.url.path == "/v1/corporate/verifications/v-1/result"
        return httpx.Response(202, json={"verification_id": "v-1", "state": "created"})

    settings = Settings(
        database_path=tmp_path / "unused.sqlite3",
        verification_service_url="http://verification.test",
        verification_service_api_key="private-test-key",
        corporate_client_id="demo-portal",
    )
    gateway = VerificationClient(settings, transport=httpx.MockTransport(answer))
    assert gateway.create("Профіль: Мельник Іван Петрович", "session-ref") == {"verification_id": "v-1"}
    assert gateway.result("v-1", "session-ref")[0] == 202
    assert len(observed) == 2
