from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


load_dotenv(override=False)


@dataclass(frozen=True, slots=True)
class AppConfig:
    app_env: str
    database_path: Path
    app_username: str
    app_password: str
    iol_username: str
    iol_password: str
    iol_base_url: str
    iol_ws_url: str
    engine_poll_seconds: float
    iol_request_timeout_seconds: float
    max_iol_tickers: int

    @property
    def production(self) -> bool:
        return self.app_env.lower() == "production"


def load_config() -> AppConfig:
    database_path = Path(os.getenv("DATABASE_PATH", "./data/byma_monitor.db"))
    return AppConfig(
        app_env=os.getenv("APP_ENV", "development"),
        database_path=database_path,
        app_username=os.getenv("APP_USERNAME", "admin"),
        app_password=os.getenv("APP_PASSWORD", ""),
        iol_username=os.getenv("IOL_USERNAME", ""),
        iol_password=os.getenv("IOL_PASSWORD", ""),
        iol_base_url=os.getenv("IOL_BASE_URL", "https://api.iolinversiones.com").rstrip("/"),
        iol_ws_url=os.getenv("IOL_WS_URL", "wss://stream-marketdata.invertironline.com"),
        engine_poll_seconds=max(1.0, float(os.getenv("ENGINE_POLL_SECONDS", "5"))),
        iol_request_timeout_seconds=max(
            3.0, float(os.getenv("IOL_REQUEST_TIMEOUT_SECONDS", "15"))
        ),
        max_iol_tickers=max(1, min(25, int(os.getenv("MAX_IOL_TICKERS", "25")))),
    )
