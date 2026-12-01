# Demo video script (about 4–5 minutes)

Setup before recording:
```bash
rm -f db.sqlite3 && python manage.py migrate && python manage.py seed_demo && python manage.py runserver
```
Keep a second terminal open for `simulate_message`. Use two browser windows, normal and incognito, so you can be logged in as admin and as an agent at the same time.

1. **Login & roles** (admin window): sign in as `admin / admin123`. Point out the *Channels* and *Team* tabs, which only admins see.
2. **Team**: create a new agent, e.g. `agent3`. Mention that deleting a user deactivates them so the chat history stays intact.
3. **Channels**: show the Facebook Page and WhatsApp number, plus the webhook URLs. Add a channel to show the form, and point out that the token is write-only.
4. **Receive messages**: in the terminal run
   `python manage.py simulate_message whatsapp "Hi! Where is my order #4521?" --from 8801711000001 --name "Rahim Uddin"`
   and `python manage.py simulate_message messenger "Do you have the hoodie in XL?" --from 7000000000000009`.
   The conversations jump to the top of the unified list with unread badges. A new customer was created automatically.
5. **Unread**: click a conversation. The unread badge clears (mark-read). Send another simulated message and the badge and "Mark as read" button come back.
6. **Assign**: as admin, assign Rahim's chat to *Karim Hasan (agent1)* in the right-hand panel.
7. **Agent view** (incognito window, `agent1 / agent123`): the agent sees their chat plus the unassigned queue, but not chats assigned to other agents. Open an unassigned Messenger chat and click **Claim**.
8. **Reply + quick reply**: type `/` in the composer, pick *Delivery time*, then send. Show that it appears as an outgoing bubble marked *sent*.
9. **Internal note**: switch to *🔒 Internal note* and add "VIP customer – offer free shipping". It appears as a yellow note visible only inside the team inbox.
10. **Status / priority / tags**: set Pending → High, add the `vip` tag, and create a new tag with "+ new".
11. **Search & filter**: search "hoodie" (matches message text) and "Rahim" (matches the customer name). Then filter by WhatsApp, Status = Pending, Tag = vip, and Assignee = agent1. Show the quick views: Mine, Unassigned, Unread.
12. **Quick replies page**: add a new template and use it right away with `/shortcut`.
13. **Close the loop**: mark the chat Resolved, then simulate another message from that customer. The chat re-opens automatically.
14. (Optional) Run `python manage.py test` to show 23 passing tests, and briefly show the live Meta setup section of the README.
