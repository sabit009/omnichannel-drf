"""Send a realistic Meta webhook payload into the app.

By default the payload is POSTed over HTTP to the running server's webhook URL
(signed with META_APP_SECRET if set), so it goes through exactly the same path
as a real Messenger/WhatsApp delivery.

Examples:
  python manage.py simulate_message whatsapp "Hi, where is my order?" --name "Rahim Uddin" --from 8801711000001
  python manage.py simulate_message messenger "Do you ship to Dhaka?" --from 6543210987
  python manage.py simulate_message whatsapp "hello" --direct   # skip HTTP, call the processor directly
"""

import hashlib
import hmac
import json

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.integrations import payloads
from apps.integrations.models import Channel
from apps.integrations.webhooks import process_messenger_payload, process_whatsapp_payload


class Command(BaseCommand):
    help = "Simulate an inbound Messenger or WhatsApp message via the webhook."

    def add_arguments(self, parser):
        parser.add_argument("platform", choices=["messenger", "whatsapp"])
        parser.add_argument("text")
        parser.add_argument("--from", dest="sender", default=None, help="PSID or WhatsApp number")
        parser.add_argument("--name", default="", help="Customer profile name (WhatsApp only)")
        parser.add_argument("--channel", type=int, default=None, help="Channel id (defaults to first active)")
        parser.add_argument("--url", default="http://127.0.0.1:8000", help="Base URL of the running server")
        parser.add_argument("--direct", action="store_true", help="Process in-process instead of via HTTP")

    def handle(self, *args, **opts):
        platform = opts["platform"]
        qs = Channel.objects.filter(platform=platform, is_active=True)
        channel = qs.filter(pk=opts["channel"]).first() if opts["channel"] else qs.first()
        if not channel:
            raise CommandError(f"No active {platform} channel. Add one first (or run seed_demo).")

        if platform == "messenger":
            sender = opts["sender"] or "7000000000000001"
            body = payloads.messenger_text(channel.external_id, sender, opts["text"])
            path, processor = "/webhooks/messenger/", process_messenger_payload
        else:
            sender = opts["sender"] or "8801700000001"
            body = payloads.whatsapp_text(channel.external_id, sender, opts["name"], opts["text"])
            path, processor = "/webhooks/whatsapp/", process_whatsapp_payload

        if opts["direct"]:
            stored = processor(body)
            self.stdout.write(self.style.SUCCESS(f"Processed directly, stored {stored} message(s)."))
            return

        raw = json.dumps(body).encode()
        headers = {"Content-Type": "application/json"}
        if settings.META_APP_SECRET:
            sig = hmac.new(settings.META_APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
            headers["X-Hub-Signature-256"] = f"sha256={sig}"
        url = opts["url"].rstrip("/") + path
        try:
            resp = requests.post(url, data=raw, headers=headers, timeout=10)
        except requests.RequestException as exc:
            raise CommandError(f"Could not reach {url}: {exc}. Is the server running? (or use --direct)")
        self.stdout.write(f"POST {url} -> {resp.status_code} {resp.text}")
