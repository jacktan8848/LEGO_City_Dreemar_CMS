/* Dreemar CMS — shared client utilities (no external dependencies) */

const CMS = window.CMS || {};
window.CMS = CMS;
let socket = null;
let activeChannel = null;

/* ─── HTTP helper ─────────────────────────────────────────────── */
async function apiPost(url, data) {
  try {
    const r = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data || {}),
    });
    return await r.json();
  } catch (e) {
    return { ok: false, error: "network error — is the CMS server running?" };
  }
}

async function apiDelete(url) {
  try {
    const r = await fetch(url, { method: "DELETE" });
    return await r.json();
  } catch (e) {
    return { ok: false, error: "network error — is the CMS server running?" };
  }
}

/* ─── Toast + announcement banner ─────────────────────────────── */
let toastTimer = null;
function toast(msg, kind) {
  const el = document.getElementById("toast");
  if (!el || !msg) return;
  el.textContent = msg;
  el.className = `toast toast-${kind || "ok"}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 4000);
}

let bannerTimer = null;
function showAnnouncement(text, severity) {
  const el = document.getElementById("announce-banner");
  if (!el) return;
  el.textContent = `📺 ${severity}: ${text}`;
  el.className = `announce-banner sev-bg-${severity}`;
  clearTimeout(bannerTimer);
  bannerTimer = setTimeout(() => el.classList.add("hidden"), 12000);
}

/* ─── Button states ───────────────────────────────────────────── */
function cooldown(btn, secs) {
  const original = btn.textContent;
  btn.disabled = true;
  let left = secs;
  btn.textContent = `${original} (${left}s)`;
  const iv = setInterval(() => {
    left -= 1;
    if (left <= 0) {
      clearInterval(iv);
      btn.disabled = false;
      btn.textContent = original;
    } else {
      btn.textContent = `${original} (${left}s)`;
    }
  }, 1000);
}

function deploying(btn, secs) {
  const original = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Deploying…";
  setTimeout(() => {
    btn.disabled = false;
    btn.textContent = original;
  }, (secs || 2) * 1000);
}

/* ─── Live feed ───────────────────────────────────────────────── */
function addFeed(text, kind, ts) {
  const feed = document.getElementById("event-feed");
  if (!feed) return;
  const div = document.createElement("div");
  div.className = `feed-item feed-${kind || "system"}`;
  const span = document.createElement("span");
  span.className = "feed-ts";
  span.textContent = ts || new Date().toTimeString().slice(0, 8);
  div.appendChild(span);
  div.appendChild(document.createTextNode(" " + text));
  feed.appendChild(div);
  feed.scrollTop = feed.scrollHeight;
}

/* ─── Scores + status cards ───────────────────────────────────── */
function setBar(barId, scoreId, value) {
  const bar = document.getElementById(barId);
  const score = document.getElementById(scoreId);
  if (bar) bar.style.width = `${value}%`;
  if (score) score.textContent = value;
}

function setStatusCard(cardId, valueId, status) {
  const card = document.getElementById(cardId);
  const val = document.getElementById(valueId);
  if (card) card.dataset.status = status;
  if (val) val.textContent = status.replace(/_/g, " ");
}

function applyState(s) {
  setBar("red-bar", "red-score", s.red_score);
  setBar("blue-bar", "blue-score", s.blue_score);
  if (s.power_status) setStatusCard("power-card", "power-status", s.power_status);
  if (s.water_status) setStatusCard("water-card", "water-status", s.water_status);
  const sev = document.getElementById("severity-badge");
  if (sev && s.severity) {
    sev.textContent = s.severity;
    sev.className = `sev sev-${s.severity}`;
  }
}

/* ─── Countdown timer ─────────────────────────────────────────── */
function fmtTime(secs) {
  secs = Math.max(0, Math.floor(secs));
  const m = String(Math.floor(secs / 60)).padStart(2, "0");
  const s = String(secs % 60).padStart(2, "0");
  return `${m}:${s}`;
}

function renderTimer(remaining) {
  const el = document.getElementById("timer-display");
  if (!el) return;
  if (remaining === null || remaining === undefined) {
    el.textContent = "No time limit";
    el.classList.remove("timer-low");
    return;
  }
  el.textContent = fmtTime(remaining);
  el.classList.toggle("timer-low", remaining <= 60);
}

/* ─── Chat ────────────────────────────────────────────────────── */
const CHANNEL_LABELS = { global: "All", red: "Red", blue: "Blue", teacher_private: "Staff" };
const chatBuffers = {}; // channel -> [msg]

function chatLine(m) {
  const div = document.createElement("div");
  div.className = `chat-msg role-msg-${m.role || ""}`;
  if ((m.message || "").startsWith("[HINT]")) div.classList.add("chat-hint");
  const meta = document.createElement("span");
  meta.className = "chat-meta";
  meta.textContent = `${(m.ts || "").toString().slice(-8)} ${m.user}: `;
  div.appendChild(meta);
  div.appendChild(document.createTextNode(m.message));
  return div;
}

function renderChannel(channel) {
  activeChannel = channel;
  const log = document.getElementById("chat-log");
  if (!log) return;
  log.innerHTML = "";
  (chatBuffers[channel] || []).forEach((m) => log.appendChild(chatLine(m)));
  log.scrollTop = log.scrollHeight;
  document.querySelectorAll(".chat-tab").forEach((t) => {
    t.classList.toggle("active", t.dataset.channel === channel);
    if (t.dataset.channel === channel) t.classList.remove("unread");
  });
}

function initChat() {
  const tabs = document.getElementById("chat-tabs");
  if (!tabs || !CMS.channels) return;
  CMS.channels.forEach((c) => {
    chatBuffers[c] = [];
    const b = document.createElement("button");
    b.className = "chat-tab";
    b.dataset.channel = c;
    b.textContent = CHANNEL_LABELS[c] || c;
    b.onclick = () => renderChannel(c);
    tabs.appendChild(b);
  });
  (CMS.chatHistory || []).forEach((m) => {
    if (chatBuffers[m.channel]) chatBuffers[m.channel].push(m);
  });
  // Default to team channel if present, else global
  const preferred = CMS.team && chatBuffers[CMS.team] ? CMS.team : "global";
  renderChannel(preferred);

  const form = document.getElementById("chat-form");
  if (form) {
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const input = document.getElementById("chat-input");
      const message = input.value.trim();
      if (!message || !socket) return;
      socket.emit("chat_message", {
        session_id: CMS.sessionId, channel: activeChannel, message,
      });
      input.value = "";
    });
  }
}

function receiveChat(m) {
  if (!(m.channel in chatBuffers)) return;
  chatBuffers[m.channel].push(m);
  if (m.channel === activeChannel) {
    const log = document.getElementById("chat-log");
    if (log) {
      log.appendChild(chatLine(m));
      log.scrollTop = log.scrollHeight;
    }
  } else {
    const tab = document.querySelector(`.chat-tab[data-channel="${m.channel}"]`);
    if (tab) tab.classList.add("unread");
  }
}

/* ─── Direct messages: explicit recipient + private thread ────── */
function directLine(m) {
  const div = document.createElement("div");
  div.className = "chat-msg";
  const meta = document.createElement("span");
  meta.className = "chat-meta";
  const direction = m.from_id === CMS.user.id ? "You" : m.user;
  meta.textContent = `${(m.ts || "").toString().slice(-8)} ${direction}: `;
  div.appendChild(meta);
  div.appendChild(document.createTextNode(m.message));
  return div;
}

async function loadDirectThread() {
  const peer = document.getElementById("direct-peer");
  const log = document.getElementById("direct-log");
  if (!peer || !log || !peer.value) return;
  try {
    const r = await fetch(`/api/sessions/${CMS.sessionId}/direct_messages/${peer.value}`);
    const res = await r.json();
    if (!res.ok) return;
    log.replaceChildren();
    res.messages.forEach(m => log.appendChild(directLine(m)));
    log.scrollTop = log.scrollHeight;
  } catch (e) { /* temporary disconnect: keep the existing conversation */ }
}

function initDirectMessages() {
  const peer = document.getElementById("direct-peer");
  const form = document.getElementById("direct-form");
  if (!peer || !form) return;
  const recipients = CMS.directRecipients || [];
  peer.replaceChildren();
  recipients.forEach(u => {
    const option = document.createElement("option");
    option.value = u.id;
    option.textContent = `${u.name} (${u.role.replace(/_/g, " ")})`;
    peer.appendChild(option);
  });
  peer.disabled = !recipients.length;
  form.querySelectorAll("input, button").forEach(el => { el.disabled = !recipients.length; });
  if (!recipients.length) {
    const option = document.createElement("option");
    option.textContent = "No recipients available";
    peer.appendChild(option);
    return;
  }
  peer.onchange = loadDirectThread;
  form.onsubmit = async e => {
    e.preventDefault();
    const input = document.getElementById("direct-input");
    const res = await apiPost(`/api/sessions/${CMS.sessionId}/direct_message`, {
      recipient_id: parseInt(peer.value), message: input.value.trim(),
    });
    if (res.ok) { input.value = ""; await loadDirectThread(); }
    else toast(res.error, "error");
  };
  loadDirectThread();
}

/* ─── Communication history: the API enforces the same role privacy ── */
let communicationHistory = [];
let communicationHistorySessionId = null;
function communicationHistorySession() {
  const selector = document.getElementById("history-session");
  const dialog = document.getElementById("communication-history");
  return parseInt(selector?.value || CMS.sessionId || dialog?.dataset.sessionId, 10) || null;
}
async function loadCommunicationHistory() {
  const status = document.getElementById("history-status");
  const sessionId = communicationHistorySession();
  communicationHistory = [];
  communicationHistorySessionId = sessionId;
  if (!sessionId) { if (status) status.textContent = "Create or select a session first."; return; }
  if (status) status.textContent = "Loading authorised history…";
  try {
    const r = await fetch(`/api/sessions/${sessionId}/chat_history`);
    const res = await r.json();
    if (!res.ok) { if (status) status.textContent = res.error; return; }
    communicationHistory = res.messages || [];
    const rows = document.getElementById("history-rows");
    if (!rows) return;
    rows.replaceChildren();
    communicationHistory.forEach(m => {
      const row = document.createElement("tr");
      [m.ts, m.channel, m.user, m.recipient_name || (m.channel === "global" ? "All" : CHANNEL_LABELS[m.channel] || m.channel),
       m.delivery_status, m.message].forEach(value => {
        const cell = document.createElement("td"); cell.textContent = value || ""; row.appendChild(cell);
      });
      rows.appendChild(row);
    });
    if (!communicationHistory.length) rows.innerHTML = '<tr><td colspan="6">No messages.</td></tr>';
    if (status) status.textContent = `${communicationHistory.length} visible messages. Other users' private messages are excluded by the server.`;
  } catch (e) { if (status) status.textContent = "History temporarily unavailable; no data was changed."; }
}

function csvCell(value) {
  let text = String(value == null ? "" : value);
  // Preserve CSV data without allowing spreadsheet formula execution.
  if (/^[=+\-@\t\r]/.test(text)) text = "'" + text;
  return `"${text.replace(/"/g, '""')}"`;
}
function exportCommunicationHistory() {
  if (!communicationHistory.length) { toast("No authorised history to export", "warn"); return; }
  const lines = [["Time", "Channel", "From", "Recipient", "Delivery", "Message"].map(csvCell).join(",")];
  communicationHistory.forEach(m => lines.push([m.ts, m.channel, m.user, m.recipient_name || "", m.delivery_status, m.message].map(csvCell).join(",")));
  const blob = new Blob(["﻿" + lines.join("\r\n")], {type: "text/csv;charset=utf-8"});
  const link = document.createElement("a"); link.href = URL.createObjectURL(blob);
  link.download = `session_${communicationHistorySessionId}_communication_history.csv`; link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
function initCommunicationHistory() {
  const dialog = document.getElementById("communication-history");
  if (!dialog) return;
  const openButton = document.getElementById("communication-history-open");
  if (!openButton) return;
  openButton.onclick = () => {
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
    loadCommunicationHistory();
  };
  document.getElementById("history-close").onclick = () => {
    if (typeof dialog.close === "function") dialog.close(); else dialog.removeAttribute("open");
  };
  document.getElementById("history-refresh").onclick = loadCommunicationHistory;
  document.getElementById("history-export").onclick = exportCommunicationHistory;
}

/* ─── Presence, stats, patch indicator ────────────────────────── */
function applyPresence(onlineIds) {
  const ids = new Set(onlineIds || []);
  let n = 0;
  document.querySelectorAll("[data-user-id]").forEach((el) => {
    const on = ids.has(parseInt(el.dataset.userId, 10));
    el.classList.toggle("online", on);
    if (on) n++;
  });
  const c = document.getElementById("online-count");
  if (c) c.textContent = n;
}

let lastHintCount;
function applyStats(d) {
  const h = document.getElementById("stat-hints");
  const a = document.getElementById("stat-announcements");
  if (d.hints !== undefined) lastHintCount = d.hints;
  if (h && lastHintCount !== undefined) {
    h.textContent = CMS.hintBudget != null ? `${lastHintCount} / ${CMS.hintBudget}` : lastHintCount;
  }
  if (a && d.announcements !== undefined) a.textContent = d.announcements;
}

let patchIv = null;
function showPatch(seconds) {
  const badge = document.getElementById("patch-badge");
  const secs = document.getElementById("patch-secs");
  if (!badge) return;
  let left = Math.floor(seconds);
  clearInterval(patchIv);
  badge.classList.remove("hidden");
  const tick = () => {
    if (secs) secs.textContent = `${left}s`;
    if (left-- <= 0) {
      clearInterval(patchIv);
      badge.classList.add("hidden");
    }
  };
  tick();
  patchIv = setInterval(tick, 1000);
}

/* ─── Socket wiring ───────────────────────────────────────────── */
function initDashboard() {
  if (!CMS.sessionId) return;
  initChat();
  initDirectMessages();

  // Initial timer render: null limit -> "No time limit"; timed but not yet
  // started -> full limit; started -> remaining from the server.
  if (CMS.timeLimitMinutes == null) {
    renderTimer(null);
  } else {
    renderTimer(CMS.timeRemainingSeconds != null
      ? CMS.timeRemainingSeconds
      : CMS.timeLimitMinutes * 60);
  }

  applyPresence(CMS.onlineUserIds);
  applyStats({ hints: CMS.hintsGiven, announcements: CMS.announcementsMade });
  if (CMS.patchRemaining > 0) showPatch(CMS.patchRemaining);

  socket = io();

  socket.on("connect", () => {
    socket.emit("join", { session_id: CMS.sessionId });
  });

  socket.on("score_update", applyState);

  socket.on("attack_fired", (d) => {
    toastForRole(d);
  });

  socket.on("event_logged", (d) => addFeed(d.text, d.kind, d.ts));

  socket.on("announcement", (d) => showAnnouncement(d.text, d.severity));

  socket.on("chat_message", receiveChat);

  socket.on("direct_message", (d) => {
    const peer = document.getElementById("direct-peer");
    const peerId = d.from_id === CMS.user.id ? d.recipient_id : d.from_id;
    if (peer && parseInt(peer.value) === peerId) loadDirectThread();
    else toast(`Private message from ${d.user}`, "ok");
  });

  socket.on("hint_sent", (d) => {
    const panel = document.getElementById("hint-panel");
    const text = document.getElementById("hint-text");
    if (panel && text) {
      text.textContent = `${d.message} — ${d.from}`;
      panel.classList.remove("hidden");
    }
  });

  socket.on("timer_update", (d) => renderTimer(d.remaining_seconds));

  socket.on("presence_update", (d) => applyPresence(d.online));

  socket.on("stats_update", applyStats);

  socket.on("patch_active", (d) => showPatch(d.seconds));

  socket.on("ari_suggestion", (d) => {
    const feed = document.getElementById("ari-feed");
    if (!feed) return;
    const empty = document.getElementById("ari-empty");
    if (empty) empty.remove();
    const div = document.createElement("div");
    div.className = "feed-item feed-ari";
    const span = document.createElement("span");
    span.className = "feed-ts";
    span.textContent = d.ts || "";
    div.appendChild(span);
    div.appendChild(document.createTextNode(" " + d.text));
    feed.appendChild(div);
    feed.scrollTop = feed.scrollHeight;
  });

  socket.on("params_changed", (d) => {
    // Students re-render so their tool list matches the new settings;
    // staff dashboards just refresh the affected chips.
    if (CMS.team === "red" || CMS.team === "blue") {
      location.reload();
      return;
    }
    CMS.hintBudget = d.hint_budget;
    applyStats({});
  });

  socket.on("session_ended", (d) => {
    showAnnouncement(
      d.winner === "red_win" ? "SESSION OVER — Red Team wins!" : "SESSION OVER — Blue Team held the line!",
      d.winner === "red_win" ? "CRITICAL" : "LOW"
    );
    document.querySelectorAll(".btn-attack, .btn-defence").forEach((b) => (b.disabled = true));
    setTimeout(() => { location.href = d.report_url; }, 2500);
  });

  socket.on("session_status", (d) => {
    const badge = document.getElementById("session-status");
    if (badge) {
      badge.textContent = d.status;
      badge.className = `badge badge-status status-${d.status}`;
    }
    if (d.stage === "red_breach") {
      showAnnouncement("FULL BREACH — Red Team has taken the city!", "CRITICAL");
    }
    // "ended" announcement + redirect handled by the session_ended event
  });
}

function toastForRole(d) {
  // Blue team gets an unmissable alert when something is hit
  if (CMS.team === "blue") toast(`⚠ ${d.type} in progress (${d.severity})`, "error");
}

/* ─── Waiting room (students / rogue before assignment) ───────── */
function waitForSession() {
  setInterval(async () => {
    try {
      const r = await fetch("/api/my_session");
      const d = await r.json();
      if (d.ok && d.session_id) location.reload();
    } catch (e) { /* server briefly unreachable — keep polling */ }
  }, 5000);
}
