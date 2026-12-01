from django.contrib import admin

from .models import Conversation, Customer, Message, Note, QuickReply, Tag


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("name", "platform", "external_id", "channel", "created_at")
    list_filter = ("platform",)
    search_fields = ("name", "external_id", "phone")


class MessageInline(admin.TabularInline):
    model = Message
    extra = 0
    fields = ("direction", "text", "status", "sender", "created_at")
    readonly_fields = fields


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("customer", "platform", "status", "priority", "assigned_to", "unread_count", "last_message_at")
    list_filter = ("platform", "status", "priority", "tags")
    inlines = [MessageInline]


admin.site.register(Tag)
admin.site.register(Note)
admin.site.register(QuickReply)
