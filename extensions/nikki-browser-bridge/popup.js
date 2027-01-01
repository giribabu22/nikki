/* Popup UI controller (no inline scripts/handlers). */
(async () => {
  "use strict";

  const statusEl = document.getElementById("status");
  const guardEl = document.getElementById("guard");
  const enabledEl = document.getElementById("enabled");
  const reconnectBtn = document.getElementById("reconnect");
  const detailEl = document.getElementById("detail");

  async function refresh() {
    try {
      const res = await chrome.runtime.sendMessage({ target: "nikki_sw", op: "get_state" });
      if (!res || !res.ok) {
        statusEl.textContent = "error";
        statusEl.className = "badge warn";
        return;
      }
      enabledEl.checked = Boolean(res.enabled);
      statusEl.textContent = res.status;
      statusEl.className = res.status === "connected" ? "badge ok" : "badge warn";
      if (res.pageBlocked) {
        guardEl.textContent = `blocked (${res.pageBlockReason})`;
        guardEl.className = "badge warn";
      } else {
        guardEl.textContent = "allowed";
        guardEl.className = "badge ok";
      }
      if (res.lastError && res.status !== "connected") {
        detailEl.textContent = String(res.lastError).slice(0, 140);
      } else {
        detailEl.textContent = "Password, 2FA, private, and banking pages are always blocked.";
      }
    } catch (err) {
      statusEl.textContent = "offline";
      statusEl.className = "badge warn";
      detailEl.textContent = String(err && err.message || err).slice(0, 140);
    }
  }

  enabledEl.addEventListener("change", async () => {
    await chrome.runtime.sendMessage({
      target: "nikki_sw",
      op: "set_enabled",
      enabled: enabledEl.checked,
    });
    await refresh();
  });

  reconnectBtn.addEventListener("click", async () => {
    await chrome.runtime.sendMessage({ target: "nikki_sw", op: "reconnect" });
    await refresh();
  });

  await refresh();
})();
