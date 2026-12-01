/* Omnichannel Inbox – single-page frontend talking to the DRF API. No build step. */
(() => {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const app = $("#app");

  const PLATFORM = { messenger: { label: "Messenger", icon: "f" }, whatsapp: { label: "WhatsApp", icon: "w" } };
  const POLL_MS = 4000;

  const S = {
    me: null,
    page: "inbox",
    convs: [],
    activeId: null,
    active: null,
    timelineSig: "",
    detailsSig: "",
    view: "all",
    filters: { search: "", platform: "", status: "", priority: "", tag: "", assigned_to: "" },
    tags: [],
    agents: [],
    quickReplies: [],
    composerMode: "reply",
    summary: null,
    pollTimer: null,
  };

  // ------------------------------------------------------------------ API
  const tokens = {
    get access() { return localStorage.getItem("access"); },
    get refresh() { return localStorage.getItem("refresh"); },
    set(a, r) { localStorage.setItem("access", a); if (r) localStorage.setItem("refresh", r); },
    clear() { localStorage.removeItem("access"); localStorage.removeItem("refresh"); },
  };

  async function api(path, { method = "GET", body, retry = true } = {}) {
    const headers = { "Content-Type": "application/json" };
    if (tokens.access) headers.Authorization = `Bearer ${tokens.access}`;
    const res = await fetch(`/api/${path}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    if (res.status === 401 && retry && tokens.refresh) {
      const r = await fetch("/api/auth/token/refresh/", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh: tokens.refresh }) });
      if (r.ok) { tokens.set((await r.json()).access); return api(path, { method, body, retry: false }); }
      logout();
      throw new Error("Session expired");
    }
    if (res.status === 204) return null;
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(formatError(data) || `HTTP ${res.status}`);
      err.status = res.status; err.data = data;
      throw err;
    }
    return data;
  }

  function formatError(data) {
    if (!data || typeof data !== "object") return "";
    if (data.detail) return data.detail;
    return Object.entries(data).map(([k, v]) => `${k}: ${[].concat(v).join(" ")}`).join("; ");
  }

  function toast(msg, isErr = false) {
    const t = document.createElement("div");
    t.className = "toast" + (isErr ? " err" : "");
    t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(() => t.remove(), 3000);
  }

  // ------------------------------------------------------------------ helpers
  const isAdmin = () => S.me && S.me.role === "admin";
  const initials = (name) => (name || "?").split(/\s+/).map((p) => p[0]).slice(0, 2).join("").toUpperCase();
  const hue = (s) => [...String(s)].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);

  function timeAgo(iso) {
    const d = new Date(iso), diff = (Date.now() - d) / 1000;
    if (diff < 60) return "now";
    if (diff < 3600) return `${Math.floor(diff / 60)}m`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h`;
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  }
  const clock = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  function avatar(c) {
    const name = c.customer.name || c.customer.external_id;
    return `<div class="avatar" style="background:hsl(${hue(name)} 45% 55%)">${esc(initials(name))}
      <span class="plat plat-${c.platform}">${PLATFORM[c.platform].icon}</span></div>`;
  }
  const tagChip = (t) => `<span class="chip" style="background:${esc(t.color)}22;color:${esc(t.color)}">${esc(t.name)}</span>`;
  const statusChip = (s) => `<span class="chip status-${s}">${s}</span>`;
  const prioChip = (p) => (p === "medium" ? "" : `<span class="chip prio-${p}">${p}</span>`);

  // ------------------------------------------------------------------ auth
  function renderLogin(error = "") {
    stopPolling();
    app.innerHTML = `
      <div class="login"><form id="login-form">
        <h1>Omnichannel Inbox</h1>
        <div class="muted">Messenger + WhatsApp, one inbox.</div>
        <label>Username</label><input name="username" autocomplete="username" required autofocus>
        <label>Password</label><input name="password" type="password" autocomplete="current-password" required>
        <div class="error small" style="margin-top:8px">${esc(error)}</div>
        <button class="primary">Sign in</button>
      </form></div>`;
    $("#login-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const f = new FormData(e.target);
      const res = await fetch("/api/auth/token/", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: f.get("username"), password: f.get("password") }) });
      if (!res.ok) return renderLogin("Invalid username or password.");
      const d = await res.json();
      tokens.set(d.access, d.refresh);
      boot();
    });
  }

  function logout() { tokens.clear(); S.me = null; S.activeId = null; renderLogin(); }

  // ------------------------------------------------------------------ shell
  function renderShell() {
    const nav = [["inbox", "Inbox"], ["quick-replies", "Quick replies"]];
    if (isAdmin()) nav.push(["channels", "Channels"], ["team", "Team"]);
    app.innerHTML = `
      <div class="shell">
        <header class="topbar">
          <div class="brand">💬 Omnichannel</div>
          <nav>${nav.map(([k, l]) => `<a href="#${k}" class="${S.page === k ? "active" : ""}">${l}${k === "inbox" ? ' <span id="nav-unread"></span>' : ""}</a>`).join("")}</nav>
          <div class="me">${esc(S.me.display_name)} <span class="role-pill">${S.me.role}</span><button id="logout">Log out</button></div>
        </header>
        <main class="main" id="main"></main>
      </div>`;
    $("#logout").onclick = logout;
  }

  function route() {
    const page = (location.hash || "#inbox").slice(1);
    const allowed = ["inbox", "quick-replies"].concat(isAdmin() ? ["channels", "team"] : []);
    S.page = allowed.includes(page) ? page : "inbox";
    renderShell();
    ({ inbox: renderInbox, "quick-replies": renderQuickRepliesPage, channels: renderChannelsPage, team: renderTeamPage })[S.page]();
  }

  // ------------------------------------------------------------------ inbox
  function renderInbox() {
    $("#main").innerHTML = `
      <div class="inbox">
        <section class="col">
          <div class="list-head">
            <input type="search" id="f-search" placeholder="Search customer or message text…" value="${esc(S.filters.search)}">
            <div class="views" id="views"></div>
            <div class="filters">
              <select id="f-platform"><option value="">All platforms</option><option value="messenger">Messenger</option><option value="whatsapp">WhatsApp</option></select>
              <select id="f-status"><option value="">Any status</option><option value="open">Open</option><option value="pending">Pending</option><option value="resolved">Resolved</option></select>
              <select id="f-priority"><option value="">Any priority</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></select>
              <select id="f-tag"><option value="">Any tag</option></select>
              <select id="f-assigned_to" style="grid-column:1/-1"><option value="">Any assignee</option></select>
            </div>
          </div>
          <div class="conv-list" id="conv-list"><div class="empty">Loading…</div></div>
        </section>
        <section class="col" id="conv-pane"><div class="empty" style="margin:auto">Select a conversation</div></section>
        <aside class="col details" id="details"></aside>
      </div>`;

    fillFilterOptions();
    for (const k of ["platform", "status", "priority", "tag", "assigned_to"]) {
      const el = $(`#f-${k}`);
      el.value = S.filters[k];
      el.onchange = () => { S.filters[k] = el.value; S.view = "custom"; renderViews(); loadList(); };
    }
    let t;
    $("#f-search").oninput = (e) => { clearTimeout(t); t = setTimeout(() => { S.filters.search = e.target.value; loadList(); }, 250); };
    renderViews();
    loadList();
    if (S.activeId) openConversation(S.activeId);
    startPolling();
  }

  function fillFilterOptions() {
    const tagSel = $("#f-tag"), asSel = $("#f-assigned_to");
    if (!tagSel) return;
    tagSel.innerHTML = `<option value="">Any tag</option>` + S.tags.map((t) => `<option value="${t.id}">${esc(t.name)}</option>`).join("");
    asSel.innerHTML = `<option value="">Any assignee</option><option value="me">Assigned to me</option><option value="none">Unassigned</option>` +
      S.agents.map((a) => `<option value="${a.id}">${esc(a.display_name)}</option>`).join("");
    tagSel.value = S.filters.tag; asSel.value = S.filters.assigned_to;
  }

  const VIEWS = {
    all: { label: "All", f: {} },
    mine: { label: "Mine", f: { assigned_to: "me" } },
    unassigned: { label: "Unassigned", f: { assigned_to: "none" } },
    open: { label: "Open", f: { status: "open" } },
    unread: { label: "Unread", f: {} },
  };

  function renderViews() {
    const sm = S.summary || {};
    const counts = { all: sm.total, mine: sm.mine, unassigned: sm.unassigned, open: sm.open, unread: sm.unread_conversations };
    $("#views").innerHTML = Object.entries(VIEWS).map(([k, v]) =>
      `<button data-view="${k}" class="${S.view === k ? "active" : ""}">${v.label}${counts[k] != null ? ` · ${counts[k]}` : ""}</button>`).join("");
    $$("#views button").forEach((b) => (b.onclick = () => {
      S.view = b.dataset.view;
      Object.assign(S.filters, { platform: "", status: "", priority: "", tag: "", assigned_to: "" }, VIEWS[S.view].f);
      for (const k of ["platform", "status", "priority", "tag", "assigned_to"]) $(`#f-${k}`).value = S.filters[k];
      renderViews(); loadList();
    }));
  }

  async function loadList() {
    const params = new URLSearchParams();
    for (const [k, v] of Object.entries(S.filters)) if (v) params.set(k, v);
    if (S.view === "unread") params.set("unread", "true");
    try {
      const [data, summary] = await Promise.all([api(`conversations/?${params}`), api("conversations/summary/")]);
      S.convs = data.results;
      S.summary = summary;
      renderList();
      if ($("#views")) renderViews();
      const nu = $("#nav-unread");
      if (nu) nu.innerHTML = summary.unread_messages ? `<span class="badge">${summary.unread_messages}</span>` : "";
    } catch (e) { if (e.status !== 401) console.error(e); }
  }

  function renderList() {
    const el = $("#conv-list");
    if (!el) return;
    if (!S.convs.length) { el.innerHTML = `<div class="empty">No conversations match.</div>`; return; }
    el.innerHTML = S.convs.map((c) => `
      <div class="conv ${c.id === S.activeId ? "active" : ""} ${c.unread_count ? "unread" : ""}" data-id="${c.id}">
        ${avatar(c)}
        <div style="min-width:0">
          <div class="name">${esc(c.customer.name || c.customer.external_id)}</div>
          <div class="preview">${esc(c.last_message_preview)}</div>
          <div class="chips">${statusChip(c.status)}${prioChip(c.priority)}${c.tags.map(tagChip).join("")}
            ${c.assigned_to ? `<span class="chip">👤 ${esc(c.assigned_to.display_name)}</span>` : `<span class="chip">unassigned</span>`}</div>
        </div>
        <div class="meta"><span>${timeAgo(c.last_message_at)}</span>${c.unread_count ? `<span class="badge">${c.unread_count}</span>` : ""}</div>
      </div>`).join("");
    $$(".conv", el).forEach((row) => (row.onclick = () => openConversation(Number(row.dataset.id))));
  }

  // ------------------------------------------------------------------ conversation pane
  async function openConversation(id) {
    const switching = S.activeId !== id || !$("#timeline");
    S.activeId = id;
    if (switching) { S.timelineSig = ""; S.detailsSig = ""; renderConvPane(); }
    $$(".conv").forEach((r) => r.classList.toggle("active", Number(r.dataset.id) === id));
    try {
      let conv = await api(`conversations/${id}/`);
      if (switching && conv.unread_count) {
        conv = await api(`conversations/${id}/mark-read/`, { method: "POST" });
        loadList();
      }
      S.active = conv;
      renderConvHeader(); renderDetails();
      await loadTimeline();
    } catch (e) {
      if (e.status === 404) { toast("Conversation no longer available to you", true); S.activeId = null; S.active = null; renderInbox(); }
    }
  }

  function renderConvPane() {
    $("#conv-pane").innerHTML = `
      <div class="conv-head" id="conv-head"></div>
      <div class="timeline" id="timeline"></div>
      <div class="composer" id="composer">
        <div class="tabs">
          <button data-mode="reply" class="active">Reply</button>
          <button data-mode="note" class="note-tab">🔒 Internal note</button>
          <span class="muted small" id="composer-hint" style="margin-left:auto"></span>
        </div>
        <textarea id="composer-text" placeholder="Type a reply… (/ for quick replies, Ctrl+Enter to send)"></textarea>
        <div class="actions">
          <div class="qr-pop"><button id="qr-btn" type="button">⚡ Quick replies</button><div class="qr-menu hidden" id="qr-menu"></div></div>
          <button class="primary" id="send-btn">Send</button>
        </div>
      </div>`;
    S.composerMode = "reply";
    $$("#composer .tabs button").forEach((b) => (b.onclick = () => setComposerMode(b.dataset.mode)));
    const ta = $("#composer-text");
    $("#send-btn").onclick = submitComposer;
    ta.addEventListener("keydown", (e) => {
      const menu = $("#qr-menu");
      if (!menu.classList.contains("hidden")) {
        const items = $$("div[data-id]", menu);
        let i = items.findIndex((x) => x.classList.contains("sel"));
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          i = (i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
          items.forEach((x, j) => x.classList.toggle("sel", j === i));
          return;
        }
        if (e.key === "Enter" && i >= 0) { e.preventDefault(); items[i].click(); return; }
        if (e.key === "Escape") { menu.classList.add("hidden"); return; }
      }
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); submitComposer(); }
    });
    ta.addEventListener("input", () => {
      const m = ta.value.match(/^\/(\S*)$/);
      if (m && S.composerMode === "reply") showQuickReplies(m[1]); else $("#qr-menu").classList.add("hidden");
    });
    $("#qr-btn").onclick = () => {
      const menu = $("#qr-menu");
      if (menu.classList.contains("hidden")) showQuickReplies(""); else menu.classList.add("hidden");
    };
  }

  function setComposerMode(mode) {
    S.composerMode = mode;
    $$("#composer .tabs button").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
    $("#composer").classList.toggle("note-mode", mode === "note");
    $("#composer-text").placeholder = mode === "note"
      ? "Write an internal note – only your team can see this…"
      : "Type a reply… (/ for quick replies, Ctrl+Enter to send)";
    $("#send-btn").textContent = mode === "note" ? "Add note" : "Send";
    $("#qr-btn").classList.toggle("hidden", mode === "note");
  }

  function showQuickReplies(query) {
    const q = query.toLowerCase();
    const list = S.quickReplies.filter((r) => !q || r.shortcut.toLowerCase().includes(q) || r.title.toLowerCase().includes(q));
    const menu = $("#qr-menu");
    menu.innerHTML = list.length
      ? list.map((r, i) => `<div data-id="${r.id}" class="${i === 0 ? "sel" : ""}"><b>/${esc(r.shortcut)} · ${esc(r.title)}</b><span>${esc(r.body.slice(0, 90))}</span></div>`).join("")
      : `<div class="muted small">No quick replies${q ? ` matching “${esc(q)}”` : ""}. Add some under “Quick replies”.</div>`;
    menu.classList.remove("hidden");
    $$("div[data-id]", menu).forEach((d) => (d.onclick = () => {
      const r = S.quickReplies.find((x) => x.id === Number(d.dataset.id));
      const ta = $("#composer-text");
      ta.value = r.body; ta.focus();
      menu.classList.add("hidden");
    }));
  }

  async function submitComposer() {
    const ta = $("#composer-text"), text = ta.value.trim();
    if (!text || !S.activeId) return;
    const btn = $("#send-btn"); btn.disabled = true;
    try {
      if (S.composerMode === "note") {
        await api(`conversations/${S.activeId}/notes/`, { method: "POST", body: { body: text } });
      } else {
        await api(`conversations/${S.activeId}/messages/`, { method: "POST", body: { text } });
      }
      ta.value = "";
    } catch (e) {
      toast(e.message || "Failed to send", true);
    } finally {
      btn.disabled = false;
      await loadTimeline();
      await refreshActive();
      loadList();
    }
  }

  function renderConvHeader() {
    const c = S.active;
    if (!c) return;
    const canClaim = !c.assigned_to;
    $("#conv-head").innerHTML = `
      ${avatar(c)}
      <div class="title">
        <h2>${esc(c.customer.name || c.customer.external_id)}</h2>
        <div class="small muted"><span class="chip plat plat-${c.platform}">${PLATFORM[c.platform].label}</span>
          via ${esc(c.channel.name)} · ${c.assigned_to ? `assigned to <b>${esc(c.assigned_to.display_name)}</b>` : "unassigned"}</div>
      </div>
      ${c.unread_count ? `<button id="mark-read">✓ Mark as read (${c.unread_count})</button>` : ""}
      ${canClaim ? `<button class="primary" id="claim">Claim</button>` : ""}`;
    const mr = $("#mark-read");
    if (mr) mr.onclick = async () => { S.active = await api(`conversations/${c.id}/mark-read/`, { method: "POST" }); renderConvHeader(); loadList(); };
    const cl = $("#claim");
    if (cl) cl.onclick = async () => {
      try { S.active = await api(`conversations/${c.id}/claim/`, { method: "POST" }); toast("Conversation claimed"); }
      catch (e) { toast(e.message, true); }
      renderConvHeader(); renderDetails(true); loadList();
    };
  }

  async function loadTimeline() {
    const id = S.activeId;
    if (!id || !$("#timeline")) return;
    const [msgs, notes] = await Promise.all([api(`conversations/${id}/messages/`), api(`conversations/${id}/notes/`)]);
    if (id !== S.activeId) return;
    const items = [...msgs.map((m) => ({ ...m, kind: "msg" })), ...notes.map((n) => ({ ...n, kind: "note" }))]
      .sort((a, b) => new Date(a.created_at) - new Date(b.created_at));
    const sig = items.map((i) => `${i.kind}${i.id}${i.status || ""}`).join(",");
    if (sig === S.timelineSig) return;
    const firstRender = !S.timelineSig;
    S.timelineSig = sig;
    const tl = $("#timeline");
    const atBottom = tl.scrollHeight - tl.scrollTop - tl.clientHeight < 80;
    let lastDay = "";
    tl.innerHTML = items.map((i) => {
      const day = new Date(i.created_at).toDateString();
      const sep = day !== lastDay ? `<div class="day-sep">${new Date(i.created_at).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })}</div>` : "";
      lastDay = day;
      if (i.kind === "note") {
        return `${sep}<div class="note"><div class="info">🔒 Internal note · ${esc(i.author?.display_name || "Unknown")} · ${clock(i.created_at)}</div>${esc(i.body)}</div>`;
      }
      const who = i.direction === "out" ? `${esc(i.sender?.display_name || "Agent")} · ` : "";
      const st = i.direction === "out" ? ` · ${i.status === "failed" ? `failed: ${esc(i.error)}` : i.status}` : "";
      return `${sep}<div class="msg ${i.direction} ${i.status === "failed" ? "failed" : ""}">${esc(i.text)}<div class="info">${who}${clock(i.created_at)}${st}</div></div>`;
    }).join("") || `<div class="empty">No messages yet.</div>`;
    if (atBottom || firstRender) tl.scrollTop = tl.scrollHeight;
  }

  async function refreshActive() {
    if (!S.activeId) return;
    try {
      S.active = await api(`conversations/${S.activeId}/`);
      renderConvHeader(); renderDetails();
    } catch (e) { if (e.status === 404) { S.activeId = null; S.active = null; renderInbox(); } }
  }

  // ------------------------------------------------------------------ details sidebar
  function renderDetails(force = false) {
    const c = S.active, el = $("#details");
    if (!c || !el) return;
    const sig = JSON.stringify([c.status, c.priority, c.tags.map((t) => t.id), c.assigned_to?.id, S.tags.length, S.agents.length]);
    if (!force && sig === S.detailsSig) return;
    S.detailsSig = sig;
    const tagIds = new Set(c.tags.map((t) => t.id));
    const opt = (v, cur, label) => `<option value="${v}" ${v === cur ? "selected" : ""}>${label}</option>`;
    el.innerHTML = `
      <h3>Status</h3>
      <select id="d-status">${opt("open", c.status, "🟢 Open")}${opt("pending", c.status, "🟡 Pending")}${opt("resolved", c.status, "✅ Resolved")}</select>
      <h3>Priority</h3>
      <select id="d-priority">${opt("low", c.priority, "Low")}${opt("medium", c.priority, "Medium")}${opt("high", c.priority, "🔴 High")}</select>
      <h3>Assigned to</h3>
      ${isAdmin()
        ? `<select id="d-assign"><option value="">— Unassigned —</option>${S.agents.map((a) => `<option value="${a.id}" ${a.id === c.assigned_to?.id ? "selected" : ""}>${esc(a.display_name)} (${a.role})</option>`).join("")}</select>`
        : `<div>${c.assigned_to ? esc(c.assigned_to.display_name) : `<span class="muted">Unassigned</span> <button class="link" id="d-claim">Claim it</button>`}</div>`}
      <h3>Tags</h3>
      <div class="tag-pick">${S.tags.map((t) => `<span class="chip ${tagIds.has(t.id) ? "" : "off"}" data-tag="${t.id}" style="${tagIds.has(t.id) ? `background:${esc(t.color)};color:#fff` : ""}">${esc(t.name)}</span>`).join("")}
        <span class="chip off" id="d-newtag">+ new</span></div>
      <h3>Customer</h3>
      <dl class="kv">
        <dt>Name</dt><dd>${esc(c.customer.name || "—")}</dd>
        <dt>Platform</dt><dd>${PLATFORM[c.platform].label}</dd>
        ${c.customer.phone ? `<dt>Phone</dt><dd>${esc(c.customer.phone)}</dd>` : ""}
        <dt>${c.platform === "messenger" ? "PSID" : "WA ID"}</dt><dd><code>${esc(c.customer.external_id)}</code></dd>
        <dt>Channel</dt><dd>${esc(c.channel.name)}</dd>
        <dt>First seen</dt><dd>${new Date(c.customer.created_at).toLocaleString()}</dd>
      </dl>`;

    const patch = async (body) => {
      try { S.active = await api(`conversations/${c.id}/`, { method: "PATCH", body }); renderConvHeader(); renderDetails(true); loadList(); }
      catch (e) { toast(e.message, true); renderDetails(true); }
    };
    $("#d-status").onchange = (e) => patch({ status: e.target.value });
    $("#d-priority").onchange = (e) => patch({ priority: e.target.value });
    $$(".tag-pick [data-tag]").forEach((chip) => (chip.onclick = () => {
      const id = Number(chip.dataset.tag);
      const next = new Set(tagIds); next.has(id) ? next.delete(id) : next.add(id);
      patch({ tag_ids: [...next] });
    }));
    $("#d-newtag").onclick = async () => {
      const name = prompt("New tag name");
      if (!name) return;
      try {
        const t = await api("tags/", { method: "POST", body: { name: name.trim(), color: randomColor() } });
        S.tags.push(t); fillFilterOptions(); patch({ tag_ids: [...tagIds, t.id] });
      } catch (e) { toast(e.message, true); }
    };
    const as = $("#d-assign");
    if (as) as.onchange = async (e) => {
      try {
        S.active = await api(`conversations/${c.id}/assign/`, { method: "POST", body: { user_id: e.target.value ? Number(e.target.value) : null } });
        toast(S.active.assigned_to ? `Assigned to ${S.active.assigned_to.display_name}` : "Unassigned");
        renderConvHeader(); renderDetails(true); loadList();
      } catch (err) { toast(err.message, true); }
    };
    const dc = $("#d-claim");
    if (dc) dc.onclick = () => $("#claim")?.click();
  }

  function randomColor() {
    const palette = ["#ef4444", "#f59e0b", "#10b981", "#3b82f6", "#8b5cf6", "#ec4899", "#14b8a6", "#64748b"];
    return palette[Math.floor(Math.random() * palette.length)];
  }

  // ------------------------------------------------------------------ polling
  function startPolling() {
    stopPolling();
    S.pollTimer = setInterval(async () => {
      if (S.page !== "inbox" || document.hidden) return;
      await loadList();
      if (S.activeId) { await loadTimeline().catch(() => {}); await refreshActive(); }
    }, POLL_MS);
  }
  function stopPolling() { if (S.pollTimer) clearInterval(S.pollTimer); S.pollTimer = null; }

  // ------------------------------------------------------------------ quick replies page
  async function renderQuickRepliesPage() {
    stopPolling();
    S.quickReplies = await api("quick-replies/");
    $("#main").innerHTML = `
      <div class="page">
        <h1>Quick replies</h1>
        <div class="muted">Saved templates shared by the whole team. In the composer type <code>/shortcut</code> or click ⚡.</div>
        <div class="card">
          <form id="qr-form" class="form-grid">
            <input type="hidden" name="id">
            <div><label>Title</label><input name="title" required maxlength="100"></div>
            <div><label>Shortcut (letters, numbers, - or _)</label><input name="shortcut" required pattern="[A-Za-z0-9_-]+" maxlength="40"></div>
            <div class="full"><label>Message</label><textarea name="body" rows="3" required></textarea></div>
            <div class="full" style="margin-top:10px;display:flex;gap:8px"><button class="primary" id="qr-save">Add quick reply</button><button type="button" id="qr-cancel" class="hidden">Cancel</button></div>
          </form>
        </div>
        <div class="card"><table>
          <thead><tr><th>Shortcut</th><th>Title</th><th>Message</th><th>By</th><th></th></tr></thead>
          <tbody>${S.quickReplies.map((r) => `
            <tr><td><code>/${esc(r.shortcut)}</code></td><td>${esc(r.title)}</td><td style="white-space:pre-wrap">${esc(r.body)}</td>
            <td class="muted">${esc(r.created_by?.display_name || "")}</td>
            <td>${isAdmin() || r.created_by?.id === S.me.id ? `<div class="row-actions"><button data-edit="${r.id}">Edit</button><button class="danger" data-del="${r.id}">Delete</button></div>` : ""}</td></tr>`).join("")
            || `<tr><td colspan="5" class="muted">No quick replies yet.</td></tr>`}</tbody>
        </table></div>
      </div>`;
    const form = $("#qr-form");
    const reset = () => { form.reset(); form.id.value = ""; $("#qr-save").textContent = "Add quick reply"; $("#qr-cancel").classList.add("hidden"); };
    $("#qr-cancel").onclick = reset;
    form.onsubmit = async (e) => {
      e.preventDefault();
      const f = Object.fromEntries(new FormData(form));
      const id = f.id; delete f.id;
      try {
        await api(id ? `quick-replies/${id}/` : "quick-replies/", { method: id ? "PATCH" : "POST", body: f });
        toast("Saved"); renderQuickRepliesPage();
      } catch (err) { toast(err.message, true); }
    };
    $$("[data-edit]").forEach((b) => (b.onclick = () => {
      const r = S.quickReplies.find((x) => x.id === Number(b.dataset.edit));
      form.id.value = r.id; form.title.value = r.title; form.shortcut.value = r.shortcut; form.body.value = r.body;
      $("#qr-save").textContent = "Save changes"; $("#qr-cancel").classList.remove("hidden"); form.title.focus();
    }));
    $$("[data-del]").forEach((b) => (b.onclick = async () => {
      if (!confirm("Delete this quick reply?")) return;
      try { await api(`quick-replies/${b.dataset.del}/`, { method: "DELETE" }); renderQuickRepliesPage(); } catch (err) { toast(err.message, true); }
    }));
  }

  // ------------------------------------------------------------------ channels page (admin)
  async function renderChannelsPage() {
    stopPolling();
    const channels = await api("channels/");
    const origin = location.origin;
    $("#main").innerHTML = `
      <div class="page">
        <h1>Channels</h1>
        <div class="muted">Connect Facebook Pages and WhatsApp Business numbers. In your Meta app set the webhook callback URLs to
          <code>${esc(origin)}/webhooks/messenger/</code> and <code>${esc(origin)}/webhooks/whatsapp/</code> (verify token = <code>META_VERIFY_TOKEN</code> from .env).</div>
        <div class="card">
          <form id="ch-form" class="form-grid">
            <input type="hidden" name="id">
            <div><label>Platform</label><select name="platform"><option value="messenger">Facebook Messenger (Page)</option><option value="whatsapp">WhatsApp Business</option></select></div>
            <div><label>Display name</label><input name="name" required></div>
            <div><label id="ext-label">Facebook Page ID</label><input name="external_id" required></div>
            <div><label>Access token <span class="muted" id="tok-hint"></span></label><input name="access_token" type="password" autocomplete="off"></div>
            <div class="wa-only"><label>WhatsApp Business Account ID</label><input name="business_account_id"></div>
            <div class="wa-only"><label>Display phone number</label><input name="display_phone_number"></div>
            <div><label><input type="checkbox" name="is_active" checked style="width:auto"> Active</label></div>
            <div class="full" style="margin-top:10px;display:flex;gap:8px"><button class="primary" id="ch-save">Add channel</button><button type="button" id="ch-cancel" class="hidden">Cancel</button></div>
          </form>
        </div>
        <div class="card"><table>
          <thead><tr><th>Name</th><th>Platform</th><th>ID</th><th>Token</th><th>Chats</th><th>Status</th><th></th></tr></thead>
          <tbody>${channels.map((c) => `
            <tr><td>${esc(c.name)}${c.display_phone_number ? `<div class="small muted">${esc(c.display_phone_number)}</div>` : ""}</td>
            <td><span class="chip plat plat-${c.platform}">${PLATFORM[c.platform].label}</span></td>
            <td><code>${esc(c.external_id)}</code></td><td>${c.has_access_token ? "✓ set" : '<span class="muted">none</span>'}</td>
            <td>${c.conversation_count}</td><td>${c.is_active ? "Active" : '<span class="muted">Disabled</span>'}</td>
            <td><div class="row-actions"><button data-edit="${c.id}">Edit</button><button class="danger" data-del="${c.id}">Remove</button></div></td></tr>`).join("")
            || `<tr><td colspan="7" class="muted">No channels yet.</td></tr>`}</tbody>
        </table></div>
      </div>`;
    const form = $("#ch-form");
    const syncPlatform = () => {
      const wa = form.platform.value === "whatsapp";
      $("#ext-label").textContent = wa ? "Phone number ID" : "Facebook Page ID";
      $$(".wa-only").forEach((x) => x.classList.toggle("hidden", !wa));
    };
    form.platform.onchange = syncPlatform; syncPlatform();
    const reset = () => { form.reset(); form.id.value = ""; form.platform.disabled = false; $("#ch-save").textContent = "Add channel"; $("#ch-cancel").classList.add("hidden"); $("#tok-hint").textContent = ""; syncPlatform(); };
    $("#ch-cancel").onclick = reset;
    form.onsubmit = async (e) => {
      e.preventDefault();
      const f = Object.fromEntries(new FormData(form));
      const id = f.id; delete f.id;
      f.is_active = form.is_active.checked;
      if (id) delete f.platform;
      try {
        await api(id ? `channels/${id}/` : "channels/", { method: id ? "PATCH" : "POST", body: f });
        toast("Channel saved"); renderChannelsPage();
      } catch (err) { toast(err.message, true); }
    };
    $$("[data-edit]").forEach((b) => (b.onclick = () => {
      const c = channels.find((x) => x.id === Number(b.dataset.edit));
      for (const k of ["id", "platform", "name", "external_id", "business_account_id", "display_phone_number"]) form[k].value = c[k] ?? "";
      form.is_active.checked = c.is_active; form.platform.disabled = true; form.access_token.value = "";
      $("#tok-hint").textContent = c.has_access_token ? "(leave blank to keep current)" : "";
      $("#ch-save").textContent = "Save changes"; $("#ch-cancel").classList.remove("hidden"); syncPlatform();
    }));
    $$("[data-del]").forEach((b) => (b.onclick = async () => {
      if (!confirm("Remove this channel? Its conversations will be deleted too. (Tip: edit and untick Active to just disable it.)")) return;
      try { await api(`channels/${b.dataset.del}/`, { method: "DELETE" }); renderChannelsPage(); } catch (err) { toast(err.message, true); }
    }));
  }

  // ------------------------------------------------------------------ team page (admin)
  async function renderTeamPage() {
    stopPolling();
    const users = await api("users/");
    $("#main").innerHTML = `
      <div class="page">
        <h1>Team</h1>
        <div class="muted">Admins manage channels, team accounts and every chat. Agents handle the unassigned queue and their own chats.</div>
        <div class="card">
          <form id="u-form" class="form-grid">
            <input type="hidden" name="id">
            <div><label>Username</label><input name="username" required></div>
            <div><label>Role</label><select name="role"><option value="agent">Agent</option><option value="admin">Admin</option></select></div>
            <div><label>First name</label><input name="first_name"></div>
            <div><label>Last name</label><input name="last_name"></div>
            <div><label>Email</label><input name="email" type="email"></div>
            <div><label>Password <span class="muted" id="pw-hint"></span></label><input name="password" type="password" autocomplete="new-password"></div>
            <div><label><input type="checkbox" name="is_active" checked style="width:auto"> Active</label></div>
            <div class="full" style="margin-top:10px;display:flex;gap:8px"><button class="primary" id="u-save">Add user</button><button type="button" id="u-cancel" class="hidden">Cancel</button></div>
          </form>
        </div>
        <div class="card"><table>
          <thead><tr><th>User</th><th>Role</th><th>Email</th><th>Status</th><th>Last login</th><th></th></tr></thead>
          <tbody>${users.map((u) => `
            <tr><td><b>${esc(u.display_name)}</b><div class="small muted">@${esc(u.username)}</div></td>
            <td><span class="chip">${u.role}</span></td><td>${esc(u.email)}</td>
            <td>${u.is_active ? "Active" : '<span class="muted">Deactivated</span>'}</td>
            <td class="small muted">${u.last_login ? new Date(u.last_login).toLocaleString() : "never"}</td>
            <td><div class="row-actions"><button data-edit="${u.id}">Edit</button>${u.id !== S.me.id && u.is_active ? `<button class="danger" data-del="${u.id}">Deactivate</button>` : ""}</div></td></tr>`).join("")}</tbody>
        </table></div>
      </div>`;
    const form = $("#u-form");
    const reset = () => { form.reset(); form.id.value = ""; $("#u-save").textContent = "Add user"; $("#u-cancel").classList.add("hidden"); $("#pw-hint").textContent = ""; };
    $("#u-cancel").onclick = reset;
    form.onsubmit = async (e) => {
      e.preventDefault();
      const f = Object.fromEntries(new FormData(form));
      const id = f.id; delete f.id;
      f.is_active = form.is_active.checked;
      if (!f.password) delete f.password;
      try {
        await api(id ? `users/${id}/` : "users/", { method: id ? "PATCH" : "POST", body: f });
        toast("User saved"); await loadLookups(); renderTeamPage();
      } catch (err) { toast(err.message, true); }
    };
    $$("[data-edit]").forEach((b) => (b.onclick = () => {
      const u = users.find((x) => x.id === Number(b.dataset.edit));
      for (const k of ["id", "username", "role", "first_name", "last_name", "email"]) form[k].value = u[k] ?? "";
      form.is_active.checked = u.is_active; form.password.value = "";
      $("#pw-hint").textContent = "(leave blank to keep current)";
      $("#u-save").textContent = "Save changes"; $("#u-cancel").classList.remove("hidden");
    }));
    $$("[data-del]").forEach((b) => (b.onclick = async () => {
      if (!confirm("Deactivate this user? They will no longer be able to log in.")) return;
      try { await api(`users/${b.dataset.del}/`, { method: "DELETE" }); renderTeamPage(); } catch (err) { toast(err.message, true); }
    }));
  }

  // ------------------------------------------------------------------ boot
  async function loadLookups() {
    const [tags, agents, qrs] = await Promise.all([api("tags/"), api("users/agents/"), api("quick-replies/")]);
    S.tags = tags; S.agents = agents; S.quickReplies = qrs;
  }

  async function boot() {
    if (!tokens.access) return renderLogin();
    try {
      S.me = await api("users/me/");
      await loadLookups();
    } catch { return renderLogin(); }
    route();
  }

  window.addEventListener("hashchange", () => { if (S.me) route(); });
  boot();
})();
