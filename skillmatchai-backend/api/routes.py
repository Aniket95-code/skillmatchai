"""API routes, authentication dependency, sliding-window rate limiter, and SSE streaming."""

from __future__ import annotations

import hmac
import json
import logging
import time
from collections import defaultdict, deque

from urllib.parse import parse_qs

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import Response, StreamingResponse

from config import settings
from . import calling_agent, storage
from .schemas import (
    AllocationRequest,
    AllocationResponse,
    CallAcknowledgeRequest,
    CallDispatchRequest,
    CallDispatchResponse,
    CallLogItem,
    ManualOverrideRequest,
    RunDetail,
    RunSummary,
    ScoringSettings,
    Task,
    Volunteer,
)
from .service import run_allocation, run_allocation_stream

logger = logging.getLogger("skillmatch.routes")
router = APIRouter()

# In-memory sliding-window rate limiter keyed by client IP
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)


def clear_rate_limits() -> None:
    _rate_buckets.clear()


def verify_api_auth(request: Request) -> None:
    expected = settings.api_auth_key.strip()
    if not expected:
        return
    auth_header = request.headers.get("authorization", "")
    x_api_key = request.headers.get("x-api-key", "")
    token = ""
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
    elif x_api_key:
        token = x_api_key.strip()
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
        )


def enforce_rate_limit(request: Request) -> None:
    limit = settings.rate_limit_requests
    window = settings.rate_limit_window_seconds
    if limit <= 0:
        return
    client_ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    bucket = _rate_buckets[client_ip]
    cutoff = now - window
    while bucket and bucket[0] < cutoff:
        bucket.popleft()
    if len(bucket) >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please retry shortly.",
        )
    bucket.append(now)


def _get_http_client(request: Request) -> httpx.AsyncClient | None:
    return getattr(request.app.state, "http_client", None)


@router.get("/health")
async def health_check():
    return {
        "status": "ok",
        "service": "skillmatch-ai",
        "solver": "scipy.optimize.linear_sum_assignment",
    }


@router.get("/providers/status")
async def providers_status(_: None = Depends(verify_api_auth)):
    return {
        "embedding_provider": settings.gemini_embedding_model
        if settings.gemini_api_key
        else "local-semantic-projection-768",
        "embedding_dim": settings.embedding_dim,
        "primary_llm": settings.gemini_model,
        "gemini_configured": bool(settings.gemini_api_key),
        "fallback_llm": f"ollama/{settings.ollama_model}"
        if (settings.ollama_base_url and settings.ollama_model)
        else settings.groq_model,
        "ollama_configured": bool(settings.ollama_base_url and settings.ollama_model),
        "groq_configured": bool(settings.groq_api_key),
        "twilio_configured": settings.twilio_configured(),
        "bland_configured": settings.bland_configured(),
        "telegram_configured": settings.telegram_configured(),
        "auth_enabled": bool(settings.api_auth_key.strip()),
    }


@router.post("/optimize-allocation", response_model=AllocationResponse)
async def optimize_allocation(
    payload: AllocationRequest,
    request: Request,
    _: None = Depends(verify_api_auth),
    __: None = Depends(enforce_rate_limit),
):
    logger.info(
        "Allocation request received",
        extra={
            "volunteer_count": len(payload.volunteers),
            "task_count": len(payload.tasks),
        },
    )
    active_settings = payload.settings or storage.get_scoring_settings()
    response = await run_allocation(
        payload=payload,
        scoring=active_settings,
        http_client=_get_http_client(request),
    )

    # Persist snapshot of roster, tasks, and run results
    storage.replace_volunteers(payload.volunteers)
    storage.replace_tasks(payload.tasks)
    storage.save_run(response, payload.volunteers, payload.tasks)

    logger.info(
        "Allocation complete",
        extra={
            "run_id": response.run_id,
            "matched_count": response.diagnostics.matched_count,
            "unmatched_count": response.diagnostics.unmatched_count,
            "reasoning_provider": response.diagnostics.reasoning_provider,
            "elapsed_ms": response.diagnostics.elapsed_ms,
        },
    )
    return response


@router.post("/optimize-allocation/stream")
async def optimize_allocation_stream(
    payload: AllocationRequest,
    request: Request,
    _: None = Depends(verify_api_auth),
    __: None = Depends(enforce_rate_limit),
):
    active_settings = payload.settings or storage.get_scoring_settings()
    http_client = _get_http_client(request)

    async def event_generator():
        async for chunk in run_allocation_stream(
            payload=payload, scoring=active_settings, http_client=http_client
        ):
            if chunk.startswith("data: "):
                try:
                    parsed = json.loads(chunk[6:].strip())
                    if parsed.get("type") == "complete" and "result" in parsed:
                        res = AllocationResponse.model_validate(parsed["result"])
                        storage.replace_volunteers(payload.volunteers)
                        storage.replace_tasks(payload.tasks)
                        storage.save_run(res, payload.volunteers, payload.tasks)
                except Exception:
                    logger.warning("Failed to persist streamed run snapshot")
            yield chunk

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── Runs & Manual Overrides ──────────────────────────────────────────────────


@router.get("/runs", response_model=list[RunSummary])
async def get_runs(limit: int = 50, _: None = Depends(verify_api_auth)):
    return storage.list_runs(limit=max(1, min(limit, 100)))


@router.get("/runs/latest", response_model=AllocationResponse | None)
async def get_latest_run(_: None = Depends(verify_api_auth)):
    return storage.get_latest_run()


@router.get("/runs/{run_id}", response_model=RunDetail)
async def get_run_by_id(run_id: str, _: None = Depends(verify_api_auth)):
    detail = storage.get_run_detail(run_id)
    if not detail:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Run '{run_id}' not found",
        )
    return detail


@router.delete("/runs/{run_id}")
async def remove_run(run_id: str, _: None = Depends(verify_api_auth)):
    if not storage.delete_run(run_id):
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    return {"deleted": True, "run_id": run_id}


@router.patch("/allocations/{task_id}", response_model=AllocationResponse)
async def override_allocation(
    task_id: str,
    override: ManualOverrideRequest,
    _: None = Depends(verify_api_auth),
):
    updated = storage.override_latest_allocation(task_id, override)
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task '{task_id}' not found in latest allocation run",
        )
    return updated


# ── Volunteers CRUD ──────────────────────────────────────────────────────────


@router.get("/volunteers", response_model=list[Volunteer])
async def list_volunteers(_: None = Depends(verify_api_auth)):
    return storage.list_volunteers()


@router.put("/volunteers", response_model=list[Volunteer])
async def replace_volunteers(
    volunteers: list[Volunteer], _: None = Depends(verify_api_auth)
):
    return storage.replace_volunteers(volunteers)


@router.post("/volunteers", response_model=Volunteer, status_code=status.HTTP_201_CREATED)
async def create_or_update_volunteer(
    volunteer: Volunteer, _: None = Depends(verify_api_auth)
):
    return storage.upsert_volunteer(volunteer)


@router.put("/volunteers/{volunteer_id}", response_model=Volunteer)
async def update_volunteer(
    volunteer_id: str, volunteer: Volunteer, _: None = Depends(verify_api_auth)
):
    if volunteer.id != volunteer_id:
        volunteer = volunteer.model_copy(update={"id": volunteer_id})
    return storage.upsert_volunteer(volunteer)


@router.delete("/volunteers/{volunteer_id}")
async def delete_volunteer(volunteer_id: str, _: None = Depends(verify_api_auth)):
    if not storage.delete_volunteer(volunteer_id):
        raise HTTPException(status_code=404, detail="Volunteer not found")
    return {"deleted": True, "id": volunteer_id}


# ── Tasks CRUD ───────────────────────────────────────────────────────────────


@router.get("/tasks", response_model=list[Task])
async def list_tasks(_: None = Depends(verify_api_auth)):
    return storage.list_tasks()


@router.put("/tasks", response_model=list[Task])
async def replace_tasks(tasks: list[Task], _: None = Depends(verify_api_auth)):
    return storage.replace_tasks(tasks)


@router.post("/tasks", response_model=Task, status_code=status.HTTP_201_CREATED)
async def create_or_update_task(task: Task, _: None = Depends(verify_api_auth)):
    return storage.upsert_task(task)


@router.put("/tasks/{task_id}", response_model=Task)
async def update_task(task_id: str, task: Task, _: None = Depends(verify_api_auth)):
    if task.id != task_id:
        task = task.model_copy(update={"id": task_id})
    return storage.upsert_task(task)


@router.delete("/tasks/{task_id}")
async def delete_task(task_id: str, _: None = Depends(verify_api_auth)):
    if not storage.delete_task(task_id):
        raise HTTPException(status_code=404, detail="Task not found")
    return {"deleted": True, "id": task_id}


# ── Campaign & Scoring Settings ──────────────────────────────────────────────


@router.get("/settings", response_model=ScoringSettings)
async def get_settings(_: None = Depends(verify_api_auth)):
    return storage.get_scoring_settings()


@router.put("/settings", response_model=ScoringSettings)
async def update_settings(
    scoring: ScoringSettings, _: None = Depends(verify_api_auth)
):
    return storage.save_scoring_settings(scoring)


# ── Priority Disaster Calling Agent ──────────────────────────────────────────


@router.post("/calling-agent/dispatch", response_model=CallDispatchResponse)
async def dispatch_calling_agent(
    payload: CallDispatchRequest,
    request: Request,
    _: None = Depends(verify_api_auth),
    __: None = Depends(enforce_rate_limit),
):
    try:
        return await calling_agent.dispatch_priority_calls(
            req=payload, http_client=_get_http_client(request)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/calling-agent/dispatch/stream")
async def dispatch_calling_agent_stream(
    payload: CallDispatchRequest,
    request: Request,
    _: None = Depends(verify_api_auth),
    __: None = Depends(enforce_rate_limit),
):
    return StreamingResponse(
        calling_agent.dispatch_priority_calls_stream(
            req=payload, http_client=_get_http_client(request)
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/calling-agent/logs", response_model=list[CallLogItem])
async def get_calling_logs(limit: int = 100, _: None = Depends(verify_api_auth)):
    return storage.list_call_logs(limit=max(1, min(limit, 500)))


@router.delete("/calling-agent/logs")
async def clear_calling_logs(_: None = Depends(verify_api_auth)):
    storage.clear_call_logs()
    return {"cleared": True}


@router.post("/calling-agent/logs/{call_id}/acknowledge", response_model=CallLogItem)
async def acknowledge_calling_log(
    call_id: str,
    ack: CallAcknowledgeRequest,
    _: None = Depends(verify_api_auth),
):
    updated = calling_agent.acknowledge_call(call_id, ack)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Call '{call_id}' not found")
    return updated


@router.post("/calling-agent/gather/{call_id}")
async def twilio_gather_webhook(call_id: str, request: Request):
    """Handles Twilio DTMF keypad input (1 = confirm deployment, 2 = decline)."""
    raw_body = (await request.body()).decode("utf-8", errors="ignore")
    digits = ""
    if "application/json" in (request.headers.get("content-type") or ""):
        try:
            digits = str(json.loads(raw_body).get("Digits", ""))
        except Exception:
            digits = ""
    else:
        parsed_qs = parse_qs(raw_body)
        digits = (parsed_qs.get("Digits") or [""])[0]

    if digits == "1":
        calling_agent.acknowledge_call(
            call_id, CallAcknowledgeRequest(decision="confirmed", dtmf_digit="1")
        )
        msg = "Deployment confirmed. Thank you for responding. Emergency details have been logged."
    elif digits == "2":
        calling_agent.acknowledge_call(
            call_id, CallAcknowledgeRequest(decision="declined", dtmf_digit="2")
        )
        msg = "Understood. We have marked you unavailable and alerted the next backup volunteer."
    else:
        calling_agent.acknowledge_call(
            call_id, CallAcknowledgeRequest(decision="no-answer", dtmf_digit=digits or None)
        )
        msg = "Response recorded. Coordinator will follow up if needed."

    twiml = calling_agent.build_twiml_response(msg)
    return Response(content=twiml, media_type="application/xml")


@router.post("/calling-agent/bland-webhook/{call_id}")
async def bland_webhook(call_id: str, request: Request):
    """Handles Bland AI post-call webhook events."""
    try:
        payload = json.loads((await request.body()).decode("utf-8", errors="ignore") or "{}")
    except Exception:
        payload = {}
    summary = str(payload.get("summary") or payload.get("concatenated_transcript") or "").lower()
    if any(word in summary for word in ("confirm", "yes", "available", "accepted")):
        calling_agent.acknowledge_call(
            call_id, CallAcknowledgeRequest(decision="confirmed", dtmf_digit="voice-yes")
        )
    elif any(word in summary for word in ("decline", "no", "unavailable", "cannot")):
        calling_agent.acknowledge_call(
            call_id, CallAcknowledgeRequest(decision="declined", dtmf_digit="voice-no")
        )
    else:
        calling_agent.acknowledge_call(
            call_id, CallAcknowledgeRequest(decision="no-answer")
        )
    return {"received": True, "call_id": call_id}


@router.post("/calling-agent/telegram-webhook")
async def telegram_webhook(request: Request):
    """Handles Telegram inline keyboard callback queries (confirm:<call_id> / decline:<call_id>)."""
    try:
        payload = json.loads((await request.body()).decode("utf-8", errors="ignore") or "{}")
    except Exception:
        payload = {}

    client = _get_http_client(request)
    if payload.get("callback_query"):
        return await calling_agent.handle_telegram_callback(payload["callback_query"], client)
    if payload.get("message"):
        token = settings.telegram_bot_token.strip()
        if token and client is not None:
            return await calling_agent._handle_telegram_message(payload["message"], token, client)
    return {"ok": True, "ignored": True}


@router.post("/calling-agent/telegram-sync")
async def telegram_sync(request: Request, _: None = Depends(verify_api_auth)):
    """Polls unconsumed Telegram updates (/start, /link, Confirm/Decline buttons) immediately."""
    token = settings.telegram_bot_token.strip()
    if not token:
        return {"processed": 0, "confirmed": 0, "declined": 0, "linked": 0, "configured": False}

    client = _get_http_client(request)
    owns_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=10.0)
        owns_client = True

    try:
        res = await calling_agent.sync_telegram_updates(client, timeout=0)
        chat_id = await calling_agent._resolve_telegram_chat_id(token, client)
        links = storage.list_telegram_links()
        return {
            **res,
            "configured": True,
            "chat_ready": bool(chat_id),
            "chat_id": chat_id,
            "linked_count": len(links),
        }
    finally:
        if owns_client:
            await client.aclose()


@router.get("/calling-agent/telegram-status")
async def telegram_status(request: Request, _: None = Depends(verify_api_auth)):
    """Checks Telegram Bot readiness, syncs recent chats, and reports linked volunteer chats."""
    token = settings.telegram_bot_token.strip()
    if not token:
        return {
            "configured": False,
            "bot_username": None,
            "chat_ready": False,
            "chat_id": None,
            "linked_count": 0,
            "links": [],
            "message": "TELEGRAM_BOT_TOKEN is not set in backend .env.",
        }

    client = _get_http_client(request)
    bot_username = None
    owns_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=10.0)
        owns_client = True

    try:
        try:
            me_resp = await client.get(f"https://api.telegram.org/bot{token}/getMe")
            if me_resp.status_code < 400 and (me_resp.json() or {}).get("ok"):
                bot_username = ((me_resp.json() or {}).get("result") or {}).get("username")
        except Exception:
            pass

        try:
            await calling_agent.sync_telegram_updates(client, timeout=0)
        except Exception:
            pass

        chat_id = await calling_agent._resolve_telegram_chat_id(token, client)
        links = storage.list_telegram_links()
        public_links = [
            {
                "chat_id": row.get("chat_id"),
                "volunteer_id": row.get("volunteer_id"),
                "display_name": row.get("display_name"),
                "username": row.get("username"),
            }
            for row in links
        ]
        bot_label = bot_username or "Skill_matchh_bot"
        return {
            "configured": True,
            "bot_username": bot_username,
            "chat_ready": bool(chat_id),
            "chat_id": chat_id,
            "linked_count": len(public_links),
            "links": public_links,
            "message": (
                f"Connected to @{bot_label} ({len(public_links)} linked chat(s), default {chat_id})"
                if chat_id
                else (
                    f"Open https://t.me/{bot_label} and tap Start (/start), "
                    "or set TELEGRAM_DEFAULT_CHAT_ID in .env."
                )
            ),
        }
    finally:
        if owns_client:
            await client.aclose()
