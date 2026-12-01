from django.db import models


class Platform(models.TextChoices):
    MESSENGER = "messenger", "Facebook Messenger"
    WHATSAPP = "whatsapp", "WhatsApp"


class Channel(models.Model):
    """A connected Facebook Page or WhatsApp Business phone number.

    external_id is what Meta puts in incoming webhooks so we can route them:
      * Messenger -> the Facebook Page ID (entry[].id)
      * WhatsApp  -> the phone number ID (entry[].changes[].value.metadata.phone_number_id)
    """

    platform = models.CharField(max_length=20, choices=Platform.choices)
    name = models.CharField(max_length=120)
    external_id = models.CharField(
        max_length=64, help_text="Facebook Page ID or WhatsApp phone number ID"
    )
    access_token = models.TextField(
        blank=True, help_text="Page access token (Messenger) or system user token (WhatsApp)"
    )
    # WhatsApp only (informational).
    business_account_id = models.CharField(max_length=64, blank=True)
    display_phone_number = models.CharField(max_length=32, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["platform", "name"]
        constraints = [
            models.UniqueConstraint(fields=["platform", "external_id"], name="uniq_channel_platform_external_id")
        ]

    def __str__(self):
        return f"{self.get_platform_display()}: {self.name}"
