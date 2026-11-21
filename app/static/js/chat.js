// Chat page: send with fetch, poll for new messages every 3 seconds.
// Message text is always inserted with textContent, never innerHTML, so it can never run as HTML.
(function () {
  "use strict";

  const POLL_MS = 3000;
  const NEAR_BOTTOM_PX = 80;

  const root = document.getElementById("chat");
  if (!root) return;

  const list = document.getElementById("chat-messages");
  const empty = document.getElementById("chat-empty");
  const closedNotice = document.getElementById("chat-closed");
  const form = document.getElementById("chat-form");
  const input = document.getElementById("chat-input");
  const sendButton = document.getElementById("chat-send");
  const errorBox = document.getElementById("chat-error");

  const url = root.dataset.messagesUrl;
  const csrfToken = root.dataset.csrfToken;
  let lastId = Number(root.dataset.lastId) || 0;
  let pollTimer = null;
  const shownIds = new Set(
    Array.from(list.querySelectorAll("[data-message-id]"), (el) => Number(el.dataset.messageId))
  );

  function isNearBottom() {
    return list.scrollHeight - list.scrollTop - list.clientHeight < NEAR_BOTTOM_PX;
  }

  function scrollToBottom() {
    list.scrollTop = list.scrollHeight;
  }

  function formatTime(iso) {
    const date = new Date(iso);
    if (isNaN(date)) return "";
    return date.toLocaleString([], { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
  }

  function appendMessage(message) {
    if (shownIds.has(message.id)) return;
    shownIds.add(message.id);
    lastId = Math.max(lastId, message.id);

    const row = document.createElement("div");
    row.className = "d-flex mb-2 " + (message.mine ? "justify-content-end" : "justify-content-start");
    row.dataset.messageId = String(message.id);

    const bubble = document.createElement("div");
    bubble.className = "chat-bubble rounded-3 px-3 py-2 " + (message.mine ? "bg-primary text-white" : "bg-white border");

    const text = document.createElement("div");
    text.className = "chat-text";
    text.textContent = message.body; // never innerHTML

    const meta = document.createElement("div");
    meta.className = "small text-end mt-1 " + (message.mine ? "text-white-50" : "text-muted");
    meta.textContent = (message.mine ? "You" : message.sender_name) + " · " + formatTime(message.created_at);

    bubble.append(text, meta);
    row.append(bubble);
    list.append(row);
    if (empty) empty.hidden = true;
  }

  function closeChat() {
    stopPolling();
    if (form) form.hidden = true;
    if (closedNotice) closedNotice.hidden = false;
  }

  function stopPolling() {
    if (pollTimer !== null) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  async function poll() {
    try {
      const response = await fetch(url + "?after=" + encodeURIComponent(lastId), {
        headers: { Accept: "application/json" },
        credentials: "same-origin",
      });
      if (response.status === 404 || response.status === 401) {
        closeChat();
        return;
      }
      if (!response.ok) return; // temporary problem: try again next tick
      const messages = await response.json();
      const stick = isNearBottom();
      messages.forEach(appendMessage);
      if (messages.length && stick) scrollToBottom();
      if (response.headers.get("X-Chat-Active") === "false") closeChat();
    } catch (err) {
      // Network hiccup: keep polling.
    }
  }

  async function send() {
    const body = input.value.trim();
    errorBox.textContent = "";
    if (!body) return;

    sendButton.disabled = true;
    try {
      const response = await fetch(url, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json", "X-CSRFToken": csrfToken },
        body: JSON.stringify({ body: body }),
      });
      const isJson = (response.headers.get("Content-Type") || "").includes("application/json");
      const data = isJson ? await response.json() : null;
      if (response.ok && data) {
        appendMessage(data);
        scrollToBottom();
        input.value = "";
      } else if (response.status === 404) {
        closeChat();
      } else {
        errorBox.textContent = (data && data.error) || "Your message could not be sent. Please refresh the page and try again.";
        if (data && data.error === "This conversation is closed.") closeChat();
      }
    } catch (err) {
      errorBox.textContent = "Could not reach the server. Check your connection and try again.";
    } finally {
      sendButton.disabled = false;
      input.focus();
    }
  }

  scrollToBottom();

  if (root.dataset.active !== "true") {
    closeChat();
    return;
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    send();
  });

  input.addEventListener("keydown", function (event) {
    // Enter sends; Shift+Enter inserts a new line. Ignore Enter while an IME is composing text.
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      send();
    }
  });

  pollTimer = setInterval(poll, POLL_MS);
})();
