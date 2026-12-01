from django.db.models import Count
from rest_framework import viewsets

from apps.accounts.permissions import IsAdminOrReadOnly

from .models import Channel
from .serializers import ChannelSerializer


class ChannelViewSet(viewsets.ModelViewSet):
    """Admins add/edit/remove Facebook Pages and WhatsApp numbers; agents can list them."""

    serializer_class = ChannelSerializer
    permission_classes = [IsAdminOrReadOnly]
    filterset_fields = ["platform", "is_active"]
    pagination_class = None

    def get_queryset(self):
        return Channel.objects.annotate(conversation_count=Count("conversations")).order_by(
            "platform", "name"
        )
