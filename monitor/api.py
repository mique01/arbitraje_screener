from __future__ import annotations

import asyncio
import base64
import csv
import io
import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from monitor.config import load_config
from monitor.engine import MonitorEngine
from monitor.storage import Repository


config = load_config()
repository = Repository(config.database_path)
engine = MonitorEngine(config, repository)
static_dir = Path(__file__).resolve().parent / "static"


def _basic_valid(header: str | None) -> bool:
    if not config.app_password:
        return not config.production
    if not header or not header.startswith("Basic "):
        return False
    try:
        decoded = base64.b64decode(header.split(" ", 1)[1]).decode("utf-8")
        username, password = decoded.split(":", 1)
    except (ValueError, UnicodeDecodeError):
        return False
    return secrets.compare_digest(username, config.app_username) and secrets.compare_digest(
        password, config.app_password
    )


class BasicAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path == "/health":
            return await call_next(request)
        if not _basic_valid(request.headers.get("authorization")):
            return Response(
                "Autenticación requerida",
                status_code=401,
                headers={"WWW-Authenticate": 'Basic realm="BYMA Arbitrage Monitor"'},
            )
        return await call_next(request)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if config.production and not config.app_password:
        raise RuntimeError("APP_PASSWORD es obligatorio en producción")
    await engine.start()
    try:
        yield
    finally:
        await engine.stop()


app = FastAPI(
    title="BYMA Arbitrage Monitor",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan,
)
app.add_middleware(BasicAuthMiddleware)
app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/health")
def health() -> dict[str, Any]:
    status = repository.engine_status()
    return {"status": "ok", "engine": status.get("state", "STARTING")}


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(static_dir / "index.html")


@app.get("/api/dashboard")
def dashboard() -> dict[str, Any]:
    settings = repository.get_settings()
    return {
        "engine": repository.engine_status(),
        "screener": engine.screener(),
        "stats": repository.dashboard_stats(),
        "settings": settings.as_json(),
        "credentials_available": engine.credentials_available(),
        "watchlists": repository.list_watchlists(),
    }


@app.get("/api/settings")
def get_settings() -> dict[str, Any]:
    return repository.get_settings().as_json()


@app.put("/api/settings")
async def put_settings(payload: dict[str, Any]) -> dict[str, Any]:
    updated = repository.update_settings(payload)
    engine.request_restart()
    return updated


@app.post("/api/session/iol")
async def connect_iol(payload: dict[str, Any]) -> dict[str, Any]:
    username = str(payload.get("username") or "").strip()
    password = str(payload.get("password") or "")
    if not username or not password:
        raise HTTPException(status_code=422, detail="Ingresá usuario y contraseña de IOL")
    engine.set_iol_credentials(username, password)
    repository.update_settings({"data_source": "iol"})
    return {"ok": True, "message": "Credenciales recibidas en memoria; conectando a IOL"}


@app.delete("/api/session/iol")
async def disconnect_iol() -> dict[str, Any]:
    engine.clear_iol_credentials()
    repository.update_settings({"data_source": "synthetic"})
    return {"ok": True, "message": "Sesión IOL eliminada de memoria"}


@app.get("/api/watchlists")
def list_watchlists() -> list[dict[str, Any]]:
    return repository.list_watchlists()


@app.post("/api/watchlists")
async def create_watchlist(payload: dict[str, Any]) -> dict[str, Any]:
    result = repository.save_watchlist(payload)
    engine.request_restart()
    return result


@app.put("/api/watchlists/{watchlist_id}")
async def update_watchlist(watchlist_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = repository.save_watchlist(payload, watchlist_id)
    except StopIteration as exc:
        raise HTTPException(status_code=404, detail="Watchlist no encontrada") from exc
    engine.request_restart()
    return result


@app.delete("/api/watchlists/{watchlist_id}")
async def delete_watchlist(watchlist_id: str) -> dict[str, bool]:
    if not repository.delete_watchlist(watchlist_id):
        raise HTTPException(status_code=404, detail="Watchlist no encontrada")
    engine.request_restart()
    return {"ok": True}


@app.get("/api/opportunities")
def opportunities(limit: int = 200) -> list[dict[str, Any]]:
    return repository.list_opportunities(min(max(limit, 1), 1000))


@app.get("/api/trades")
def trades(limit: int = 300) -> list[dict[str, Any]]:
    return repository.list_trades(min(max(limit, 1), 1000))


@app.get("/api/scenarios")
def scenarios() -> list[dict[str, Any]]:
    return repository.scenarios()


@app.get("/api/stats")
def stats() -> dict[str, Any]:
    return repository.dashboard_stats()


@app.get("/api/export/{kind}.csv")
def export_csv(kind: str) -> StreamingResponse:
    try:
        fields, rows = repository.export_rows(kind)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction="ignore")
    if fields:
        writer.writeheader()
        writer.writerows(rows)
    filename = f"byma-{kind}.csv"
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    if not _basic_valid(websocket.headers.get("authorization")):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    queue = engine.subscribe()
    try:
        await websocket.send_json({"type": "connected"})
        while True:
            try:
                message = await asyncio.wait_for(queue.get(), timeout=20)
            except asyncio.TimeoutError:
                message = {"type": "heartbeat"}
            await websocket.send_json(message)
    except WebSocketDisconnect:
        pass
    finally:
        engine.unsubscribe(queue)
