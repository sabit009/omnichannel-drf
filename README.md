# Omnichannel Inbox — Facebook Messenger + WhatsApp

A shared team inbox built with **Django REST Framework**. Messages from Facebook Page Messenger and the WhatsApp Cloud API arrive in one list. Agents can claim, assign, tag, prioritise and answer them, and leave internal notes for each other. A small single-page UI (vanilla JS, no build step) is included so you can try the whole flow in a browser.

## Features

| Requirement | Where it is implemented |
|---|---|
| **Accounts & roles** (Admin / Agent), JWT login | `apps/accounts` — custom `User.role`, `/api/auth/token/`, `/api/users/` (admin only) |
| **Channel setup**: add/manage Facebook Pages & WhatsApp numbers | `apps/integrations` — `Channel` model, `/api/channels/` (admin write, agent read). Tokens are write-only. |
| **Receive messages** | `/webhooks/messenger/`, `/webhooks/whatsapp/`: Meta verification handshake, `X-Hub-Signature-256` check, text and media/location parsing, de-duplication, delivery/read receipts |
| **Auto-save customers & chats** | First message creates a `Customer`. All messages from that customer are grouped into one `Conversation`. A resolved chat re-opens when the customer writes again. |
| **Unified inbox**, newest first | `GET /api/conversations/`, ordered by `-last_message_at` across both platforms |
| **Assign / claim** | `POST /conversations/{id}/assign/` (admin), `POST /conversations/{id}/claim/` (atomic, returns 409 if already taken). Replying to an unassigned chat claims it automatically. |
| **Reply to customers** | `POST /conversations/{id}/messages/`, sent through the Graph API (Messenger Send API / WhatsApp Cloud API) |
| **Private team notes** | `GET/POST /conversations/{id}/notes/`, stored separately and never sent to the platform |
| **Status / priority / tags** | `PATCH /conversations/{id}/` with `status`, `priority`, `tag_ids`. `/api/tags/` to manage tags. |
| **Unread tracking** | `unread_count` goes up atomically on each inbound message. `POST /conversations/{id}/mark-read/` resets it. |
| **Search & filter** | `?search=` (customer name/phone or any message text), `platform`, `status`, `priority`, `tag`, `assigned_to` (`<id>`, `me` or `none`), `unread`, `channel` |
| **Quick replies** | `/api/quick-replies/`, shared by the whole team. In the composer, type `/shortcut` or click ⚡. |

### Permission model
- **Admin**: everything. That covers team accounts, channels, every conversation, and assigning chats.
- **Agent**: sees the **unassigned queue plus chats assigned to them**. They can claim, reply, add notes and change status, priority and tags on those chats. They can't see or act on chats assigned to other agents, and they can't manage users or channels.

## Quick start (about 2 minutes)

Requires Python 3.11+.

```bash
git clone <this-repo> omnichannel-drf && cd omnichannel-drf
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py seed_demo          # demo users, 2 channels, tags, quick replies, sample chats
python manage.py runserver
```

Open http://127.0.0.1:8000 and sign in:

| User | Password | Role |
|---|---|---|
| `admin` | `admin123` | Admin |
| `agent1` | `agent123` | Agent |
| `agent2` | `agent123` | Agent |

### Simulate incoming messages (no Meta app needed)

In a second terminal, with the server running:

```bash
python manage.py simulate_message whatsapp "Hi, where is my order #4521?" --from 8801711000001 --name "Rahim Uddin"
python manage.py simulate_message messenger "Do you ship to Chittagong?" --from 7000000000000003
```

The command builds the **same JSON payload Meta sends** and POSTs it to the webhook URL. If `META_APP_SECRET` is set, it signs the request the same way Meta does. The message goes through the real ingestion path, and the inbox picks it up within about 4 seconds (the UI polls).

While `OUTBOUND_MODE=mock` (the default), replies are stored and marked *sent* but nothing goes to Meta. That lets you demo the full flow without a reviewed Meta app.

### Run the tests

```bash
python manage.py test
```

There are 23 tests. They cover webhook verification, signature validation, customer and conversation creation, de-duplication, echo handling, delivery receipts, role permissions, claiming, replies (mock mode and live mode with the Graph API mocked), notes, status/priority/tags, unread reset, search and filters, and quick replies.

## Connecting real Facebook / WhatsApp accounts

1. **Expose your server over HTTPS.** Meta only calls HTTPS webhooks, so for local work use a tunnel, e.g. `ngrok http 8000`. Add the https URL to `DJANGO_CSRF_TRUSTED_ORIGINS`.
2. **Create a Meta app** at <https://developers.facebook.com/apps> (type *Business*) and add the **Messenger** and/or **WhatsApp** products.
3. In `.env`, set `META_APP_SECRET` (App settings → Basic), choose any `META_VERIFY_TOKEN`, and set `OUTBOUND_MODE=live`. Restart the server.
4. **Messenger**
   - Messenger → Settings → *Webhooks*: callback URL `https://<host>/webhooks/messenger/`, verify token = `META_VERIFY_TOKEN`. Subscribe to `messages`, `message_deliveries` and `message_echoes`.
   - Link your Facebook Page and generate a **Page access token**.
   - In the app UI go to **Channels → Add channel**: platform *Facebook Messenger*, **Facebook Page ID**, and the page access token.
5. **WhatsApp**
   - WhatsApp → Configuration → Webhook: callback URL `https://<host>/webhooks/whatsapp/`, same verify token. Subscribe to the `messages` field.
   - In the app UI go to **Channels → Add channel**: platform *WhatsApp*, the **Phone number ID** (not the phone number itself), and a permanent **System User access token** with `whatsapp_business_messaging` permission.
6. Message your Page, or the WhatsApp number, from a test account. The conversation appears in the inbox, and replies go back through the Graph API.

> **Platform rules to keep in mind.** WhatsApp only allows free-form replies within **24 hours** of the customer's last message. Outside that window you need an approved template. Messenger has a similar 24-hour standard messaging window. If Meta rejects a reply, the message is saved with status `failed` and the error text is shown in the chat.

## API overview

All endpoints except the webhooks require `Authorization: Bearer <access token>`.

```
POST   /api/auth/token/                     {username, password} -> {access, refresh}
POST   /api/auth/token/refresh/
GET    /api/users/me/
GET    /api/users/agents/                   brief list for assignment dropdowns
CRUD   /api/users/                          admin only (DELETE deactivates)
CRUD   /api/channels/                       admin write, everyone read

GET    /api/conversations/?search=&platform=&status=&priority=&tag=&assigned_to=&unread=
GET    /api/conversations/summary/          counts for the sidebar
GET    /api/conversations/{id}/
PATCH  /api/conversations/{id}/             {status, priority, tag_ids}
POST   /api/conversations/{id}/assign/      {user_id | null}   admin only
POST   /api/conversations/{id}/claim/
POST   /api/conversations/{id}/mark-read/
GET    /api/conversations/{id}/messages/
POST   /api/conversations/{id}/messages/    {text}             -> sends to customer
GET    /api/conversations/{id}/notes/
POST   /api/conversations/{id}/notes/       {body}             internal only

CRUD   /api/tags/                           create: anyone, edit/delete: admin
CRUD   /api/quick-replies/?q=               edit/delete: creator or admin

GET/POST /webhooks/messenger/               Meta webhook (verify + events)
GET/POST /webhooks/whatsapp/
```

Example:

```bash
TOKEN=$(curl -s -X POST localhost:8000/api/auth/token/ -H 'Content-Type: application/json' \
  -d '{"username":"agent1","password":"agent123"}' | python -c 'import sys,json;print(json.load(sys.stdin)["access"])')
curl -H "Authorization: Bearer $TOKEN" "localhost:8000/api/conversations/?platform=whatsapp&status=open"
```

## Project layout

```
config/                 settings, urls
apps/accounts/          User (role), user management API, permissions
apps/integrations/      Channel model, webhooks, Graph API client, payload builders
apps/inbox/             Customer, Conversation, Message, Note, Tag, QuickReply,
                        services (ingest/send), API, filters, tests,
                        management commands: seed_demo, simulate_message
templates/index.html    SPA shell
static/app.js, app.css  frontend (vanilla JS)
```

## Design notes and trade-offs
- **One conversation per customer per channel.** It's the simplest model that matches "group their messages into a single conversation". A resolved conversation re-opens when the customer writes again.
- **Webhooks are processed synchronously.** That's fine at this scale. For production, push the raw payload onto a queue (Celery/RQ) and return 200 straight away, because Meta retries slow webhooks.
- **Live updates use polling** (every 4s) to keep the stack simple. Django Channels and WebSockets would be the next step.
- **Unread counts are per conversation** (shared by the team), not per user.
- **Inbox ordering** uses the server's receive/send time. WhatsApp timestamps have 1-second resolution and Messenger's are in milliseconds, so platform timestamps alone don't order reliably across channels.
- **Access tokens** are write-only in the API but stored in plain text in the DB. Encrypt them at rest (e.g. with `django-fernet-fields`) for production.
