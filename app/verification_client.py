"""Server-to-server client for the existing verification service contract."""

import httpx

from app.config import Settings


class VerificationServiceError(Exception):
    """The verification service cannot provide a usable response."""


class VerificationClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        self.settings = settings
        self.transport = transport

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        if not self.settings.verification_service_api_key:
            raise VerificationServiceError("Corporate API credential is not configured")
        headers = kwargs.pop("headers", {})
        headers["Authorization"] = f"Bearer {self.settings.verification_service_api_key}"
        try:
            with httpx.Client(
                base_url=self.settings.verification_service_url,
                timeout=5,
                transport=self.transport,
            ) as client:
                return client.request(method, path, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise VerificationServiceError("Verification service is unavailable") from exc

    def create(self, employee_id: str, session_ref: str) -> dict:
        response = self._request(
            "POST",
            "/v1/corporate/verifications",
            json={
                "expected_user_id": employee_id,
                "session_ref": session_ref,
                "resource_label": "Профіль співробітника",
            },
        )
        if response.status_code != 201:
            raise VerificationServiceError("Verification request was rejected")
        try:
            return response.json()
        except ValueError as exc:
            raise VerificationServiceError("Invalid verification response") from exc

    def result(self, verification_id: str, session_ref: str) -> tuple[int, dict]:
        response = self._request(
            "GET",
            f"/v1/corporate/verifications/{verification_id}/result",
            headers={"X-Session-Ref": session_ref},
        )
        if response.status_code == 410:
            return 410, {}
        if response.status_code not in (200, 202):
            raise VerificationServiceError("Verification result is unavailable")
        try:
            return response.status_code, response.json()
        except ValueError as exc:
            raise VerificationServiceError("Invalid verification response") from exc
