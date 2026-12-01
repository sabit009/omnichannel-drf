import django_filters
from django.db.models import Exists, OuterRef, Q

from apps.integrations.models import Platform

from .models import Conversation, Message


class ConversationFilter(django_filters.FilterSet):
    """Query params:
    search=<text>          customer name / phone or any message text
    platform=messenger|whatsapp
    status=open|pending|resolved   (comma separated allowed)
    priority=low|medium|high       (comma separated allowed)
    tag=<tag id or name>
    assigned_to=<user id>|me|none
    channel=<channel id>
    unread=true
    """

    search = django_filters.CharFilter(method="filter_search")
    platform = django_filters.ChoiceFilter(choices=Platform.choices)
    status = django_filters.BaseInFilter(field_name="status")
    priority = django_filters.BaseInFilter(field_name="priority")
    tag = django_filters.CharFilter(method="filter_tag")
    assigned_to = django_filters.CharFilter(method="filter_assigned")
    channel = django_filters.NumberFilter(field_name="channel_id")
    unread = django_filters.BooleanFilter(method="filter_unread")

    class Meta:
        model = Conversation
        fields = ["search", "platform", "status", "priority", "tag", "assigned_to", "channel", "unread"]

    def filter_search(self, qs, name, value):
        value = value.strip()
        if not value:
            return qs
        matching_messages = Message.objects.filter(conversation=OuterRef("pk"), text__icontains=value)
        return qs.filter(
            Q(customer__name__icontains=value)
            | Q(customer__phone__icontains=value)
            | Exists(matching_messages)
        )

    def filter_tag(self, qs, name, value):
        if value.isdigit():
            return qs.filter(tags__id=int(value))
        return qs.filter(tags__name__iexact=value)

    def filter_assigned(self, qs, name, value):
        if value == "me":
            return qs.filter(assigned_to=self.request.user)
        if value in ("none", "unassigned"):
            return qs.filter(assigned_to__isnull=True)
        if value.isdigit():
            return qs.filter(assigned_to_id=int(value))
        return qs.none()

    def filter_unread(self, qs, name, value):
        if value is True:
            return qs.filter(unread_count__gt=0)
        if value is False:
            return qs.filter(unread_count=0)
        return qs
