"""Priority-ordered emergency calling agent with Twilio Voice + AI script + simulator."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator
from xml.sax.saxutils import escape as xml_escape

import httpx

from config import settings
from . import storage
from .schemas import (
    AllocationItem,
    AllocationResponse,
    CallAcknowledgeRequest,
    CallDispatchRequest,
    CallDispatchResponse,
    CallLogItem,
    CallStatus,
    DisasterSeverity,
    ManualOverrideRequest,
    Task,
    UrgencyLevel,
    Volunteer,
)
from .service import _post_with_retries, _extract_interactions_text, _sanitize_json_object

logger = logging.getLogger("skillmatch.calling")

GEMINI_INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1/interactions"

SEVERITY_SCORE: dict[DisasterSeverity, float] = {
    "Catastrophic": 400.0,
    "Severe": 300.0,
    "Moderate": 200.0,
    "Minor": 100.0,
}

SEVERITY_ALLOWED_URGENCIES: dict[DisasterSeverity, set[UrgencyLevel]] = {
    "Catastrophic": {"Critical", "High", "Medium", "Low"},
    "Severe": {"Critical", "High", "Medium"},
    "Moderate": {"Critical", "High"},
    "Minor": {"Critical"},
}

URGENCY_SCORE: dict[UrgencyLevel, float] = {
    "Critical": 400.0,
    "High": 300.0,
    "Medium": 200.0,
    "Low": 100.0,
}

SCRIPT_SYSTEM_INSTRUCTION = (
    "You are an emergency volunteer dispatch voice agent. "
    "Generate concise, calm, authoritative voice alert scripts (max 45 words each) "
    "suitable for text-to-speech phone alerts. "
    "Include the disaster severity, task title, urgency level, and ask the volunteer to "
    "press 1 to confirm deployment or press 2 if unavailable. "
    "Return JSON: {\"scripts\": [{\"task_id\": \"...\", \"script\": \"...\"}]}."
)

SCRIPT_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "scripts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string"},
                    "script": {"type": "string"},
                },
                "required": ["task_id", "script"],
            },
        }
    },
    "required": ["scripts"],
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _greeting_name(name: str | None) -> str:
    tokens = [t for t in (name or "").strip().split() if t]
    if not tokens:
        return "Volunteer"
    first_clean = tokens[0].rstrip(".").lower()
    if first_clean in {"dr", "mr", "ms", "mrs", "prof"} and len(tokens) > 1:
        return f"{tokens[0]} {tokens[1]}"
    return tokens[0]


def _deterministic_voice_script(
    disaster_name: str,
    severity: DisasterSeverity,
    task: Task,
    volunteer: Volunteer,
    alloc: AllocationItem,
) -> str:
    first_name = _greeting_name(volunteer.name)
    loc_text = f" in {task.location}" if task.location else ""
    skills_text = (
        ", ".join(alloc.matched_skills[:2])
        if alloc.matched_skills
        else ", ".join(task.required_skills[:2])
    )
    return (
        f"Hello {first_name}, this is the SkillMatch {severity} alert for {disaster_name}. "
        f"You are priority-matched for {task.urgency_level}-urgency task {task.title}{loc_text} "
        f"using your {skills_text} skills. "
        f"Press 1 to confirm immediate deployment, or press 2 if unavailable."
    )


async def _generate_ai_voice_scripts(
    candidates: list[tuple[AllocationItem, Task, Volunteer]],
    disaster_name: str,
    severity: DisasterSeverity,
    client: httpx.AsyncClient,
) -> dict[str, str]:
    """Optionally upgrades scripts via Gemini (or local Ollama backup) without sending PII."""
    if not candidates:
        return {}

    payload = {
        "disaster_name": disaster_name,
        "disaster_severity": severity,
        "assignments": [
            {
                "task_id": task.id,
                "task_title": task.title,
                "urgency_level": task.urgency_level,
                "location": task.location,
                "matched_skills": alloc.matched_skills or task.required_skills,
            }
            for alloc, task, _vol in candidates[:20]
        ],
    }

    if settings.gemini_api_key:
        headers = {
            "x-goog-api-key": settings.gemini_api_key,
            "Api-Revision": "2026-05-20",
            "Content-Type": "application/json",
        }
        body = {
            "model": settings.gemini_model,
            "system_instruction": SCRIPT_SYSTEM_INSTRUCTION,
            "input": json.dumps(payload, ensure_ascii=False),
            "generation_config": {"thinking_level": "low", "max_output_tokens": 32768},
            "response_format": SCRIPT_JSON_SCHEMA,
            "store": False,
        }
        data = await _post_with_retries(client, GEMINI_INTERACTIONS_URL, headers, body, "Gemini-Voice")
        if data:
            try:
                raw_text = _extract_interactions_text(data)
                parsed = _sanitize_json_object(raw_text)
                scripts = {
                    item["task_id"]: item["script"].strip()
                    for item in parsed.get("scripts", [])
                    if item.get("task_id") and item.get("script")
                }
                if scripts:
                    return scripts
            except Exception:
                pass

    if settings.ollama_base_url and settings.ollama_model:
        ollama_url = f"{settings.ollama_base_url.rstrip('/')}/api/chat"
        ollama_body = {
            "model": settings.ollama_model,
            "messages": [
                {"role": "system", "content": SCRIPT_SYSTEM_INSTRUCTION},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.2},
        }
        data = await _post_with_retries(
            client,
            ollama_url,
            {"Content-Type": "application/json"},
            ollama_body,
            "Ollama-Voice",
            max_attempts_override=1,
        )
        if data:
            try:
                raw_text = (data.get("message") or {}).get("content", "")
                parsed = _sanitize_json_object(raw_text)
                return {
                    item["task_id"]: item["script"].strip()
                    for item in parsed.get("scripts", [])
                    if item.get("task_id") and item.get("script")
                }
            except Exception:
                return {}

    return {}


def build_twiml_response(script: str, gather_action_url: str | None = None) -> str:
    safe_script = xml_escape(script)
    if gather_action_url:
        safe_url = xml_escape(gather_action_url)
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<Response>"
            f'<Gather numDigits="1" timeout="10" action="{safe_url}" method="POST">'
            f'<Say voice="Polly.Joanna">{safe_script}</Say>'
            "</Gather>"
            '<Say voice="Polly.Joanna">No input received. Coordinator will follow up. Goodbye.</Say>'
            "</Response>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f'<Say voice="Polly.Joanna">{safe_script}</Say>'
        "</Response>"
    )


async def _place_twilio_call(
    to_number: str,
    script: str,
    call_id: str,
    client: httpx.AsyncClient,
) -> tuple[CallStatus, str | None, str | None]:
    """Places a live Twilio Voice call via REST API; returns (status, sid, error_detail)."""
    sid = settings.twilio_account_sid.strip()
    api_key_sid = settings.twilio_api_key_sid.strip()
    api_key_secret = settings.twilio_api_key_secret.strip()
    auth_pair = (
        (api_key_sid, api_key_secret)
        if (api_key_sid and api_key_secret)
        else (sid, settings.twilio_auth_token.strip())
    )
    from_number = settings.twilio_from_number.strip()

    gather_url = (
        f"{settings.calling_public_base_url.rstrip('/')}/api/v1/calling-agent/gather/{call_id}"
        if settings.calling_public_base_url.strip()
        else None
    )
    twiml = build_twiml_response(script, gather_url)
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json"

    try:
        resp = await client.post(
            url,
            auth=auth_pair,
            data={"To": to_number, "From": from_number, "Twiml": twiml},
        )
        if resp.status_code >= 400:
            return "failed", None, f"Twilio HTTP {resp.status_code}: {resp.text[:200]}"
        payload = resp.json()
        return "dialing", payload.get("sid"), None
    except Exception as exc:
        return "failed", None, str(exc)


BLAND_CALLS_URL = "https://api.bland.ai/v1/calls"


async def _place_bland_call(
    to_number: str,
    script: str,
    call_id: str,
    client: httpx.AsyncClient,
) -> tuple[CallStatus, str | None, str | None]:
    """Places an outbound AI voice call via Bland AI REST API."""
    api_key = settings.bland_api_key.strip()
    body: dict[str, object] = {
        "phone_number": to_number,
        "task": (
            f"Deliver this urgent disaster volunteer dispatch alert clearly and ask the volunteer "
            f"to confirm or decline deployment: {script}"
        ),
        "first_sentence": script,
        "wait_for_greeting": True,
        "record": False,
        "metadata": {"skillmatch_call_id": call_id},
    }
    if settings.calling_public_base_url.strip():
        body["webhook"] = (
            f"{settings.calling_public_base_url.rstrip('/')}/api/v1/calling-agent/bland-webhook/{call_id}"
        )

    try:
        resp = await client.post(
            BLAND_CALLS_URL,
            headers={"Authorization": api_key, "Content-Type": "application/json"},
            json=body,
        )
        if resp.status_code >= 400:
            return "failed", None, f"Bland HTTP {resp.status_code}: {resp.text[:200]}"
        payload = resp.json()
        return "dialing", payload.get("call_id"), None
    except Exception as exc:
        return "failed", None, str(exc)


_cached_telegram_chat: tuple[str, str] | None = None
_telegram_sync_lock = asyncio.Lock()


def _bot_user_id(token: str) -> str:
    return token.split(":", 1)[0].strip()


def _is_bot_chat(chat_id: str | None, token: str, is_bot: bool = False) -> bool:
    if is_bot:
        return True
    if not chat_id:
        return False
    clean = str(chat_id).strip().lstrip("@")
    bot_id = _bot_user_id(token)
    if bot_id and clean == bot_id:
        return True
    return clean.lower().endswith("bot") and not clean.isdigit() and not clean.startswith("-")


def _extract_chat_from_update(upd: dict) -> dict | None:
    return (
        (upd.get("message") or {}).get("chat")
        or (upd.get("my_chat_member") or {}).get("chat")
        or ((upd.get("callback_query") or {}).get("message") or {}).get("chat")
    )


def _match_volunteer_by_query(
    query: str, volunteers: list[Volunteer]
) -> Volunteer | None:
    clean = (query or "").strip()
    if not clean:
        return None
    q_digits = storage.normalize_phone_digits(clean)
    if len(q_digits) >= 7:
        for v in volunteers:
            v_digits = storage.normalize_phone_digits(v.phone_number)
            if v_digits and (
                v_digits == q_digits
                or (len(v_digits) >= 10 and len(q_digits) >= 10 and v_digits[-10:] == q_digits[-10:])
            ):
                return v

    q_lower = clean.lower()
    for v in volunteers:
        if v.id.lower() == q_lower or v.name.strip().lower() == q_lower:
            return v

    partial = [v for v in volunteers if q_lower in v.name.strip().lower()]
    if len(partial) == 1:
        return partial[0]
    return None


def _telegram_dispatch_text(script: str) -> str:
    cleaned = script.replace(
        "Press 1 to confirm immediate deployment, or press 2 if unavailable.",
        "Tap Confirm Deployment or Unavailable below to respond.",
    )
    cleaned = cleaned.replace(
        "press 1 to confirm deployment or press 2 if unavailable",
        "tap Confirm Deployment or Unavailable below",
    )
    return cleaned


async def _fetch_telegram_updates_raw(
    token: str,
    client: httpx.AsyncClient,
    offset: int | None = None,
    timeout: int = 0,
) -> list[dict]:
    params: dict[str, object] = {"limit": 50}
    if offset and offset > 0:
        params["offset"] = offset
    if timeout > 0:
        params["timeout"] = timeout

    try:
        resp = await client.get(
            f"https://api.telegram.org/bot{token}/getUpdates",
            params=params,
        )
        if resp.status_code == 409:
            # Clear stale webhook so local getUpdates polling recovers automatically
            await client.post(
                f"https://api.telegram.org/bot{token}/deleteWebhook",
                json={"drop_pending_updates": False},
            )
            resp = await client.get(
                f"https://api.telegram.org/bot{token}/getUpdates",
                params=params,
            )
        if resp.status_code < 400:
            return (resp.json() or {}).get("result") or []
    except Exception as exc:
        logger.debug("Telegram getUpdates failed: %s", exc)
    return []


async def _resolve_telegram_chat_id(
    token: str,
    client: httpx.AsyncClient,
    volunteer: Volunteer | None = None,
) -> str | None:
    """Resolves per-volunteer linked chat_id, configured default, stored chat, or getUpdates."""
    global _cached_telegram_chat
    if volunteer is not None:
        direct_chat = storage.find_chat_id_for_volunteer(volunteer)
        if direct_chat and not _is_bot_chat(direct_chat, token):
            return direct_chat

    configured = settings.telegram_default_chat_id.strip()
    if configured:
        if _is_bot_chat(configured, token):
            logger.warning(
                "Ignoring TELEGRAM_DEFAULT_CHAT_ID because it points to a bot account instead of a user/group chat."
            )
        else:
            return configured

    stored_default = storage.get_default_telegram_chat_id()
    if stored_default and not _is_bot_chat(stored_default, token):
        return stored_default

    if _cached_telegram_chat and _cached_telegram_chat[0] == token and not _is_bot_chat(_cached_telegram_chat[1], token):
        return _cached_telegram_chat[1]

    updates = await _fetch_telegram_updates_raw(token, client, offset=None, timeout=0)
    volunteers = storage.list_volunteers()
    for upd in updates:
        chat = _extract_chat_from_update(upd)
        if chat and chat.get("id") is not None:
            cid = str(chat["id"])
            from_u = (upd.get("message") or {}).get("from") or chat
            if _is_bot_chat(cid, token, bool(from_u.get("is_bot"))):
                continue
            dname = " ".join(
                p for p in [from_u.get("first_name"), from_u.get("last_name")] if p
            ).strip()
            matched_v = _match_volunteer_by_query(dname, volunteers) if dname else None
            storage.upsert_telegram_link(
                chat_id=cid,
                volunteer_id=matched_v.id if matched_v else None,
                phone_digits=matched_v.phone_number if matched_v else None,
                username=from_u.get("username"),
                display_name=dname or None,
                is_default=True,
            )

    if volunteer is not None:
        direct_chat = storage.find_chat_id_for_volunteer(volunteer)
        if direct_chat and not _is_bot_chat(direct_chat, token):
            return direct_chat

    for upd in reversed(updates):
        chat = _extract_chat_from_update(upd)
        if chat and chat.get("id") is not None:
            chat_id = str(chat["id"])
            from_u = (upd.get("message") or {}).get("from") or chat
            if _is_bot_chat(chat_id, token, bool(from_u.get("is_bot"))):
                continue
            _cached_telegram_chat = (token, chat_id)
            return chat_id
    return None


async def _send_tg_message(
    token: str,
    chat_id: str,
    text: str,
    client: httpx.AsyncClient,
    reply_markup: dict | None = None,
) -> dict | None:
    body: dict[str, object] = {"chat_id": chat_id, "text": text}
    if reply_markup is not None:
        body["reply_markup"] = reply_markup
    try:
        resp = await client.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json=body,
        )
        if resp.status_code < 400:
            return resp.json()
    except Exception as exc:
        logger.debug("Telegram sendMessage failed: %s", exc)
    return None


async def handle_telegram_callback(
    cb: dict,
    client: httpx.AsyncClient | None = None,
) -> dict:
    """Processes inline Confirm/Decline button presses from Telegram."""
    data_str = str(cb.get("data") or "")
    if ":" not in data_str:
        return {"ok": True, "ignored": True}

    action, call_id = data_str.split(":", 1)
    if action == "confirm":
        updated = acknowledge_call(
            call_id, CallAcknowledgeRequest(decision="confirmed", dtmf_digit="tg-confirm")
        )
        ack_text = "Deployment confirmed and logged."
        status_btn = "✅ Deployment Confirmed"
    elif action == "decline":
        updated = acknowledge_call(
            call_id, CallAcknowledgeRequest(decision="declined", dtmf_digit="tg-decline")
        )
        ack_text = "Marked unavailable. Backup responder alerted."
        status_btn = "❌ Marked Unavailable"
    else:
        return {"ok": True, "ignored": True}

    cb_id = cb.get("id")
    token = settings.telegram_bot_token.strip()
    if token and client is not None:
        if cb_id:
            try:
                await client.post(
                    f"https://api.telegram.org/bot{token}/answerCallbackQuery",
                    json={"callback_query_id": cb_id, "text": ack_text},
                )
            except Exception:
                pass
        msg = cb.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id")
        msg_id = msg.get("message_id")
        if chat_id is not None and msg_id is not None:
            try:
                await client.post(
                    f"https://api.telegram.org/bot{token}/editMessageReplyMarkup",
                    json={
                        "chat_id": chat_id,
                        "message_id": msg_id,
                        "reply_markup": {
                            "inline_keyboard": [
                                [{"text": status_btn, "callback_data": "noop"}]
                            ]
                        },
                    },
                )
            except Exception:
                pass

    return {
        "ok": True,
        "call_id": call_id,
        "action": action,
        "updated": updated is not None,
    }


async def _handle_telegram_message(
    msg: dict,
    token: str,
    client: httpx.AsyncClient,
) -> dict:
    chat = msg.get("chat") or {}
    if chat.get("id") is None:
        return {"handled": False}
    chat_id = str(chat["id"])
    from_user = msg.get("from") or chat
    if _is_bot_chat(chat_id, token, bool(from_user.get("is_bot"))):
        return {"handled": False}
    username = from_user.get("username")
    display_name = " ".join(
        p for p in [from_user.get("first_name"), from_user.get("last_name")] if p
    ).strip()
    text = (msg.get("text") or "").strip()
    contact = msg.get("contact")
    volunteers = storage.list_volunteers()

    if contact and contact.get("phone_number"):
        phone_str = str(contact["phone_number"])
        matched = _match_volunteer_by_query(phone_str, volunteers)
        storage.upsert_telegram_link(
            chat_id=chat_id,
            volunteer_id=matched.id if matched else None,
            phone_digits=phone_str,
            username=username,
            display_name=display_name or None,
            is_default=(matched is None),
        )
        if matched:
            reply = (
                f"Linked your Telegram to volunteer {matched.name} ({matched.phone_number or phone_str}).\n"
                "You will now receive your personal disaster dispatch alerts right here."
            )
        else:
            reply = (
                f"Saved your phone ({phone_str}) for Telegram alerts (chat {chat_id}).\n"
                "Tip: add this number to your volunteer profile in SkillMatch AI to receive personal dispatches."
            )
        await _send_tg_message(
            token, chat_id, reply, client, reply_markup={"remove_keyboard": True}
        )
        return {"handled": True, "event": "contact_linked", "chat_id": chat_id}

    lower = text.lower()
    if lower.startswith("/start") or lower.startswith("/help"):
        matched = _match_volunteer_by_query(display_name, volunteers) if display_name else None
        storage.upsert_telegram_link(
            chat_id=chat_id,
            volunteer_id=matched.id if matched else None,
            phone_digits=matched.phone_number if matched else None,
            username=username,
            display_name=display_name or None,
            is_default=True,
        )
        global _cached_telegram_chat
        _cached_telegram_chat = (token, chat_id)
        match_note = (
            f"Auto-matched to volunteer: {matched.name}\n"
            if matched
            else "Tap the button below to share your phone number, or reply /link +91... or /link Your Name.\n"
        )
        welcome = (
            f"SkillMatch AI Emergency Dispatch Bot connected (chat_id: {chat_id}).\n"
            f"{match_note}\n"
            "Available commands:\n"
            "/status - View recent dispatches\n"
            "/link <phone or name> - Link your volunteer profile\n"
            "/confirm - Confirm your latest pending dispatch\n"
            "/decline - Mark unavailable for your latest dispatch"
        )
        await _send_tg_message(
            token,
            chat_id,
            welcome,
            client,
            reply_markup={
                "keyboard": [
                    [
                        {
                            "text": "Share Phone Number to Link Profile",
                            "request_contact": True,
                        }
                    ]
                ],
                "resize_keyboard": True,
                "one_time_keyboard": True,
            },
        )
        return {"handled": True, "event": "start", "chat_id": chat_id}

    if lower.startswith("/link"):
        arg = text[5:].strip()
        if not arg:
            sample_names = ", ".join(v.name for v in volunteers[:5])
            hint = f"Volunteers: {sample_names}" if sample_names else "Load volunteers first."
            await _send_tg_message(
                token,
                chat_id,
                f"Usage: /link <phone or name>\n{hint}",
                client,
            )
            return {"handled": True, "event": "link_help", "chat_id": chat_id}

        matched = _match_volunteer_by_query(arg, volunteers)
        if not matched:
            await _send_tg_message(
                token,
                chat_id,
                f"No volunteer matched '{arg}'. Try /link +91... or your full name.",
                client,
            )
            return {"handled": True, "event": "link_miss", "chat_id": chat_id}

        storage.upsert_telegram_link(
            chat_id=chat_id,
            volunteer_id=matched.id,
            phone_digits=matched.phone_number,
            username=username,
            display_name=matched.name,
        )
        await _send_tg_message(
            token,
            chat_id,
            f"Linked Telegram chat {chat_id} to {matched.name} ({matched.phone_number or matched.id}).",
            client,
            reply_markup={"remove_keyboard": True},
        )
        return {"handled": True, "event": "linked", "chat_id": chat_id}

    if lower.startswith("/status"):
        links = [r for r in storage.list_telegram_links() if str(r.get("chat_id")) == chat_id]
        linked_vol_ids = {r.get("volunteer_id") for r in links if r.get("volunteer_id")}
        logs = storage.list_call_logs(limit=10)
        relevant = [
            c for c in logs if not linked_vol_ids or c.volunteer_id in linked_vol_ids
        ][:5]
        if not relevant:
            await _send_tg_message(token, chat_id, "No active emergency dispatches right now.", client)
        else:
            lines = [
                f"#{c.priority_rank} {c.volunteer_name} -> {c.task_title} [{c.status}]"
                for c in relevant
            ]
            await _send_tg_message(
                token,
                chat_id,
                "Recent SkillMatch AI dispatches:\n" + "\n".join(lines),
                client,
            )
        return {"handled": True, "event": "status", "chat_id": chat_id}

    if lower.startswith("/confirm") or lower.startswith("/decline") or lower in {
        "1",
        "2",
        "yes",
        "no",
        "confirm",
        "decline",
    }:
        is_confirm = lower.startswith("/confirm") or lower in {"1", "yes", "confirm"}
        decision: str = "confirmed" if is_confirm else "declined"
        links = [r for r in storage.list_telegram_links() if str(r.get("chat_id")) == chat_id]
        linked_vol_ids = {r.get("volunteer_id") for r in links if r.get("volunteer_id")}
        pending = [
            c
            for c in storage.list_call_logs(limit=25)
            if c.status in ("ringing", "dialing", "answered")
            and (not linked_vol_ids or c.volunteer_id in linked_vol_ids)
        ]
        if not pending:
            await _send_tg_message(
                token,
                chat_id,
                "No pending dispatch awaiting confirmation.",
                client,
            )
            return {"handled": True, "event": "ack_none", "chat_id": chat_id}

        target = pending[0]
        acknowledge_call(
            target.call_id,
            CallAcknowledgeRequest(
                decision=decision,  # type: ignore[arg-type]
                dtmf_digit="tg-confirm" if is_confirm else "tg-decline",
            ),
        )
        msg_reply = (
            f"Confirmed deployment for {target.volunteer_name}: {target.task_title}."
            if is_confirm
            else f"Marked {target.volunteer_name} unavailable for {target.task_title}."
        )
        await _send_tg_message(token, chat_id, msg_reply, client)
        return {"handled": True, "event": decision, "call_id": target.call_id}

    return {"handled": False, "chat_id": chat_id}


async def sync_telegram_updates(
    client: httpx.AsyncClient,
    timeout: int = 0,
) -> dict:
    """Fetches unconsumed Telegram updates, responds to /start & /link, and applies Confirm/Decline callbacks."""
    token = settings.telegram_bot_token.strip()
    if not token:
        return {"processed": 0, "confirmed": 0, "declined": 0, "linked": 0}
    if _telegram_sync_lock.locked() and timeout == 0:
        return {"processed": 0, "confirmed": 0, "declined": 0, "linked": 0, "busy": True}

    async with _telegram_sync_lock:
        offset = storage.get_telegram_offset()
        updates = await _fetch_telegram_updates_raw(
            token, client, offset=offset if offset > 0 else None, timeout=timeout
        )
        processed = 0
        confirmed = 0
        declined = 0
        linked = 0
        max_uid = offset - 1

        for upd in updates:
            uid = upd.get("update_id")
            if isinstance(uid, int) and uid > max_uid:
                max_uid = uid

            if upd.get("callback_query"):
                res = await handle_telegram_callback(upd["callback_query"], client)
                if res.get("action") == "confirm" and res.get("updated"):
                    confirmed += 1
                elif res.get("action") == "decline" and res.get("updated"):
                    declined += 1
                processed += 1
            elif upd.get("message"):
                res = await _handle_telegram_message(upd["message"], token, client)
                if res.get("event") in ("start", "linked", "contact_linked"):
                    linked += 1
                processed += 1
            elif upd.get("my_chat_member"):
                chat = (upd.get("my_chat_member") or {}).get("chat") or {}
                cid = str(chat["id"]) if chat.get("id") is not None else ""
                if cid and not _is_bot_chat(cid, token):
                    storage.upsert_telegram_link(chat_id=cid, is_default=True)
                    linked += 1
                processed += 1

        if updates and max_uid >= 0:
            storage.set_telegram_offset(max_uid + 1)

        return {
            "processed": processed,
            "confirmed": confirmed,
            "declined": declined,
            "linked": linked,
        }


async def _send_telegram_alert(
    volunteer: Volunteer,
    task: Task,
    disaster_name: str,
    severity: DisasterSeverity,
    script: str,
    call_id: str,
    client: httpx.AsyncClient,
) -> tuple[CallStatus, str | None, str | None]:
    """Sends an immediate emergency dispatch alert via Telegram Bot API with inline Confirm/Decline buttons."""
    token = settings.telegram_bot_token.strip()
    chat_id = await _resolve_telegram_chat_id(token, client, volunteer=volunteer)
    if not chat_id:
        return (
            "failed",
            None,
            "No Telegram chat_id found. Open t.me/Skill_matchh_bot and tap Start (/start), or set TELEGRAM_DEFAULT_CHAT_ID in .env.",
        )
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    loc_line = f"\nLocation: {task.location}" if task.location else ""
    phone_line = f"\nPhone: {volunteer.phone_number}" if volunteer.phone_number else ""
    clean_script = _telegram_dispatch_text(script)
    text = (
        f"[{severity.upper()} DISASTER DISPATCH] {disaster_name}\n"
        f"Responder: {volunteer.name}{phone_line}\n"
        f"Task: {task.title} ({task.urgency_level} urgency){loc_line}\n\n"
        f"{clean_script}"
    )
    body = {
        "chat_id": chat_id,
        "text": text,
        "reply_markup": {
            "inline_keyboard": [
                [
                    {"text": "Confirm Deployment", "callback_data": f"confirm:{call_id}"},
                    {"text": "Unavailable", "callback_data": f"decline:{call_id}"},
                ]
            ]
        },
    }
    try:
        resp = await client.post(url, json=body)
        if resp.status_code >= 400:
            return "failed", None, f"Telegram HTTP {resp.status_code}: {resp.text[:200]}"
        payload = resp.json()
        if not payload.get("ok"):
            return "failed", None, f"Telegram API error: {payload.get('description', 'unknown')}"
        msg_id = (payload.get("result") or {}).get("message_id")
        return "ringing", f"tg-{msg_id}" if msg_id is not None else "tg-sent", None
    except Exception as exc:
        return "failed", None, str(exc)


def _compute_priority_score(
    severity: DisasterSeverity,
    urgency: UrgencyLevel,
    confidence: int,
    is_locked: bool,
) -> float:
    return round(
        SEVERITY_SCORE[severity]
        + URGENCY_SCORE[urgency]
        + float(confidence)
        + (25.0 if is_locked else 0.0),
        1,
    )


def _resolve_run_and_entities(
    run_id: str | None,
) -> tuple[AllocationResponse | None, list[Volunteer], list[Task]]:
    if run_id:
        detail = storage.get_run_detail(run_id)
        if detail:
            return (
                detail.response,
                detail.volunteers or storage.list_volunteers(),
                detail.tasks or storage.list_tasks(),
            )
        return None, [], []

    latest = storage.get_latest_run()
    if not latest:
        return None, [], []
    detail = storage.get_run_detail(latest.run_id)
    if detail:
        return (
            detail.response,
            detail.volunteers or storage.list_volunteers(),
            detail.tasks or storage.list_tasks(),
        )
    return latest, storage.list_volunteers(), storage.list_tasks()


def _select_dispatch_provider(req: CallDispatchRequest) -> str:
    requested = getattr(req, "provider", "auto") or "auto"
    if requested != "auto":
        if requested == "twilio-voice" and not settings.twilio_configured():
            raise ValueError("Twilio Voice is not configured in backend .env.")
        if requested == "bland-ai" and not settings.bland_configured():
            raise ValueError("Bland AI is not configured in backend .env.")
        if requested == "telegram-bot" and not settings.telegram_configured():
            raise ValueError("Telegram Bot is not configured in backend .env.")
        return requested

    if settings.twilio_configured():
        return "twilio-voice"
    if settings.bland_configured():
        return "bland-ai"
    if settings.telegram_configured():
        return "telegram-bot"
    return "ai-voice-simulator"


def _prepare_priority_candidates(
    req: CallDispatchRequest,
    response: AllocationResponse,
    volunteers: list[Volunteer],
    tasks: list[Task],
    provider: str = "ai-voice-simulator",
) -> list[tuple[AllocationItem, Task, Volunteer, float, CallStatus | None]]:
    vol_map = {v.id: v for v in volunteers}
    task_map = {t.id: t for t in tasks}
    allowed_urgencies = SEVERITY_ALLOWED_URGENCIES[req.disaster_severity]
    allow_partial = req.include_partial or req.disaster_severity in ("Catastrophic", "Severe")

    selected_task_ids = set(req.task_ids) if req.task_ids else None
    rows: list[tuple[AllocationItem, Task, Volunteer, float, CallStatus | None]] = []

    for alloc in response.allocations:
        if selected_task_ids is not None and alloc.task_id not in selected_task_ids:
            continue
        if alloc.status == "unmatched" or alloc.volunteer_id == "unassigned":
            continue
        task = task_map.get(alloc.task_id)
        vol = vol_map.get(alloc.volunteer_id)
        if not task or not vol:
            continue

        prio_score = _compute_priority_score(
            req.disaster_severity,
            task.urgency_level,
            alloc.confidence_score,
            alloc.is_locked,
        )

        skip_status: CallStatus | None = None
        if not vol.phone_number and provider != "telegram-bot":
            skip_status = "skipped_no_phone"
        elif task.urgency_level not in allowed_urgencies and selected_task_ids is None:
            skip_status = "skipped_threshold"
        elif alloc.status == "partial" and not allow_partial and selected_task_ids is None:
            skip_status = "skipped_threshold"

        rows.append((alloc, task, vol, prio_score, skip_status))

    # Sort highest priority first (Catastrophic/Critical/highest confidence)
    rows.sort(key=lambda item: item[3], reverse=True)
    return rows


async def dispatch_priority_calls(
    req: CallDispatchRequest,
    http_client: httpx.AsyncClient | None = None,
) -> CallDispatchResponse:
    response, volunteers, tasks = _resolve_run_and_entities(req.run_id)
    if not response:
        raise ValueError("No optimization run found. Run matchmaking before dispatching calls.")

    provider = _select_dispatch_provider(req)
    ranked = _prepare_priority_candidates(req, response, volunteers, tasks, provider=provider)

    eligible_for_ai = [
        (alloc, task, vol) for alloc, task, vol, _score, skip in ranked if skip is None
    ]

    async def _run_calls(client: httpx.AsyncClient) -> CallDispatchResponse:
        ai_scripts: dict[str, str] = {}
        if req.use_ai_script and eligible_for_ai:
            ai_scripts = await _generate_ai_voice_scripts(
                eligible_for_ai, req.disaster_name, req.disaster_severity, client
            )

        now = _utc_now()
        call_items: list[CallLogItem] = []
        dispatched_count = 0
        skipped_count = 0

        for idx, (alloc, task, vol, prio_score, skip_status) in enumerate(ranked, start=1):
            call_id = f"call-{uuid.uuid4().hex[:10]}"
            base_script = _deterministic_voice_script(
                req.disaster_name, req.disaster_severity, task, vol, alloc
            )
            script = ai_scripts.get(task.id, base_script)
            greeting = _greeting_name(vol.name)
            if greeting and greeting not in script and task.id in ai_scripts:
                script = f"Hello {greeting}, {script[0].lower()}{script[1:]}"

            ext_sid: str | None = None
            err_detail: str | None = None

            if skip_status is not None:
                status: CallStatus = skip_status
                skipped_count += 1
            elif provider == "twilio-voice" and vol.phone_number:
                status, ext_sid, err_detail = await _place_twilio_call(
                    vol.phone_number, script, call_id, client
                )
                if status != "failed":
                    dispatched_count += 1
            elif provider == "bland-ai" and vol.phone_number:
                status, ext_sid, err_detail = await _place_bland_call(
                    vol.phone_number, script, call_id, client
                )
                if status != "failed":
                    dispatched_count += 1
            elif provider == "telegram-bot":
                status, ext_sid, err_detail = await _send_telegram_alert(
                    vol, task, req.disaster_name, req.disaster_severity, script, call_id, client
                )
                if status != "failed":
                    dispatched_count += 1
            else:
                status = "ringing"
                dispatched_count += 1

            call_items.append(
                CallLogItem(
                    call_id=call_id,
                    run_id=response.run_id,
                    task_id=task.id,
                    task_title=task.title,
                    volunteer_id=vol.id,
                    volunteer_name=vol.name,
                    phone_number=vol.phone_number,
                    disaster_severity=req.disaster_severity,
                    urgency_level=task.urgency_level,
                    priority_rank=idx,
                    priority_score=prio_score,
                    confidence_score=alloc.confidence_score,
                    status=status,
                    provider=provider,
                    script=script,
                    external_call_sid=ext_sid,
                    error_detail=err_detail,
                    created_at=now,
                    updated_at=now,
                )
            )

        storage.save_call_logs(call_items)
        return CallDispatchResponse(
            dispatch_id=f"disp-{uuid.uuid4().hex[:8]}",
            disaster_severity=req.disaster_severity,
            disaster_name=req.disaster_name,
            provider=provider,
            total_queued=len(call_items),
            dispatched_count=dispatched_count,
            skipped_count=skipped_count,
            calls=call_items,
        )

    if http_client is not None:
        return await _run_calls(http_client)
    async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as client:
        return await _run_calls(client)


async def dispatch_priority_calls_stream(
    req: CallDispatchRequest,
    http_client: httpx.AsyncClient | None = None,
) -> AsyncGenerator[str, None]:
    """Streams live priority-ordered calling progress via SSE."""
    try:
        yield f"data: {json.dumps({'type': 'stage', 'message': f'Building {req.disaster_severity} priority call queue...', 'progress': 20})}\n\n"
        result = await dispatch_priority_calls(req, http_client=http_client)
        for idx, call in enumerate(result.calls, start=1):
            pct = min(95, 25 + int((idx / max(1, len(result.calls))) * 70))
            msg = (
                f"#{call.priority_rank} [{call.urgency_level}] {call.volunteer_name} "
                f"({call.phone_number or 'no phone'}) → {call.status}"
            )
            yield f"data: {json.dumps({'type': 'call', 'message': msg, 'progress': pct, 'call': call.model_dump()})}\n\n"
            await asyncio.sleep(0.05)
        yield f"data: {json.dumps({'type': 'complete', 'progress': 100, 'result': result.model_dump()})}\n\n"
    except Exception as exc:
        logger.exception("Calling agent stream failed")
        yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"


def acknowledge_call(
    call_id: str, ack: CallAcknowledgeRequest
) -> CallLogItem | None:
    item = storage.get_call_log(call_id)
    if not item:
        return None

    if ack.decision == "confirmed":
        item.status = "confirmed"
        item.dtmf_response = ack.dtmf_digit or "1"
        storage.override_latest_allocation(
            item.task_id,
            ManualOverrideRequest(
                volunteer_id=item.volunteer_id,
                is_locked=True,
                status="confirmed",
                reason=f"Confirmed by {item.volunteer_name} via emergency alert ({item.dtmf_response}).",
            ),
        )
    elif ack.decision == "declined":
        item.status = "declined"
        item.dtmf_response = ack.dtmf_digit or "2"
    else:
        item.status = "answered"
        item.dtmf_response = ack.dtmf_digit or "none"

    item.updated_at = _utc_now()
    storage.update_call_log(item)
    return item
