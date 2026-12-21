const { invoke } = window.__TAURI__.core;
const log = document.getElementById("log");
const form = document.getElementById("form");
const input = document.getElementById("input");
const send = document.getElementById("send");
const statusEl = document.getElementById("status");

function add(kind, text) {
  const el = document.createElement("div");
  el.className = "msg " + kind;
  el.textContent = text;
  log.appendChild(el);
  log.scrollTop = log.scrollHeight;
  return el;
}

async function refreshStatus() {
  const s = await invoke("status");
  if (s.error) {
    statusEl.textContent = s.error;
    statusEl.className = "status bad";
    return;
  }
  statusEl.textContent = s.ready ? "ready" : "waking up";
  statusEl.className = "status " + (s.ready ? "ok" : "");
  if (!s.ready) setTimeout(refreshStatus, 800);
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  add("me", text);
  send.disabled = true;
  const pending = add("her", "…");
  try {
    pending.textContent = (await invoke("chat", { text })) || "(no answer)";
  } catch (err) {
    pending.className = "msg note";
    pending.textContent = String(err);
  } finally {
    send.disabled = false;
    input.focus();
  }
});

refreshStatus();
