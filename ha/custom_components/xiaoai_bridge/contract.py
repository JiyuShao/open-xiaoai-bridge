"""Pure request/response contract shared by the HA adapter and tests."""

from urllib.parse import urlsplit
import uuid


def request_id(prefix="ha-music"):
    return f"{prefix}-{uuid.uuid4().hex}"


def media_url(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("media_content_id_required")
    parsed = urlsplit(value.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("media_source_not_supported")
    if parsed.username or parsed.password:
        raise ValueError("media_url_credentials_not_allowed")
    return value.strip()


def play_payload(media_content_id, media_content_type="music", *, enqueue="replace", title=None,
                 artist=None, album=None):
    payload = {
        "url": media_url(media_content_id),
        "media_content_type": media_content_type or "music",
        "enqueue": enqueue or "replace",
        "request_id": request_id(),
    }
    if title:
        payload["title"] = str(title)[:256]
    if artist:
        payload["artist"] = str(artist)[:256]
    if album:
        payload["album"] = str(album)[:256]
    return payload


def operation_state(response):
    if not isinstance(response, dict):
        return "unknown"
    operation = response.get("operation")
    if isinstance(operation, dict):
        return operation.get("status", "unknown")
    if response.get("success") is True:
        return "accepted"
    return response.get("status", "unknown")
