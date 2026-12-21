"""TravelBrain FastAPI Server — Multi-Agent AI Travel Planner."""

from __future__ import annotations

import asyncio
import json
import logging
import traceback
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from src.agents.clarify_agent import analyze_clarification
from src.clients.cache import cache
from src.clients.llm import verify_provider_key
from src.clients.storage import db_stats, delete_trip, get_trip, list_trips
from src.tools.currency import get_exchange_rates
from src.tools.geo_weather import reverse_geocode
from src.config.session import (
    SESSION_COOKIE,
    SESSION_TTL_SECONDS,
    clear_session_creds,
    credential_status,
    get_session_creds,
    new_session_id,
    update_session_creds,
    use_credentials,
)
from src.config.settings import HOST, PORT, RELOAD
from src.graph.runner import run_travel_agent, stream_travel_agent

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
logger = logging.getLogger("travelbrain.app")

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR / "frontend"

app = FastAPI(
    title="TravelBrain AI",
    description="LangGraph Multi-Agent AI Travel Planner with Live Weather & Streaming UI",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_no_cache_for_ui(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, max-age=0"
    return response

app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(FRONTEND_DIR / "templates"))


class TravelRequest(BaseModel):
    message: str
    trip_id: str | None = None
    builder_hints: dict[str, Any] | None = None
    user_location: dict[str, Any] | None = None


class ReverseGeoRequest(BaseModel):
    lat: float
    lon: float


class ClarifyRequest(BaseModel):
    message: str
    user_location: dict[str, Any] | None = None


class ConfigRequest(BaseModel):
    preferred_provider: str | None = None
    openrouter_api_key: str | None = None
    openrouter_model: str | None = None
    openrouter_web_search: bool | None = None
    google_api_key: str | None = None
    groq_api_key: str | None = None
    openai_api_key: str | None = None
    tavily_api_key: str | None = None
    aviationstack_api_key: str | None = None
    openweather_api_key: str | None = None
    gemini_model: str | None = None
    groq_model: str | None = None
    openai_model: str | None = None
    verify: bool = False


def _session_id(request: Request) -> str | None:
    return request.cookies.get(SESSION_COOKIE)


def _set_cookie(response: Response, sid: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        sid,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
    )


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse(request=request, name="index.html", context={})


@app.get("/health")
async def health(request: Request):
    creds = get_session_creds(_session_id(request))
    with use_credentials(creds):
        status = credential_status()
    return {
        "status": "ok",
        "service": "TravelBrain Multi-Agent AI Travel Planner",
        "ready": status["ready"],
        "active_provider": status["active_provider"],
        "active_provider_label": status["active_provider_label"],
        "active_model": status["active_model"],
        "live_weather": status["live_weather"],
        "database": db_stats(),
        "cache": cache.stats(),
    }


@app.get("/api/config")
async def read_config(request: Request):
    creds = get_session_creds(_session_id(request))
    with use_credentials(creds):
        return JSONResponse(content=credential_status())


@app.post("/api/config")
async def write_config(request: Request, body: ConfigRequest):
    sid = _session_id(request) or new_session_id()
    errors: dict[str, str] = {}

    if body.verify:
        if body.openrouter_api_key and body.openrouter_api_key.strip():
            ok, msg = verify_provider_key("openrouter", body.openrouter_api_key, body.openrouter_model or "")
            if not ok:
                errors["openrouter_api_key"] = msg
        if body.google_api_key and body.google_api_key.strip():
            ok, msg = verify_provider_key("gemini", body.google_api_key, body.gemini_model or "")
            if not ok:
                errors["google_api_key"] = msg
        if body.groq_api_key and body.groq_api_key.strip():
            ok, msg = verify_provider_key("groq", body.groq_api_key, body.groq_model or "")
            if not ok:
                errors["groq_api_key"] = msg
        if body.openai_api_key and body.openai_api_key.strip():
            ok, msg = verify_provider_key("openai", body.openai_api_key, body.openai_model or "")
            if not ok:
                errors["openai_api_key"] = msg

    if errors:
        resp = JSONResponse(status_code=400, content={"success": False, "errors": errors})
        _set_cookie(resp, sid)
        return resp

    creds = update_session_creds(
        sid,
        {
            "PREFERRED_PROVIDER": body.preferred_provider,
            "OPENROUTER_API_KEY": body.openrouter_api_key,
            "OPENROUTER_MODEL": body.openrouter_model,
            "OPENROUTER_WEB_SEARCH": (
                ("true" if body.openrouter_web_search else "false")
                if body.openrouter_web_search is not None
                else None
            ),
            "GOOGLE_API_KEY": body.google_api_key,
            "GROQ_API_KEY": body.groq_api_key,
            "OPENAI_API_KEY": body.openai_api_key,
            "TAVILY_API_KEY": body.tavily_api_key,
            "AVIATIONSTACK_API_KEY": body.aviationstack_api_key,
            "OPENWEATHER_API_KEY": body.openweather_api_key,
            "GEMINI_MODEL": body.gemini_model,
            "GROQ_MODEL": body.groq_model,
            "OPENAI_MODEL": body.openai_model,
        },
    )
    with use_credentials(creds):
        payload = {"success": True, **credential_status()}
    resp = JSONResponse(content=payload)
    _set_cookie(resp, sid)
    return resp


@app.delete("/api/config")
async def reset_config(request: Request):
    clear_session_creds(_session_id(request))
    with use_credentials(None):
        return JSONResponse(content={"success": True, **credential_status()})


# ---- Trips CRUD ----

@app.get("/api/trips")
async def api_list_trips(q: str = Query(default=""), limit: int = Query(default=40, ge=1, le=100)):
    return {"trips": list_trips(limit=limit, search=q)}


@app.get("/api/trips/{trip_id}")
async def api_get_trip(trip_id: str):
    trip = get_trip(trip_id)
    if not trip:
        return JSONResponse(status_code=404, content={"success": False, "error": "Trip not found"})
    return {"success": True, "trip": trip}


@app.delete("/api/trips/{trip_id}")
async def api_delete_trip(trip_id: str):
    deleted = delete_trip(trip_id)
    if not deleted:
        return JSONResponse(status_code=404, content={"success": False, "error": "Trip not found"})
    return {"success": True}


# ---- Live Location & Smart Clarifying Questions ----

@app.get("/api/currency/rates")
async def api_currency_rates():
    data = await asyncio.to_thread(get_exchange_rates)
    return JSONResponse(content=data)


@app.post("/api/location/reverse")
async def api_reverse_location(body: ReverseGeoRequest):
    if not (-90 <= body.lat <= 90 and -180 <= body.lon <= 180):
        return JSONResponse(status_code=400, content={"success": False, "error": "Invalid coordinates"})
    loc = await asyncio.to_thread(reverse_geocode, body.lat, body.lon)
    if not loc:
        return JSONResponse(status_code=404, content={"success": False, "error": "Could not resolve location"})
    return {"success": True, "location": loc}


@app.post("/api/travel/clarify")
async def api_travel_clarify(request: Request, body: ClarifyRequest):
    msg = (body.message or "").strip()
    if not msg:
        return JSONResponse(status_code=400, content={"success": False, "error": "Please describe your trip."})
    creds = get_session_creds(_session_id(request))

    def _run():
        with use_credentials(creds):
            return analyze_clarification(msg, user_location=body.user_location)

    result = await asyncio.to_thread(_run)
    return JSONResponse(content={"success": True, **result})


# ---- Multi-Agent Planning ----

@app.post("/api/travel")
async def api_travel(request: Request, body: TravelRequest):
    msg = (body.message or "").strip()
    if not msg:
        return JSONResponse(status_code=400, content={"success": False, "error": "Please describe your trip."})
    creds = get_session_creds(_session_id(request))
    try:
        def _run():
            with use_credentials(creds):
                return run_travel_agent(
                    msg,
                    trip_id=body.trip_id,
                    builder_hints=body.builder_hints,
                    user_location=body.user_location,
                )

        result = await asyncio.to_thread(_run)
        return JSONResponse(content=result)
    except Exception as exc:
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"success": False, "error": str(exc)})


@app.post("/api/travel/stream")
async def api_travel_stream(request: Request, body: TravelRequest):
    msg = (body.message or "").strip()
    if not msg:
        return JSONResponse(status_code=400, content={"success": False, "error": "Please describe your trip."})

    creds = get_session_creds(_session_id(request))
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    def _producer() -> None:
        try:
            with use_credentials(creds):
                for event in stream_travel_agent(
                    msg,
                    trip_id=body.trip_id,
                    builder_hints=body.builder_hints,
                    user_location=body.user_location,
                ):
                    loop.call_soon_threadsafe(queue.put_nowait, event)
        except Exception as exc:
            traceback.print_exc()
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"event": "error", "data": {"message": str(exc)}},
            )
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    async def _event_gen():
        producer_task = asyncio.create_task(asyncio.to_thread(_producer))
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                ev_type = item.get("event", "message")
                ev_data = json.dumps(item.get("data", {}), ensure_ascii=False)
                yield f"event: {ev_type}\ndata: {ev_data}\n\n"
        finally:
            await producer_task

    return StreamingResponse(
        _event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/favicon.ico")
async def favicon():
    return Response(status_code=204)


if __name__ == "__main__":
    uvicorn.run("app:app", host=HOST, port=PORT, reload=RELOAD)
