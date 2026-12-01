import hashlib
import hmac
import json

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.integrations import payloads
from apps.integrations.models import Channel
from apps.inbox.models import Conversation, Customer, Message, Note, QuickReply, Tag

User = get_user_model()


class BaseInboxTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin", password="pass1234", role="admin")
        self.agent = User.objects.create_user("agent", password="pass1234", role="agent")
        self.agent2 = User.objects.create_user("agent2", password="pass1234", role="agent")
        self.fb = Channel.objects.create(platform="messenger", name="Page", external_id="PAGE1")
        self.wa = Channel.objects.create(platform="whatsapp", name="WA", external_id="PNID1")
        self.client = APIClient()

    def login(self, user):
        self.client.force_authenticate(user)

    def post_webhook(self, path, body, secret=None):
        raw = json.dumps(body).encode()
        headers = {}
        if secret:
            headers["HTTP_X_HUB_SIGNATURE_256"] = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        return self.client.post(path, data=raw, content_type="application/json", **headers)

    def wa_msg(self, text, wa_id="8801700000001", name="Rahim"):
        return self.post_webhook("/webhooks/whatsapp/", payloads.whatsapp_text("PNID1", wa_id, name, text))

    def fb_msg(self, text, psid="PSID1"):
        return self.post_webhook("/webhooks/messenger/", payloads.messenger_text("PAGE1", psid, text))


class WebhookTests(BaseInboxTest):
    @override_settings(META_VERIFY_TOKEN="tok")
    def test_verification_handshake(self):
        ok = self.client.get("/webhooks/messenger/", {"hub.mode": "subscribe", "hub.verify_token": "tok",
                                                      "hub.challenge": "abc"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.content, b"abc")
        bad = self.client.get("/webhooks/whatsapp/", {"hub.mode": "subscribe", "hub.verify_token": "nope",
                                                      "hub.challenge": "abc"})
        self.assertEqual(bad.status_code, 403)

    @override_settings(META_APP_SECRET="s3cret")
    def test_signature_required_when_secret_set(self):
        body = payloads.whatsapp_text("PNID1", "880", "X", "hi")
        self.assertEqual(self.post_webhook("/webhooks/whatsapp/", body).status_code, 403)
        self.assertEqual(self.post_webhook("/webhooks/whatsapp/", body, secret="wrong").status_code, 403)
        self.assertEqual(self.post_webhook("/webhooks/whatsapp/", body, secret="s3cret").status_code, 200)

    def test_whatsapp_creates_customer_and_groups_conversation(self):
        self.wa_msg("hello")
        self.wa_msg("are you there?")
        self.assertEqual(Customer.objects.count(), 1)
        customer = Customer.objects.get()
        self.assertEqual(customer.name, "Rahim")
        self.assertEqual(customer.phone, "+8801700000001")
        conv = Conversation.objects.get()
        self.assertEqual(conv.messages.count(), 2)
        self.assertEqual(conv.unread_count, 2)
        self.assertEqual(conv.last_message_preview, "are you there?")

    def test_messenger_creates_customer(self):
        self.fb_msg("hi from fb")
        conv = Conversation.objects.get()
        self.assertEqual(conv.platform, "messenger")
        self.assertTrue(conv.customer.name)  # fallback name assigned

    def test_duplicate_delivery_ignored(self):
        body = payloads.messenger_text("PAGE1", "PSID1", "hi", mid="m_dup")
        self.post_webhook("/webhooks/messenger/", body)
        self.post_webhook("/webhooks/messenger/", body)
        self.assertEqual(Message.objects.count(), 1)
        self.assertEqual(Conversation.objects.get().unread_count, 1)

    def test_unknown_channel_ignored(self):
        self.post_webhook("/webhooks/whatsapp/", payloads.whatsapp_text("OTHER", "1", "x", "hi"))
        self.assertEqual(Message.objects.count(), 0)

    def test_echo_ignored(self):
        body = payloads.messenger_text("PAGE1", "PSID1", "echo")
        body["entry"][0]["messaging"][0]["message"]["is_echo"] = True
        self.post_webhook("/webhooks/messenger/", body)
        self.assertEqual(Message.objects.count(), 0)

    def test_resolved_conversation_reopens_on_new_message(self):
        self.wa_msg("first")
        Conversation.objects.update(status="resolved")
        self.wa_msg("again")
        self.assertEqual(Conversation.objects.get().status, "open")

    def test_whatsapp_status_updates_outbound_message(self):
        self.wa_msg("hi")
        conv = Conversation.objects.get()
        msg = Message.objects.create(conversation=conv, direction="out", text="yo", external_id="wamid.X",
                                     status="sent")
        self.post_webhook("/webhooks/whatsapp/", payloads.whatsapp_status("PNID1", "wamid.X", "read", "880"))
        msg.refresh_from_db()
        self.assertEqual(msg.status, "read")


class InboxApiTests(BaseInboxTest):
    def test_jwt_login(self):
        resp = self.client.post("/api/auth/token/", {"username": "agent", "password": "pass1234"})
        self.assertEqual(resp.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + resp.data["access"])
        self.assertEqual(self.client.get("/api/users/me/").data["role"], "agent")

    def test_unified_inbox_sorted_by_latest(self):
        self.wa_msg("wa first")
        self.fb_msg("fb second")
        self.login(self.admin)
        results = self.client.get("/api/conversations/").data["results"]
        self.assertEqual([c["platform"] for c in results], ["messenger", "whatsapp"])
        self.wa_msg("wa third")
        results = self.client.get("/api/conversations/").data["results"]
        self.assertEqual(results[0]["platform"], "whatsapp")

    def test_admin_assigns_and_agent_visibility(self):
        self.wa_msg("a", wa_id="1")
        self.wa_msg("b", wa_id="2")
        c1, c2 = Conversation.objects.order_by("id")
        self.login(self.agent)
        self.assertEqual(self.client.post(f"/api/conversations/{c1.id}/assign/", {"user_id": self.agent.id}).status_code, 403)
        self.login(self.admin)
        resp = self.client.post(f"/api/conversations/{c1.id}/assign/", {"user_id": self.agent2.id}, format="json")
        self.assertEqual(resp.status_code, 200)
        # agent sees only unassigned (c2), not c1 assigned to agent2
        self.login(self.agent)
        ids = [c["id"] for c in self.client.get("/api/conversations/").data["results"]]
        self.assertEqual(ids, [c2.id])
        self.assertEqual(self.client.get(f"/api/conversations/{c1.id}/").status_code, 404)

    def test_claim(self):
        self.wa_msg("a")
        conv = Conversation.objects.get()
        self.login(self.agent)
        self.assertEqual(self.client.post(f"/api/conversations/{conv.id}/claim/").status_code, 200)
        conv.refresh_from_db()
        self.assertEqual(conv.assigned_to, self.agent)
        self.login(self.agent2)
        # agent2 can no longer even see it
        self.assertEqual(self.client.post(f"/api/conversations/{conv.id}/claim/").status_code, 404)
        self.login(self.admin)
        self.assertEqual(self.client.post(f"/api/conversations/{conv.id}/claim/").status_code, 409)

    def test_reply_mock_mode(self):
        self.fb_msg("hi")
        conv = Conversation.objects.get()
        self.login(self.agent)
        resp = self.client.post(f"/api/conversations/{conv.id}/messages/", {"text": "Hello!"})
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["direction"], "out")
        self.assertEqual(resp.data["status"], "sent")
        conv.refresh_from_db()
        self.assertEqual(conv.assigned_to, self.agent)  # reply auto-claims
        self.assertEqual(conv.last_message_preview, "Hello!")

    @override_settings(OUTBOUND_MODE="live")
    def test_reply_live_mode_calls_graph_api(self):
        from unittest import mock
        self.wa.access_token = "TOKEN"
        self.wa.save()
        self.wa_msg("hi", wa_id="8801700000009")
        conv = Conversation.objects.get()
        self.login(self.admin)
        fake = mock.Mock(status_code=200, json=lambda: {"messages": [{"id": "wamid.REAL"}]})
        with mock.patch("apps.integrations.meta_client.requests.post", return_value=fake) as post:
            resp = self.client.post(f"/api/conversations/{conv.id}/messages/", {"text": "Hey"})
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["external_id"], "wamid.REAL")
        url = post.call_args.args[0]
        self.assertTrue(url.endswith("/PNID1/messages"))
        self.assertEqual(post.call_args.kwargs["json"]["to"], "8801700000009")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer TOKEN")

    def test_agent_cannot_reply_to_other_agents_chat(self):
        self.fb_msg("hi")
        conv = Conversation.objects.get()
        conv.assigned_to = self.agent2
        conv.save()
        self.login(self.agent)
        self.assertEqual(self.client.post(f"/api/conversations/{conv.id}/messages/", {"text": "x"}).status_code, 404)

    def test_notes_are_internal(self):
        self.fb_msg("hi")
        conv = Conversation.objects.get()
        self.login(self.agent)
        resp = self.client.post(f"/api/conversations/{conv.id}/notes/", {"body": "VIP customer"})
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(Note.objects.count(), 1)
        # note does not appear as a message and nothing is sent
        self.assertEqual(conv.messages.filter(direction="out").count(), 0)
        self.assertEqual(len(self.client.get(f"/api/conversations/{conv.id}/notes/").data), 1)

    def test_status_priority_tags_update(self):
        self.fb_msg("hi")
        conv = Conversation.objects.get()
        tag = Tag.objects.create(name="vip")
        self.login(self.agent)
        resp = self.client.patch(f"/api/conversations/{conv.id}/",
                                 {"status": "pending", "priority": "high", "tag_ids": [tag.id]}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["status"], "pending")
        self.assertEqual(resp.data["priority"], "high")
        self.assertEqual([t["name"] for t in resp.data["tags"]], ["vip"])
        bad = self.client.patch(f"/api/conversations/{conv.id}/", {"status": "nope"}, format="json")
        self.assertEqual(bad.status_code, 400)

    def test_mark_read_resets_unread(self):
        self.wa_msg("1")
        self.wa_msg("2")
        conv = Conversation.objects.get()
        self.login(self.agent)
        self.assertEqual(self.client.get(f"/api/conversations/{conv.id}/").data["unread_count"], 2)
        resp = self.client.post(f"/api/conversations/{conv.id}/mark-read/")
        self.assertEqual(resp.data["unread_count"], 0)

    def test_search_and_filters(self):
        self.wa_msg("where is my refund", wa_id="1", name="Rahim")
        self.wa_msg("hello", wa_id="2", name="Fatema")
        self.fb_msg("refund please", psid="P9")
        tag = Tag.objects.create(name="billing")
        rahim = Conversation.objects.get(customer__name="Rahim")
        rahim.tags.add(tag)
        rahim.priority = "high"
        rahim.assigned_to = self.agent
        rahim.save()
        self.login(self.admin)

        def ids(**params):
            return {c["customer"]["name"] for c in self.client.get("/api/conversations/", params).data["results"]}

        self.assertEqual(ids(search="fatema"), {"Fatema"})
        self.assertEqual(len(ids(search="refund")), 2)
        self.assertEqual(ids(platform="whatsapp"), {"Rahim", "Fatema"})
        self.assertEqual(ids(tag="billing"), {"Rahim"})
        self.assertEqual(ids(tag=str(tag.id)), {"Rahim"})
        self.assertEqual(ids(priority="high"), {"Rahim"})
        self.assertEqual(ids(assigned_to=str(self.agent.id)), {"Rahim"})
        self.assertEqual(len(ids(assigned_to="none")), 2)
        self.assertEqual(ids(status="open", platform="whatsapp", search="refund"), {"Rahim"})

    def test_quick_replies_permissions(self):
        self.login(self.agent)
        resp = self.client.post("/api/quick-replies/", {"title": "Hi", "shortcut": "hi", "body": "Hello!"})
        self.assertEqual(resp.status_code, 201)
        qr_id = resp.data["id"]
        self.login(self.agent2)
        self.assertEqual(len(self.client.get("/api/quick-replies/").data), 1)
        self.assertEqual(self.client.delete(f"/api/quick-replies/{qr_id}/").status_code, 403)
        self.login(self.admin)
        self.assertEqual(self.client.delete(f"/api/quick-replies/{qr_id}/").status_code, 204)
        self.assertFalse(QuickReply.objects.exists())


class AdminManagementTests(BaseInboxTest):
    def test_only_admin_manages_channels(self):
        data = {"platform": "whatsapp", "name": "New", "external_id": "PN2", "access_token": "secret"}
        self.login(self.agent)
        self.assertEqual(self.client.post("/api/channels/", data).status_code, 403)
        self.assertEqual(self.client.get("/api/channels/").status_code, 200)
        self.login(self.admin)
        resp = self.client.post("/api/channels/", data)
        self.assertEqual(resp.status_code, 201)
        self.assertNotIn("access_token", resp.data)
        self.assertTrue(resp.data["has_access_token"])

    def test_only_admin_manages_users(self):
        data = {"username": "new", "password": "abcdef12", "role": "agent"}
        self.login(self.agent)
        self.assertEqual(self.client.post("/api/users/", data).status_code, 403)
        self.login(self.admin)
        self.assertEqual(self.client.post("/api/users/", data).status_code, 201)
        self.assertTrue(User.objects.get(username="new").check_password("abcdef12"))
