// Chat page: send with fetch, poll for new messages every 3 seconds.
// Message text is always inserted with textContent (never as HTML), so it can never run as markup.
// The list is flat, in the same shape the template renders: day separator, "who + time" line, bubble.
(function () {
  "use strict";

  const POLL_MS = 3000;
  const NEAR_BOTTOM_PX = 80;
  const GROUP_GAP_MS = 10 * 60 * 1000;  // a new "who + time" line after 10 minutes, as in the template
  const COUNT_FROM = 900;               // the counter appears near the limit only
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  const root = document.getElementById("chat");
  if (!root) return;

  const list = document.getElementById("chat-messages");
  const empty = document.getElementById("chat-empty");
  const closedNotice = document.getElementById("chat-closed");
  const errorBox = document.getElementById("chat-error");
  const errorText = errorBox ? errorBox.querySelector(".alert > div") : null;
  const jump = document.getElementById("chat-jump");
  const form = document.getElementById("chat-form");
  const input = document.getElementById("chat-input");
  const sendButton = document.getElementById("chat-send");
  const counter = document.getElementById("chat-count");

  const url = root.dataset.messagesUrl;
  const csrfToken = root.dataset.csrfToken;
  const maxLength = Number(root.dataset.maxLength) || 1000;
  let lastId = Number(root.dataset.lastId) || 0;
  let pollTimer = null;
  let closed = false;
  let sending = false;
  const shownIds = new Set(
    Array.from(list.querySelectorAll("[data-message-id]"), (el) => Number(el.dataset.messageId))
  );

  // ---- Scrolling ---------------------------------------------------------------------------------
  function isNearBottom() {
    return list.scrollHeight - list.scrollTop - list.clientHeight < NEAR_BOTTOM_PX;
  }

  function scrollToBottom() {
    list.scrollTop = list.scrollHeight;
    if (jump) jump.hidden = true;
  }

  // ---- Dates (server times are naive local ISO strings, read as local time) ----------------------
  function pad(n) { return String(n).padStart(2, "0"); }
  function dayKey(d) { return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()); }
  function dayLabel(d) { return DAYS[d.getDay()] + " " + pad(d.getDate()) + " " + MONTHS[d.getMonth()] + " " + d.getFullYear(); }
  function timeLabel(d) { return pad(d.getHours()) + ":" + pad(d.getMinutes()); }

  function lastMessageEl() {
    const all = list.querySelectorAll("[data-message-id]");
    return all.length ? all[all.length - 1] : null;
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function appendMessage(message) {
    if (shownIds.has(message.id)) return;
    shownIds.add(message.id);
    lastId = Math.max(lastId, message.id);

    const at = new Date(message.created_at);
    const valid = !isNaN(at);
    const previous = lastMessageEl();
    const prevAt = previous ? new Date(previous.dataset.at) : null;
    const prevMine = previous ? previous.dataset.mine === "true" : null;
    const newDay = valid && (!prevAt || isNaN(prevAt) || dayKey(prevAt) !== dayKey(at));

    if (newDay) {
      const sep = el("li", "wn-chat__day");
      sep.dataset.day = dayKey(at);
      sep.append(el("span", "", dayLabel(at)));
      list.append(sep);
    }
    const startsGroup = newDay || prevMine !== message.mine || !prevAt || !valid || at - prevAt > GROUP_GAP_MS;
    if (startsGroup) {
      const who = el("li", "wn-chat__who" + (message.mine ? " wn-chat__who--mine" : ""));
      // The sender is told by a text label, not only by colour or side: "You", or the other person's name.
      who.append(message.mine ? el("span", "wn-chat__you", "You") : el("span", "wn-chat__name", message.sender_name));
      if (valid) {
        const time = el("time", "", timeLabel(at));
        time.dateTime = message.created_at;
        who.append(" ", time);
      }
      list.append(who);
    }

    const item = el("li", "wn-msg" + (message.mine ? " wn-msg--mine" : ""));
    item.dataset.messageId = String(message.id);
    item.dataset.mine = message.mine ? "true" : "false";
    item.dataset.at = message.created_at;
    item.append(el("div", "wn-msg__text", message.body)); // textContent only
    list.append(item);
    if (empty) empty.hidden = true;
  }

  // ---- Notices -----------------------------------------------------------------------------------
  function showError(text) {
    if (!errorBox || !errorText) return;
    errorText.textContent = text;
    errorBox.hidden = false;
  }

  function clearError() {
    if (errorBox) errorBox.hidden = true;
    if (errorText) errorText.textContent = "";
  }

  function closeChat() {
    closed = true;
    stopPolling();
    if (form) form.hidden = true;
    if (closedNotice) closedNotice.hidden = false;
  }

  // ---- Polling: every 3 s, paused while the tab is hidden, stopped when leaving ------------------
  function stopPolling() {
    if (pollTimer !== null) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function startPolling() {
    if (closed || pollTimer !== null) return;
    pollTimer = setInterval(poll, POLL_MS);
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
      if (messages.length) {
        if (stick) scrollToBottom();
        else if (jump) jump.hidden = false;
      }
      if (response.headers.get("X-Chat-Active") === "false") closeChat();
    } catch (err) {
      // Network hiccup: keep polling.
    }
  }

  // ---- Sending -----------------------------------------------------------------------------------
  function updateCounter() {
    if (!counter) return;
    const left = maxLength - input.value.length;
    counter.hidden = input.value.length < COUNT_FROM;
    counter.textContent = left === 1 ? "1 character left" : left + " characters left";
  }

  async function send() {
    if (sending) return;
    const typed = input.value;
    const body = typed.trim();
    clearError();
    if (!body) return;

    sending = true;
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
        // Clear only what was sent; anything typed while it was sending stays in the box.
        input.value = input.value.startsWith(typed) ? input.value.slice(typed.length).replace(/^\s+/, "") : input.value;
        updateCounter();
      } else if (response.status === 404) {
        closeChat();
      } else {
        // The typed text stays in the box.
        showError((data && data.error) || "Your message could not be sent. Please refresh the page and try again.");
        if (data && data.error === "This conversation is closed.") closeChat();
      }
    } catch (err) {
      showError("Could not reach the server. Check your connection and try again.");
    } finally {
      sending = false;
      sendButton.disabled = false;
      if (!closed) input.focus();
    }
  }

  // ---- Start -------------------------------------------------------------------------------------
  scrollToBottom();

  if (jump) {
    jump.addEventListener("click", function () {
      scrollToBottom();
      list.focus();
    });
  }
  list.addEventListener("scroll", function () {
    if (jump && !jump.hidden && isNearBottom()) jump.hidden = true;
  });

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
  input.addEventListener("input", updateCounter);

  document.addEventListener("visibilitychange", function () {
    if (document.hidden) {
      stopPolling();
    } else {
      poll();
      startPolling();
    }
  });
  window.addEventListener("pagehide", stopPolling);
  window.addEventListener("beforeunload", stopPolling);

  startPolling();
})();
