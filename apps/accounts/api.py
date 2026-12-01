from django.contrib.auth import get_user_model
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .permissions import IsAdmin
from .serializers import UserBriefSerializer, UserSerializer

User = get_user_model()


class UserViewSet(viewsets.ModelViewSet):
    """Admins manage team accounts. Everyone can read the agent list (for assignment UI)
    and their own profile via /users/me/."""

    queryset = User.objects.order_by("username")
    serializer_class = UserSerializer
    filterset_fields = ["role", "is_active"]
    pagination_class = None

    def get_permissions(self):
        if self.action in ("me", "agents"):
            return [IsAuthenticated()]
        return [IsAdmin()]

    @action(detail=False, methods=["get"])
    def me(self, request):
        return Response(UserSerializer(request.user).data)

    @action(detail=False, methods=["get"])
    def agents(self, request):
        """Brief list of active team members that conversations can be assigned to."""
        qs = User.objects.filter(is_active=True).order_by("username")
        return Response(UserBriefSerializer(qs, many=True).data)

    def destroy(self, request, *args, **kwargs):
        user = self.get_object()
        if user == request.user:
            return Response({"detail": "You cannot delete yourself."}, status=status.HTTP_400_BAD_REQUEST)
        # Deactivate rather than delete to keep message history intact.
        user.is_active = False
        user.save(update_fields=["is_active"])
        return Response(status=status.HTTP_204_NO_CONTENT)
