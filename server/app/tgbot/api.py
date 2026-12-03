"""Outgoing Bot API calls for the sales bot.

Telegram cannot open connections to this server, so photos are uploaded as files (not by URL)
once and sent by file_id afterwards; the ids are cached in data/bot_media.json per bot token.
A reply is a list of call dicts {"method": ..., other fields}; a photo field "@media:<name>"
is resolved here. Every call goes through TELEGRAM_PROXY when it is set.
"""

import hashlib
import json
import logging
import threading
from pathlib import Path

import httpx

from ..config import SERVER_DIR, settings

logger = logging.getLogger("proxybridge.tgbot")

MEDIA_DIR = Path(__file__).resolve().parent / "media"
CACHE_FILE = SERVER_DIR / "data" / "bot_media.json"
_cache_lock = threading.Lock()
_cache: dict[str, str] | None = None


def token() -> str:
    return settings.STARS_BOT_TOKEN


def enabled() -> bool:
    return bool(token())


def base() -> str:
    return f"https://api.telegram.org/bot{token()}/"


def client(timeout: float = 30) -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(timeout, connect=15), proxy=settings.TELEGRAM_PROXY or None)


# ---------------------------------------------------------------------------
# Media
# ---------------------------------------------------------------------------

def _token_tag() -> str:
    return hashlib.sha256(token().encode()).hexdigest()[:12]


def _load_cache() -> dict[str, str]:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(CACHE_FILE.read_text(encoding="utf-8")) if CACHE_FILE.is_file() else {}
        except (OSError, ValueError):
            _cache = {}
    return _cache


def cached_file_id(name: str) -> str | None:
    with _cache_lock:
        return _load_cache().get(f"{_token_tag()}:{name}")


def remember_file_id(name: str, file_id: str) -> None:
    with _cache_lock:
        cache = _load_cache()
        cache[f"{_token_tag()}:{name}"] = file_id
        try:
            CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            CACHE_FILE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
        except OSError as exc:
            logger.warning("bot media cache not saved: %s", exc)


def media_path(name: str) -> Path | None:
    for ext in ("jpg", "png"):
        p = MEDIA_DIR / f"{name}.{ext}"
        if p.is_file():
            return p
    return None


def _photo_from_result(result: dict) -> str | None:
    photos = (result or {}).get("photo") or []
    if photos:
        return max(photos, key=lambda ph: ph.get("file_size") or 0).get("file_id")
    return None


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------

def send(calls: list[dict], http: httpx.Client | None = None) -> list[dict]:
    """Send the calls in order (best effort). Returns Telegram's answers."""
    if not enabled() or not calls:
        return []
    own = http is None
    http = http or client()
    out = []
    try:
        for call in calls:
            try:
                out.append(_send_one(http, call))
            except Exception as exc:  # noqa: BLE001
                logger.warning("bot %s failed: %s", call.get("method"), exc)
                out.append({"ok": False, "description": str(exc)})
    finally:
        if own:
            http.close()
    return out


def _send_one(http: httpx.Client, call: dict) -> dict:
    payload = dict(call)
    method = payload.pop("method")
    if method == "editMessageMedia":
        return _edit_media(http, payload)
    if method == "deleteMessage":
        data = http.post(base() + method, json=payload).json()
        return data  # an already deleted or old message is not an error worth logging
    photo = payload.get("photo") if method == "sendPhoto" else None
    if isinstance(photo, str) and photo.startswith("@media:"):
        name = photo[7:]
        file_id = cached_file_id(name)
        if file_id:
            payload["photo"] = file_id
        else:
            path = media_path(name)
            if path is None:
                # no such image: send the caption as a plain message instead
                text_call = {"method": "sendMessage", "chat_id": payload.get("chat_id"), "text": payload.get("caption", ""),
                             "parse_mode": payload.get("parse_mode", "HTML"), "disable_web_page_preview": True}
                if payload.get("reply_markup"):
                    text_call["reply_markup"] = payload["reply_markup"]
                return _send_one(http, text_call)
            return _upload_photo(http, payload, name, path)
    r = http.post(base() + method, json=payload)
    data = r.json()
    if not data.get("ok"):
        desc = data.get("description") or ""
        if method == "editMessageText" and "message is not modified" in desc:
            return data
        if method in ("editMessageText", "editMessageCaption", "editMessageReplyMarkup"):
            # the message may be a photo or too old: fall back to a new message
            fallback = {"method": "sendMessage", "chat_id": payload.get("chat_id"), "text": payload.get("text", ""),
                        "parse_mode": payload.get("parse_mode", "HTML"), "disable_web_page_preview": True}
            if payload.get("reply_markup"):
                fallback["reply_markup"] = payload["reply_markup"]
            if fallback["text"]:
                return _send_one(http, fallback)
        if "button" in desc.lower() and payload.get("reply_markup"):
            payload["reply_markup"] = _without_tg_buttons(payload["reply_markup"])
            data = http.post(base() + method, json=payload).json()
            if data.get("ok"):
                return data
        logger.warning("bot %s: %s", method, desc)
    return data


def _edit_media(http: httpx.Client, payload: dict) -> dict:
    """editMessageMedia with a cached file_id, or a multipart upload (attach://) the first time.
    When the message cannot be edited (deleted, too old, not a photo) the view goes out as a new photo."""
    media = dict(payload.get("media") or {})
    ref = media.get("media") or ""
    name = ref[7:] if ref.startswith("@media:") else ""
    path = media_path(name) if name else None
    file_id = cached_file_id(name) if name else None
    if name and not file_id and path is None:
        # no such image: fall back to the welcome one, then to a text message
        name = "welcome"
        path, file_id = media_path(name), cached_file_id(name)
    if name:
        media["media"] = file_id or "attach://photo"
    body = {k: v for k, v in payload.items() if k != "media"}
    if file_id or not name:
        body["media"] = media
        data = http.post(base() + "editMessageMedia", json=body).json()
    elif path is not None:
        fields = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list, bool)) else str(v) for k, v in body.items()}
        fields["media"] = json.dumps(media, ensure_ascii=False)
        mime = "image/png" if path.suffix == ".png" else "image/jpeg"
        with path.open("rb") as fh:
            data = http.post(base() + "editMessageMedia", data=fields, files={"photo": (path.name, fh, mime)}, timeout=120).json()
        if data.get("ok"):
            fid = _photo_from_result(data.get("result"))
            if fid:
                remember_file_id(name, fid)
    else:
        data = {"ok": False, "description": "no media"}
    if data.get("ok"):
        return data
    desc = data.get("description") or ""
    if "not modified" in desc:
        return {"ok": True, "result": {"message_id": payload.get("message_id")}}
    logger.info("bot editMessageMedia: %s, sending a new message", desc)
    fallback = {"method": "sendPhoto", "chat_id": payload.get("chat_id"), "photo": f"@media:{name}" if name else ref,
                "caption": media.get("caption", ""), "parse_mode": media.get("parse_mode", "HTML")}
    if payload.get("reply_markup"):
        fallback["reply_markup"] = payload["reply_markup"]
    if payload.get("message_id"):
        http.post(base() + "deleteMessage", json={"chat_id": payload.get("chat_id"), "message_id": payload["message_id"]})
    return _send_one(http, fallback)


def _upload_photo(http: httpx.Client, payload: dict, name: str, path: Path) -> dict:
    fields = {}
    for k, v in payload.items():
        if k == "photo":
            continue
        fields[k] = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list, bool)) else str(v)
    mime = "image/png" if path.suffix == ".png" else "image/jpeg"
    with path.open("rb") as fh:
        r = http.post(base() + "sendPhoto", data=fields, files={"photo": (path.name, fh, mime)}, timeout=120)
    data = r.json()
    if data.get("ok"):
        file_id = _photo_from_result(data.get("result"))
        if file_id:
            remember_file_id(name, file_id)
    else:
        logger.warning("bot sendPhoto upload %s: %s", name, data.get("description"))
    return data


def _without_tg_buttons(markup: dict) -> dict:
    rows = [[b for b in row if not str(b.get("url", "")).startswith("tg://")] for row in markup.get("inline_keyboard", [])]
    return {"inline_keyboard": [r for r in rows if r]}


def send_later(calls: list[dict]) -> None:
    """Send from a background thread: for hooks called inside payment code paths."""
    if not enabled() or not calls:
        return
    threading.Thread(target=send, args=(calls,), daemon=True, name="tgbot-send").start()


def call(method: str, payload: dict | None = None, timeout: float = 20) -> dict:
    with client(timeout) as http:
        return http.post(base() + method, json=payload or {}).json()
