"""Webhook endpoints for Facebook Messenger and the WhatsApp Cloud API.

Both platforms use the same Meta webhook mechanics:
  * GET  - verification handshake (hub.mode / hub.verify_token / hub.challenge)
  * POST - event delivery, signed with X-Hub-Signature-256 (HMAC-SHA256 of the body
           using the app secret)
"""

import hashlib
import hmac
import json
import logging

from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from apps.inbox import services

from .models import Channel, Platform

logger = logging.getLogger(__name__)


def verify_signature(request) -> bool:
    secret = settings.META_APP_SECRET
    if not secret:
        return True  # signature checking disabled (local dev)
    header = request.headers.get("X-Hub-Signature-256", "")
    if not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), request.body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header.removeprefix("sha256="), expected)


def _verification_response(request):
    mode = request.GET.get("hub.mode")
    token = request.GET.get("hub.verify_token")
    challenge = request.GET.get("hub.challenge", "")
    if mode == "subscribe" and token == settings.META_VERIFY_TOKEN:
        return HttpResponse(challenge, content_type="text/plain")
    return HttpResponseForbidden("Verification failed")


def _read_payload(request):
    if not verify_signature(request):
        logger.warning("Rejected webhook with invalid signature")
        return None, HttpResponseForbidden("Invalid signature")
    try:
        return json.loads(request.body or b"{}"), None
    except json.JSONDecodeError:
        return None, JsonResponse({"detail": "Invalid JSON"}, status=400)


def _active_channel(platform, external_id):
    return Channel.objects.filter(platform=platform, external_id=str(external_id), is_active=True).first()


# --------------------------------------------------------------------------- Messenger

def _messenger_text_and_type(message: dict):
    if message.get("text"):
        return message["text"], "text"
    attachments = message.get("attachments") or []
    if attachments:
        att = attachments[0]
        att_type = att.get("type", "attachment")
        url = (att.get("payload") or {}).get("url", "")
        return (f"[{att_type}] {url}".strip(), att_type)
    return "", "unknown"


def process_messenger_payload(payload: dict) -> int:
    """Returns the number of new inbound messages stored."""
    if payload.get("object") != "page":
        return 0
    stored = 0
    for entry in payload.get("entry", []):
        channel = _active_channel(Platform.MESSENGER, entry.get("id"))
        if not channel:
            logger.warning("Messenger webhook for unknown page %s", entry.get("id"))
            continue
        for event in entry.get("messaging", []):
            if "delivery" in event:
                for mid in event["delivery"].get("mids", []):
                    services.update_delivery_status(mid, "delivered")
                continue
            message = event.get("message")
            if not message or message.get("is_echo"):
                continue  # echoes are our own outgoing messages
            text, msg_type = _messenger_text_and_type(message)
            if services.record_inbound_message(
                channel=channel,
                sender_id=event["sender"]["id"],
                text=text,
                external_id=message.get("mid"),
                sent_at=services.ts_to_datetime(event.get("timestamp"), millis=True),
                message_type=msg_type,
                raw=event,
            ):
                stored += 1
    return stored


@csrf_exempt
@require_http_methods(["GET", "POST"])
def messenger_webhook(request):
    if request.method == "GET":
        return _verification_response(request)
    payload, error = _read_payload(request)
    if error:
        return error
    stored = process_messenger_payload(payload)
    return JsonResponse({"status": "ok", "stored": stored})


# --------------------------------------------------------------------------- WhatsApp

def _whatsapp_text_and_type(message: dict):
    msg_type = message.get("type", "unknown")
    if msg_type == "text":
        return message.get("text", {}).get("body", ""), "text"
    if msg_type == "button":
        return message.get("button", {}).get("text", ""), "button"
    if msg_type == "interactive":
        inter = message.get("interactive", {})
        reply = inter.get("button_reply") or inter.get("list_reply") or {}
        return reply.get("title", ""), "interactive"
    if msg_type in ("image", "video", "audio", "document", "sticker"):
        media = message.get(msg_type, {})
        caption = media.get("caption") or media.get("filename") or ""
        return f"[{msg_type}] {caption}".strip(), msg_type
    if msg_type == "location":
        loc = message.get("location", {})
        return f"[location] {loc.get('latitude')},{loc.get('longitude')}", "location"
    return f"[{msg_type}]", msg_type


def process_whatsapp_payload(payload: dict) -> int:
    if payload.get("object") != "whatsapp_business_account":
        return 0
    stored = 0
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            if change.get("field") != "messages":
                continue
            value = change.get("value", {})
            phone_number_id = value.get("metadata", {}).get("phone_number_id")
            channel = _active_channel(Platform.WHATSAPP, phone_number_id)
            if not channel:
                logger.warning("WhatsApp webhook for unknown phone number id %s", phone_number_id)
                continue

            names = {c.get("wa_id"): c.get("profile", {}).get("name", "") for c in value.get("contacts", [])}

            for message in value.get("messages", []):
                wa_id = message.get("from")
                text, msg_type = _whatsapp_text_and_type(message)
                if services.record_inbound_message(
                    channel=channel,
                    sender_id=wa_id,
                    text=text,
                    external_id=message.get("id"),
                    sent_at=services.ts_to_datetime(message.get("timestamp")),
                    customer_name=names.get(wa_id, ""),
                    phone=f"+{wa_id}" if wa_id else "",
                    message_type=msg_type,
                    raw=message,
                ):
                    stored += 1

            for st in value.get("statuses", []):
                errors = st.get("errors") or []
                err = errors[0].get("title", "") if errors else ""
                services.update_delivery_status(st.get("id"), st.get("status"), err)
    return stored


@csrf_exempt
@require_http_methods(["GET", "POST"])
def whatsapp_webhook(request):
    if request.method == "GET":
        return _verification_response(request)
    payload, error = _read_payload(request)
    if error:
        return error
    stored = process_whatsapp_payload(payload)
    return JsonResponse({"status": "ok", "stored": stored})
