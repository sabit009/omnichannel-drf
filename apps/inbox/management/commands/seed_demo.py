"""Create demo users, channels, tags, quick replies and a few conversations.

  python manage.py seed_demo            # users/channels/tags/quick replies + sample chats
  python manage.py seed_demo --no-chats # skip sample conversations
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from apps.integrations import payloads
from apps.integrations.models import Channel, Platform
from apps.integrations.webhooks import process_messenger_payload, process_whatsapp_payload
from apps.inbox.models import QuickReply, Tag

User = get_user_model()

USERS = [
    ("admin", "admin123", "admin", "Ayesha", "Admin"),
    ("agent1", "agent123", "agent", "Karim", "Hasan"),
    ("agent2", "agent123", "agent", "Nadia", "Islam"),
]

TAGS = [("billing", "#f59e0b"), ("delivery", "#3b82f6"), ("vip", "#a855f7"), ("complaint", "#ef4444")]

QUICK_REPLIES = [
    ("Greeting", "hi", "Hi! Thanks for reaching out. How can I help you today?"),
    ("Order status", "order", "Could you please share your order number so I can check the status for you?"),
    ("Delivery time", "delivery", "Orders inside Dhaka are delivered within 2-3 business days, outside Dhaka in 3-5 days."),
    ("Closing", "bye", "Glad I could help! Feel free to message us any time. Have a great day!"),
]

SAMPLE_CHATS = [
    ("whatsapp", "8801711000001", "Rahim Uddin", ["Hi, I ordered a phone case 3 days ago", "Order #4521, when will it arrive?"]),
    ("messenger", "7000000000000001", "", ["Hello! Do you ship outside Dhaka?"]),
    ("whatsapp", "8801811000002", "Fatema Khatun", ["I was charged twice for my last order 😟"]),
    ("messenger", "7000000000000002", "", ["Is the blue hoodie available in size L?"]),
]


class Command(BaseCommand):
    help = "Seed demo data for the omnichannel inbox."

    def add_arguments(self, parser):
        parser.add_argument("--no-chats", action="store_true")

    def handle(self, *args, **opts):
        for username, pw, role, first, last in USERS:
            user, created = User.objects.get_or_create(
                username=username, defaults={"role": role, "first_name": first, "last_name": last,
                                             "email": f"{username}@example.com"}
            )
            if created:
                user.set_password(pw)
                if role == "admin":
                    user.is_staff = True
                    user.is_superuser = True
                user.save()
            self.stdout.write(f"  user {username:8} ({role}) {'created' if created else 'exists'}")

        fb, _ = Channel.objects.get_or_create(
            platform=Platform.MESSENGER, external_id="100000000000001",
            defaults={"name": "Demo Shop Page"},
        )
        wa, _ = Channel.objects.get_or_create(
            platform=Platform.WHATSAPP, external_id="200000000000001",
            defaults={"name": "Demo Shop WhatsApp", "display_phone_number": "+1 555 000 1111",
                      "business_account_id": "300000000000001"},
        )
        self.stdout.write(f"  channels: {fb} / {wa}")

        for name, color in TAGS:
            Tag.objects.get_or_create(name=name, defaults={"color": color})
        admin = User.objects.get(username="admin")
        for title, shortcut, body in QUICK_REPLIES:
            QuickReply.objects.get_or_create(shortcut=shortcut, defaults={"title": title, "body": body,
                                                                          "created_by": admin})
        self.stdout.write("  tags & quick replies ready")

        if not opts["no_chats"]:
            n = 0
            for platform, sender, name, texts in SAMPLE_CHATS:
                for text in texts:
                    if platform == "whatsapp":
                        n += process_whatsapp_payload(payloads.whatsapp_text(wa.external_id, sender, name, text))
                    else:
                        n += process_messenger_payload(payloads.messenger_text(fb.external_id, sender, text))
            self.stdout.write(f"  {n} sample inbound messages stored")

        self.stdout.write(self.style.SUCCESS("Done. Log in as admin/admin123 or agent1/agent123."))
