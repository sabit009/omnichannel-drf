from django.contrib.auth import get_user_model
from django.db.models import Count, Q, Sum
from rest_framework import mixins, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.accounts.permissions import IsAdminOrReadOnly

from . import services
from .filters import ConversationFilter
from .models import Conversation, QuickReply, Tag
from .serializers import (
    AssignSerializer,
    ConversationSerializer,
    MessageSerializer,
    NoteSerializer,
    QuickReplySerializer,
    ReplySerializer,
    TagSerializer,
)

User = get_user_model()


def visible_conversations(user):
    """Admins see every chat. Agents see chats assigned to them plus the unassigned queue."""
    qs = Conversation.objects.select_related("customer", "channel", "assigned_to").prefetch_related("tags")
    if user.is_admin:
        return qs
    return qs.filter(Q(assigned_to=user) | Q(assigned_to__isnull=True))


class ConversationViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet
):
    """Unified inbox (Messenger + WhatsApp), newest activity first.

    PATCH accepts status, priority and tag_ids.
    """

    serializer_class = ConversationSerializer
    filterset_class = ConversationFilter

    def get_queryset(self):
        return visible_conversations(self.request.user).order_by("-last_message_at", "-id")

    def _ensure_can_work_on(self, conversation):
        user = self.request.user
        if user.is_admin or conversation.assigned_to_id in (None, user.id):
            return
        raise PermissionDenied("This conversation is assigned to another agent.")

    def perform_update(self, serializer):
        self._ensure_can_work_on(serializer.instance)
        serializer.save()

    # --- assignment -------------------------------------------------------
    @action(detail=True, methods=["post"])
    def assign(self, request, pk=None):
        """Admin assigns (or unassigns with user_id=null) a conversation."""
        if not request.user.is_admin:
            raise PermissionDenied("Only admins can assign conversations.")
        conversation = self.get_object()
        data = AssignSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user_id = data.validated_data["user_id"]
        if user_id is None:
            conversation.assigned_to = None
        else:
            try:
                conversation.assigned_to = User.objects.get(pk=user_id, is_active=True)
            except User.DoesNotExist:
                raise ValidationError({"user_id": "No active user with this id."})
        conversation.save(update_fields=["assigned_to", "updated_at"])
        return Response(ConversationSerializer(conversation).data)

    @action(detail=True, methods=["post"])
    def claim(self, request, pk=None):
        """Agent takes an unassigned conversation."""
        conversation = self.get_object()
        # Conditional update so two agents can't claim the same chat at once.
        updated = Conversation.objects.filter(pk=conversation.pk, assigned_to__isnull=True).update(
            assigned_to=request.user
        )
        conversation.refresh_from_db()
        if not updated and conversation.assigned_to_id != request.user.id:
            return Response(
                {"detail": f"Already assigned to {conversation.assigned_to}."}, status=status.HTTP_409_CONFLICT
            )
        return Response(ConversationSerializer(conversation).data)

    # --- read tracking ----------------------------------------------------
    @action(detail=True, methods=["post"], url_path="mark-read")
    def mark_read(self, request, pk=None):
        conversation = self.get_object()
        conversation.unread_count = 0
        conversation.save(update_fields=["unread_count", "updated_at"])
        return Response(ConversationSerializer(conversation).data)

    @action(detail=False, methods=["get"])
    def summary(self, request):
        """Counts for the sidebar."""
        qs = visible_conversations(request.user)
        agg = qs.aggregate(
            total=Count("id"),
            open=Count("id", filter=Q(status="open")),
            pending=Count("id", filter=Q(status="pending")),
            resolved=Count("id", filter=Q(status="resolved")),
            mine=Count("id", filter=Q(assigned_to=request.user)),
            unassigned=Count("id", filter=Q(assigned_to__isnull=True)),
            unread_conversations=Count("id", filter=Q(unread_count__gt=0)),
            unread_messages=Sum("unread_count"),
        )
        agg["unread_messages"] = agg["unread_messages"] or 0
        return Response(agg)

    # --- messages & replies ----------------------------------------------
    @action(detail=True, methods=["get", "post"])
    def messages(self, request, pk=None):
        conversation = self.get_object()
        if request.method == "GET":
            return Response(MessageSerializer(conversation.messages.select_related("sender"), many=True).data)

        self._ensure_can_work_on(conversation)
        data = ReplySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if conversation.assigned_to_id is None and not request.user.is_admin:
            # Replying to an unassigned chat implicitly claims it.
            conversation.assigned_to = request.user
            conversation.save(update_fields=["assigned_to", "updated_at"])
        message = services.send_reply(conversation, request.user, data.validated_data["text"])
        code = status.HTTP_201_CREATED if message.status != "failed" else status.HTTP_502_BAD_GATEWAY
        return Response(MessageSerializer(message).data, status=code)

    # --- internal notes ---------------------------------------------------
    @action(detail=True, methods=["get", "post"])
    def notes(self, request, pk=None):
        conversation = self.get_object()
        if request.method == "GET":
            return Response(NoteSerializer(conversation.notes.select_related("author"), many=True).data)
        serializer = NoteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(conversation=conversation, author=request.user)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class TagViewSet(viewsets.ModelViewSet):
    """Everyone can list and create tags; only admins can edit or delete them."""

    queryset = Tag.objects.all()
    serializer_class = TagSerializer
    pagination_class = None

    def get_permissions(self):
        if self.action in ("list", "retrieve", "create"):
            return [permissions.IsAuthenticated()]
        return [IsAdminOrReadOnly()]


class IsOwnerOrAdmin(permissions.BasePermission):
    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        return request.user.is_admin or obj.created_by_id == request.user.id


class QuickReplyViewSet(viewsets.ModelViewSet):
    """Team-wide saved replies. Anyone can create; creator or admin can edit/delete."""

    queryset = QuickReply.objects.select_related("created_by")
    serializer_class = QuickReplySerializer
    permission_classes = [permissions.IsAuthenticated, IsOwnerOrAdmin]
    pagination_class = None
    search_fields = ["title", "shortcut", "body"]

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.query_params.get("q")
        if q:
            qs = qs.filter(Q(title__icontains=q) | Q(shortcut__icontains=q) | Q(body__icontains=q))
        return qs

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)
