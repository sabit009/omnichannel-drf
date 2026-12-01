from django.conf import settings
from django.db import models
from django.db.models import F
from django.utils import timezone

from apps.integrations.models import Channel, Platform


class Customer(models.Model):
    """A person who messaged one of our channels. Created automatically on first message."""

    channel = models.ForeignKey(Channel, on_delete=models.CASCADE, related_name="customers")
    platform = models.CharField(max_length=20, choices=Platform.choices)
    # Messenger page-scoped ID (PSID) or WhatsApp ID (phone number in E.164 without '+').
    external_id = models.CharField(max_length=64)
    name = models.CharField(max_length=200, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["channel", "external_id"], name="uniq_customer_per_channel")
        ]

    def __str__(self):
        return self.name or self.external_id


class Tag(models.Model):
    name = models.CharField(max_length=50, unique=True)
    color = models.CharField(max_length=7, default="#6b7280")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Conversation(models.Model):
    """All messages with one customer on one channel live in a single conversation."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        PENDING = "pending", "Pending"
        RESOLVED = "resolved", "Resolved"

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"

    customer = models.OneToOneField(Customer, on_delete=models.CASCADE, related_name="conversation")
    channel = models.ForeignKey(Channel, on_delete=models.CASCADE, related_name="conversations")
    platform = models.CharField(max_length=20, choices=Platform.choices, db_index=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    priority = models.CharField(max_length=10, choices=Priority.choices, default=Priority.MEDIUM, db_index=True)
    tags = models.ManyToManyField(Tag, blank=True, related_name="conversations")
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="assigned_conversations",
    )
    unread_count = models.PositiveIntegerField(default=0)
    last_message_at = models.DateTimeField(default=timezone.now, db_index=True)
    last_message_preview = models.CharField(max_length=255, blank=True)
    last_inbound_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-last_message_at"]

    def __str__(self):
        return f"{self.customer} ({self.get_platform_display()})"

    def touch(self, message: "Message"):
        """Update denormalised fields used by the inbox list after a new message."""
        # Sort key uses server receive/send time: WhatsApp timestamps have 1s resolution
        # and Messenger's are in ms, so platform timestamps don't order reliably across channels.
        self.last_message_at = timezone.now()
        self.last_message_preview = (message.text or f"[{message.message_type}]")[:255]
        fields = ["last_message_at", "last_message_preview", "updated_at"]
        if message.direction == Message.Direction.INBOUND:
            self.last_inbound_at = message.created_at
            fields.append("last_inbound_at")
            # A customer writing back re-opens a resolved conversation.
            if self.status == self.Status.RESOLVED:
                self.status = self.Status.OPEN
                fields.append("status")
        self.save(update_fields=fields)
        if message.direction == Message.Direction.INBOUND:
            # Atomic increment so concurrent webhooks don't lose counts.
            Conversation.objects.filter(pk=self.pk).update(unread_count=F("unread_count") + 1)
            self.refresh_from_db(fields=["unread_count"])


class Message(models.Model):
    class Direction(models.TextChoices):
        INBOUND = "in", "Inbound"
        OUTBOUND = "out", "Outbound"

    class DeliveryStatus(models.TextChoices):
        RECEIVED = "received", "Received"
        PENDING = "pending", "Pending"
        SENT = "sent", "Sent"
        DELIVERED = "delivered", "Delivered"
        READ = "read", "Read"
        FAILED = "failed", "Failed"

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    direction = models.CharField(max_length=3, choices=Direction.choices)
    message_type = models.CharField(max_length=20, default="text")
    text = models.TextField(blank=True)
    # Platform message id (Messenger "mid" / WhatsApp "wamid"); used for de-duplication
    # and status updates.
    external_id = models.CharField(max_length=255, null=True, blank=True, unique=True)
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="sent_messages"
    )
    status = models.CharField(max_length=10, choices=DeliveryStatus.choices, default=DeliveryStatus.RECEIVED)
    error = models.TextField(blank=True)
    raw = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.direction}: {self.text[:40]}"


class Note(models.Model):
    """Internal team note on a conversation. Never sent to the customer."""

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="notes")
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


class QuickReply(models.Model):
    """Saved reply template, shared by the whole team."""

    title = models.CharField(max_length=100)
    shortcut = models.SlugField(max_length=40, unique=True, help_text="Type /shortcut in the composer")
    body = models.TextField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title"]
        verbose_name_plural = "quick replies"

    def __str__(self):
        return self.title
