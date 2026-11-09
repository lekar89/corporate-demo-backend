"""HTTP API of the mock corporate website, separate from the verification service."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.mock_data import EMPLOYEES, public_employee
from app.store import Session, SessionStore
from app.verification_client import VerificationClient, VerificationServiceError

COOKIE_NAME = "demo_session"


class StartSession(BaseModel):
    employee_id: str


class CreatedVerification(BaseModel):
    verification_id: UUID
    qr_payload: str
    qr_expires_at: datetime
    attempt_expires_at: datetime


class PendingResult(BaseModel):
    verification_id: UUID
    state: Literal["created", "claimed", "processing"]


class CompletedResult(BaseModel):
    verification_id: UUID
    client_id: str
    subject_user_id: str
    session_ref: str
    state: Literal["completed"]
    identity: Literal["match", "no_match", "inconclusive"]
    liveness: Literal["passed", "failed", "inconclusive"]
    duress_signal: Literal["detected", "not_detected", "not_assessed"]


def create_app(
    settings: Settings | None = None,
    verification_client: VerificationClient | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    store = SessionStore(settings.database_path)
    service = verification_client or VerificationClient(settings)
    app = FastAPI(title="Mock Corporate Website Backend", version="0.1.0")

    @app.middleware("http")
    async def no_cache(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    def current_session(request: Request) -> Session:
        session = store.get(request.cookies.get(COOKIE_NAME))
        if session is None:
            raise HTTPException(401, "Demo session is required")
        return session

    def require_employee(session: Session, employee_id: str) -> None:
        if session.employee_id != employee_id:
            raise HTTPException(403, "This profile is not associated with the session")

    def gateway_error() -> HTTPException:
        return HTTPException(503, "Verification service is unavailable")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/employees")
    def list_employees() -> dict[str, list[dict[str, str]]]:
        return {"employees": [public_employee(item) for item in EMPLOYEES.values()]}

    @app.post("/api/sessions", status_code=201)
    def start_session(data: StartSession, request: Request, response: Response) -> dict[str, str]:
        if data.employee_id not in EMPLOYEES:
            raise HTTPException(404, "Employee not found")
        store.delete(request.cookies.get(COOKIE_NAME))
        token = store.create(data.employee_id, settings.session_seconds)
        response.set_cookie(
            COOKIE_NAME,
            token,
            max_age=settings.session_seconds,
            httponly=True,
            samesite="strict",
            secure=settings.cookie_secure,
            path="/",
        )
        return {"employee_id": data.employee_id}

    @app.get("/api/sessions/current")
    def get_session(request: Request) -> dict[str, str]:
        session = current_session(request)
        return {
            "employee_id": session.employee_id,
            "status": "verified" if session.decision in ("real", "decoy") and session.subject_user_id else "verification_required",
        }

    @app.delete("/api/sessions/current", status_code=204)
    def end_session(request: Request, response: Response) -> None:
        store.delete(request.cookies.get(COOKIE_NAME))
        response.delete_cookie(COOKIE_NAME, path="/")

    @app.post("/api/employees/{employee_id}/verifications", status_code=201)
    def create_verification(employee_id: str, request: Request) -> dict:
        session = current_session(request)
        require_employee(session, employee_id)
        # Lock first. A failed service call must never leave old profile access open.
        store.lock(session)
        try:
            target_name = EMPLOYEES[employee_id]["profile"]["full_name"]
            created = CreatedVerification.model_validate(
                service.create(f"Профіль: {target_name}", session.session_ref)
            )
        except (VerificationServiceError, ValidationError):
            raise gateway_error() from None
        store.attach_verification(session, str(created.verification_id))
        return created.model_dump(mode="json")

    @app.get("/api/verifications/{verification_id}/status")
    def verification_status(verification_id: str, request: Request) -> dict[str, str]:
        session = current_session(request)
        if session.verification_id != verification_id:
            raise HTTPException(404, "Verification not found")
        if session.decision in ("real", "decoy") and session.subject_user_id:
            return {"status": "verified"}
        if session.decision == "expired":
            return {"status": "expired"}

        try:
            code, payload = service.result(verification_id, session.session_ref)
        except VerificationServiceError:
            raise gateway_error() from None

        if code == 410:
            if not store.set_decision(session, verification_id, "expired"):
                raise HTTPException(404, "Verification not found")
            return {"status": "expired"}

        try:
            if code == 202:
                pending = PendingResult.model_validate(payload)
                if str(pending.verification_id) != verification_id:
                    raise ValueError("Result belongs to another verification")
                return {"status": "pending"}
            result = CompletedResult.model_validate(payload)
            if (
                str(result.verification_id) != verification_id
                or result.client_id != settings.corporate_client_id
                or result.session_ref != session.session_ref
            ):
                raise ValueError("Result context does not match this session")
        except (ValidationError, ValueError):
            raise gateway_error() from None

        if result.identity == "match" and result.liveness == "passed":
            # An unassessed optional signal does not undo a confirmed identity.
            # A detected signal still selects the decoy profile values.
            decision = "decoy" if result.duress_signal == "detected" else "real"
        else:
            decision = "failed"
        subject_user_id = result.subject_user_id if decision in ("real", "decoy") else None
        if not store.set_decision(session, verification_id, decision, subject_user_id):
            raise HTTPException(404, "Verification not found")
        return {"status": "verified" if decision in ("real", "decoy") else "failed"}

    @app.get("/api/employees/{employee_id}/profile")
    def get_profile(employee_id: str, request: Request) -> dict[str, str]:
        session = current_session(request)
        if employee_id not in EMPLOYEES:
            raise HTTPException(404, "Employee not found")
        # A successful verification grants this web session access to every
        # fictional profile, regardless of the enrolled subject's external ID.
        if session.decision not in ("real", "decoy") or not session.subject_user_id:
            raise HTTPException(403, "Verification is required")
        field = "decoy_profile" if session.decision == "decoy" else "profile"
        return EMPLOYEES[employee_id][field].copy()

    return app


app = create_app()
