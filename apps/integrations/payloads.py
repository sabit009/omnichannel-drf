"""Builders for webhook payloads in the exact shape Meta sends them.

Used by tests and by the `simulate_message` management command so the full
inbound pipeline can be exercised without a live Meta app.
"""

import time
import uuid


def messenger_text(page_id: str, psid: str, text: str, mid: str | None = None) -> dict:
    now_ms = int(time.time() * 1000)
    return {
        "object": "page",
        "entry": [
            {
                "id": page_id,
                "time": now_ms,
                "messaging": [
                    {
                        "sender": {"id": psid},
                        "recipient": {"id": page_id},
                        "timestamp": now_ms,
                        "message": {"mid": mid or f"m_{uuid.uuid4().hex}", "text": text},
                    }
                ],
            }
        ],
    }


def whatsapp_text(phone_number_id: str, wa_id: str, name: str, text: str, wamid: str | None = None,
                  display_phone_number: str = "15550001111", waba_id: str = "WABA_ID") -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": waba_id,
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": display_phone_number,
                                "phone_number_id": phone_number_id,
                            },
                            "contacts": [{"profile": {"name": name}, "wa_id": wa_id}],
                            "messages": [
                                {
                                    "from": wa_id,
                                    "id": wamid or f"wamid.{uuid.uuid4().hex}",
                                    "timestamp": str(int(time.time())),
                                    "type": "text",
                                    "text": {"body": text},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }


def whatsapp_status(phone_number_id: str, wamid: str, status: str, recipient: str) -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WABA_ID",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"display_phone_number": "15550001111", "phone_number_id": phone_number_id},
                            "statuses": [
                                {"id": wamid, "status": status, "timestamp": str(int(time.time())),
                                 "recipient_id": recipient}
                            ],
                        },
                    }
                ],
            }
        ],
    }
