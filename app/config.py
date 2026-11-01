"""Environment configuration for the demo website server."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_path: Path
    verification_service_url: str
    verification_service_api_key: str
    corporate_client_id: str
    cookie_secure: bool = False
    session_seconds: int = 3600

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_path=Path(os.getenv("DEMO_DATABASE_PATH", "./demo.sqlite3")),
            verification_service_url=os.getenv("VERIFICATION_SERVICE_URL", "http://127.0.0.1:8000"),
            verification_service_api_key=os.getenv("VERIFICATION_SERVICE_API_KEY", ""),
            corporate_client_id=os.getenv("CORPORATE_CLIENT_ID", "demo-portal"),
            cookie_secure=os.getenv("DEMO_COOKIE_SECURE", "false").lower() == "true",
        )
