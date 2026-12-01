from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.accounts.api import UserViewSet
from apps.inbox.api import ConversationViewSet, QuickReplyViewSet, TagViewSet
from apps.integrations.api import ChannelViewSet
from apps.integrations.webhooks import messenger_webhook, whatsapp_webhook

router = DefaultRouter()
router.register("users", UserViewSet, basename="user")
router.register("channels", ChannelViewSet, basename="channel")
router.register("conversations", ConversationViewSet, basename="conversation")
router.register("tags", TagViewSet, basename="tag")
router.register("quick-replies", QuickReplyViewSet, basename="quickreply")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/token/", TokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("api/auth/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("api/", include(router.urls)),
    path("webhooks/messenger/", messenger_webhook, name="messenger-webhook"),
    path("webhooks/whatsapp/", whatsapp_webhook, name="whatsapp-webhook"),
    path("", TemplateView.as_view(template_name="index.html"), name="app"),
]
