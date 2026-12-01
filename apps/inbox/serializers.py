from rest_framework import serializers

from apps.accounts.serializers import UserBriefSerializer
from apps.integrations.models import Channel

from .models import Conversation, Customer, Message, Note, QuickReply, Tag


class TagSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ["id", "name", "color"]


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = ["id", "name", "phone", "external_id", "platform", "created_at"]
        read_only_fields = ["id", "external_id", "platform", "created_at"]


class ChannelBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Channel
        fields = ["id", "name", "platform"]


class ConversationSerializer(serializers.ModelSerializer):
    customer = CustomerSerializer(read_only=True)
    channel = ChannelBriefSerializer(read_only=True)
    assigned_to = UserBriefSerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = serializers.PrimaryKeyRelatedField(
        queryset=Tag.objects.all(), many=True, write_only=True, source="tags", required=False
    )

    class Meta:
        model = Conversation
        fields = [
            "id", "platform", "channel", "customer", "status", "priority", "tags", "tag_ids",
            "assigned_to", "unread_count", "last_message_at", "last_message_preview",
            "last_inbound_at", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "platform", "channel", "customer", "assigned_to", "unread_count",
            "last_message_at", "last_message_preview", "last_inbound_at", "created_at", "updated_at",
        ]


class MessageSerializer(serializers.ModelSerializer):
    sender = UserBriefSerializer(read_only=True)

    class Meta:
        model = Message
        fields = [
            "id", "conversation", "direction", "message_type", "text", "sender",
            "status", "error", "external_id", "created_at",
        ]
        read_only_fields = fields


class ReplySerializer(serializers.Serializer):
    text = serializers.CharField(max_length=4096, trim_whitespace=True)


class NoteSerializer(serializers.ModelSerializer):
    author = UserBriefSerializer(read_only=True)

    class Meta:
        model = Note
        fields = ["id", "conversation", "author", "body", "created_at"]
        read_only_fields = ["id", "conversation", "author", "created_at"]


class AssignSerializer(serializers.Serializer):
    user_id = serializers.IntegerField(allow_null=True)


class QuickReplySerializer(serializers.ModelSerializer):
    created_by = UserBriefSerializer(read_only=True)

    class Meta:
        model = QuickReply
        fields = ["id", "title", "shortcut", "body", "created_by", "created_at", "updated_at"]
        read_only_fields = ["id", "created_by", "created_at", "updated_at"]
