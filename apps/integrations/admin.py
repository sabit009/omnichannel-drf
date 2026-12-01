from django.contrib import admin

from .models import Channel


@admin.register(Channel)
class ChannelAdmin(admin.ModelAdmin):
    list_display = ("name", "platform", "external_id", "is_active", "created_at")
    list_filter = ("platform", "is_active")
    search_fields = ("name", "external_id")
