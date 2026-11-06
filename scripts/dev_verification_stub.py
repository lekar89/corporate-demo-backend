"""Local-only verification-service substitute for exercising the demo UI.

Start on 127.0.0.1:8000. No biometric checks are performed here.
"""

import os
import secrets
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

CORPORATE_KEY = os.getenv("DEMO_STUB_CORPORATE_KEY", "local-demo-key")
CONTROL_KEY = os.getenv("DEMO_STUB_CONTROL_KEY", "local-control-key")
CLIENT_ID = os.getenv("DEMO_STUB_CLIENT_ID", "demo-portal")

app = FastAPI(title="Local Verification Stub", version="0.1.0")
records: dict[str, dict] = {}
record_lock = Lock()


class CreateRequest(BaseModel):
    session_ref: str = Field(min_length=1)
    resource_label: str = Field(min_length=1)


class ResolveRequest(BaseModel):
    outcome: Literal["success", "failed", "duress"]
    subject_user_id: str = Field(default="employee-1", min_length=1)


def require_corporate(authorization: str | None) -> None:
    if authorization != f"Bearer {CORPORATE_KEY}":
        raise HTTPException(401, "Corporate credential is required")


def require_control(x_demo_key: str | None) -> None:
    if x_demo_key != CONTROL_KEY:
        raise HTTPException(401, "Demo control key is required")


@app.post("/v1/corporate/verifications", status_code=201)
def create_verification(data: CreateRequest, authorization: str | None = Header(default=None)) -> dict:
    require_corporate(authorization)
    now = datetime.now(timezone.utc)
    verification_id = str(uuid4())
    with record_lock:
        for record in records.values():
            if record["session_ref"] == data.session_ref and record["state"] == "created":
                record["state"] = "expired"
        records[verification_id] = {
            "verification_id": verification_id,
            "resource_label": data.resource_label,
            "session_ref": data.session_ref,
            "state": "created",
            "qr_expires_at": now + timedelta(minutes=2),
            "attempt_expires_at": now + timedelta(minutes=5),
            "result": None,
            "created_at": now,
        }
    return {
        "verification_id": verification_id,
        "state": "created",
        "qr_payload": f"reauth:v1:{secrets.token_urlsafe(32)}",
        "qr_expires_at": (now + timedelta(minutes=2)).isoformat(),
        "attempt_expires_at": (now + timedelta(minutes=5)).isoformat(),
    }


@app.get("/v1/corporate/verifications/{verification_id}/result", response_model=None)
def get_result(
    verification_id: UUID,
    authorization: str | None = Header(default=None),
    x_session_ref: str | None = Header(default=None),
) -> JSONResponse | dict:
    require_corporate(authorization)
    with record_lock:
        record = records.get(str(verification_id))
        if record is None or record["session_ref"] != x_session_ref:
            raise HTTPException(404, "Verification not found")
        if record["state"] == "expired":
            raise HTTPException(410, "Verification expired")
        if record["result"] is not None:
            return record["result"]
        if datetime.now(timezone.utc) >= record["qr_expires_at"]:
            record["state"] = "expired"
            raise HTTPException(410, "Verification expired")
        return JSONResponse(
            status_code=202,
            content={
                "verification_id": str(verification_id),
                "state": "created",
                "retry_after_seconds": 2,
            },
        )


@app.get("/demo/verifications")
def list_verifications(x_demo_key: str | None = Header(default=None)) -> dict:
    require_control(x_demo_key)
    with record_lock:
        items = [
            {
                "verification_id": record["verification_id"],
                "resource_label": record["resource_label"],
                "state": record["state"],
            }
            for record in sorted(records.values(), key=lambda item: item["created_at"], reverse=True)
        ]
    return {"verifications": items}


@app.post("/demo/verifications/{verification_id}/resolve")
def resolve_verification(
    verification_id: UUID,
    data: ResolveRequest,
    x_demo_key: str | None = Header(default=None),
) -> dict[str, str]:
    require_control(x_demo_key)
    with record_lock:
        record = records.get(str(verification_id))
        if record is None:
            raise HTTPException(404, "Verification not found")
        if record["state"] != "created":
            raise HTTPException(409, "Verification is no longer pending")
        if datetime.now(timezone.utc) >= record["qr_expires_at"]:
            record["state"] = "expired"
            raise HTTPException(410, "Verification expired")
        identity = "no_match" if data.outcome == "failed" else "match"
        record["result"] = {
            "verification_id": record["verification_id"],
            "client_id": CLIENT_ID,
            "subject_user_id": data.subject_user_id,
            "session_ref": record["session_ref"],
            "state": "completed",
            "identity": identity,
            "liveness": "passed",
            "liveness_basis": "device_report",
            "duress_signal": "detected" if data.outcome == "duress" else (
                "not_assessed" if data.outcome == "failed" else "not_detected"
            ),
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
        record["state"] = "completed"
    return {"state": "completed"}
