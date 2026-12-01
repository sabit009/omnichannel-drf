from rest_framework import serializers

from .models import Channel


class ChannelSerializer(serializers.ModelSerializer):
    # Tokens are write-only; we only reveal whether one is set.
    access_token = serializers.CharField(write_only=True, required=False, allow_blank=True)
    has_access_token = serializers.SerializerMethodField()
    conversation_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Channel
        fields = [
            "id", "platform", "name", "external_id", "access_token", "has_access_token",
            "business_account_id", "display_phone_number", "is_active",
            "conversation_count", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_has_access_token(self, obj):
        return bool(obj.access_token)

    def update(self, instance, validated_data):
        # An empty token on update means "keep the existing one".
        if not validated_data.get("access_token"):
            validated_data.pop("access_token", None)
        return super().update(instance, validated_data)
