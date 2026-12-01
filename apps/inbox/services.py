"""Domain logic: storing inbound messages and sending replies."""

import logging
from datetime import UTC, datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.integrations import meta_client
from apps.integrations.models import Channel

from .models import Conversation, Customer, Message

logger = logging.getLogger(__name__)


def ts_to_datetime(value, millis=False):
    """Meta sends unix timestamps (seconds for WhatsApp, milliseconds for Messenger)."""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return timezone.now()
    if millis:
        value = value / 1000
    return datetime.fromtimestamp(value, tz=UTC)


def get_or_create_customer(channel: Channel, external_id: str, name: str = "", phone: str = "") -> Customer:
    customer, created = Customer.objects.get_or_create(
        channel=channel,
        external_id=external_id,
        defaults={"platform": channel.platform, "name": name, "phone": phone},
    )
    if not created:
        changed = []
        if name and customer.name != name:
            customer.name = name
            changed.append("name")
        if phone and not customer.phone:
            customer.phone = phone
            changed.append("phone")
        if changed:
            customer.save(update_fields=changed)
    return customer


def get_or_create_conversation(customer: Customer) -> Conversation:
    conversation, _ = Conversation.objects.get_or_create(
        customer=customer,
        defaults={"channel": customer.channel, "platform": customer.platform},
    )
    return conversation


@transaction.atomic
def record_inbound_message(
    *, channel: Channel, sender_id: str, text: str, external_id: str | None,
    sent_at=None, customer_name: str = "", phone: str = "", message_type: str = "text", raw=None,
) -> Message | None:
    """Store an incoming customer message. Returns None if it is a duplicate delivery."""
    if external_id and Message.objects.filter(external_id=external_id).exists():
        logger.info("Duplicate webhook for message %s ignored", external_id)
        return None

    customer = get_or_create_customer(channel, sender_id, name=customer_name, phone=phone)
    if not customer.name:
        fetched = None
        if channel.platform == "messenger":
            fetched = meta_client.fetch_messenger_profile(channel, sender_id)
        label = "Messenger" if channel.platform == "messenger" else "WhatsApp"
        customer.name = fetched or f"{label} user …{sender_id[-4:]}"
        customer.save(update_fields=["name"])

    conversation = get_or_create_conversation(customer)
    try:
        with transaction.atomic():
            message = Message.objects.create(
                conversation=conversation,
                direction=Message.Direction.INBOUND,
                message_type=message_type,
                text=text or "",
                external_id=external_id or None,
                status=Message.DeliveryStatus.RECEIVED,
                raw=raw or {},
                created_at=sent_at or timezone.now(),
            )
    except IntegrityError:
        return None  # raced with a concurrent duplicate delivery
    conversation.touch(message)
    return message


def send_reply(conversation: Conversation, user, text: str) -> Message:
    """Send an agent's reply to the customer via the conversation's channel."""
    message = Message.objects.create(
        conversation=conversation,
        direction=Message.Direction.OUTBOUND,
        text=text,
        sender=user,
        status=Message.DeliveryStatus.PENDING,
    )
    try:
        ext_id = meta_client.send_text(conversation.channel, conversation.customer.external_id, text)
        message.external_id = ext_id or None
        message.status = Message.DeliveryStatus.SENT
    except meta_client.SendError as exc:
        logger.warning("Failed to send message on conversation %s: %s", conversation.pk, exc)
        message.status = Message.DeliveryStatus.FAILED
        message.error = str(exc)
    message.save(update_fields=["external_id", "status", "error"])
    conversation.touch(message)
    return message


STATUS_RANK = {"pending": 0, "sent": 1, "delivered": 2, "read": 3}


def update_delivery_status(external_id: str, new_status: str, error: str = ""):
    """Apply a WhatsApp/Messenger delivery receipt to an outbound message."""
    msg = Message.objects.filter(external_id=external_id, direction=Message.Direction.OUTBOUND).first()
    if not msg:
        return
    if new_status == "failed":
        msg.status, msg.error = Message.DeliveryStatus.FAILED, error
        msg.save(update_fields=["status", "error"])
    elif STATUS_RANK.get(new_status, -1) > STATUS_RANK.get(msg.status, -1):
        msg.status = new_status
        msg.save(update_fields=["status"])
