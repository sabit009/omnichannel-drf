"""Thin client for sending messages through Meta's Graph API.

In OUTBOUND_MODE=mock (the default) nothing leaves the server; the message is
recorded as sent with a fake id. Set OUTBOUND_MODE=live to call the real API.
"""

import logging
import uuid

import requests
from django.conf import settings

from .models import Channel, Platform

logger = logging.getLogger(__name__)

GRAPH_URL = "https://graph.facebook.com"


class SendError(Exception):
    pass


def _graph(path):
    return f"{GRAPH_URL}/{settings.META_GRAPH_API_VERSION}/{path.lstrip('/')}"


def _post(url, *, json, headers=None, params=None):
    try:
        resp = requests.post(url, json=json, headers=headers, params=params, timeout=15)
    except requests.RequestException as exc:
        raise SendError(f"Network error: {exc}") from exc
    try:
        data = resp.json()
    except ValueError:
        data = {}
    if resp.status_code >= 400:
        err = data.get("error", {}) if isinstance(data, dict) else {}
        raise SendError(err.get("message") or f"HTTP {resp.status_code}")
    return data


def send_text(channel: Channel, recipient_id: str, text: str) -> str:
    """Send a text message and return the platform message id."""
    if settings.OUTBOUND_MODE != "live":
        fake = f"mock.{uuid.uuid4().hex}"
        logger.info("[mock send] %s -> %s: %s", channel, recipient_id, text[:80])
        return fake

    if not channel.access_token:
        raise SendError("Channel has no access token configured.")

    if channel.platform == Platform.MESSENGER:
        data = _post(
            _graph("me/messages"),
            params={"access_token": channel.access_token},
            json={
                "recipient": {"id": recipient_id},
                "messaging_type": "RESPONSE",
                "message": {"text": text},
            },
        )
        return data.get("message_id", "")

    if channel.platform == Platform.WHATSAPP:
        data = _post(
            _graph(f"{channel.external_id}/messages"),
            headers={"Authorization": f"Bearer {channel.access_token}"},
            json={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": recipient_id,
                "type": "text",
                "text": {"preview_url": False, "body": text},
            },
        )
        messages = data.get("messages") or [{}]
        return messages[0].get("id", "")

    raise SendError(f"Unsupported platform {channel.platform}")


def fetch_messenger_profile(channel: Channel, psid: str) -> str | None:
    """Best-effort lookup of a Messenger user's name. Returns None on failure."""
    if settings.OUTBOUND_MODE != "live" or not channel.access_token:
        return None
    try:
        resp = requests.get(
            _graph(psid),
            params={"fields": "first_name,last_name", "access_token": channel.access_token},
            timeout=10,
        )
        if resp.ok:
            d = resp.json()
            name = f"{d.get('first_name', '')} {d.get('last_name', '')}".strip()
            return name or None
    except requests.RequestException:
        pass
    return None
