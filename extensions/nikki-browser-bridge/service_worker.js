/* MV3 service worker connecting Chrome/Edge tabs to Nikki's Native Messaging host.
 * Persistent settings live in chrome.storage.local; ephemeral bridge status lives
 * in chrome.storage.session. All listeners are registered synchronously at top level.
 */
importScripts("guard.js");

const HOST_NAME = "com.nikki.browser_bridge";
const KEEPALIVE_ALARM = "nikki_bridge_keepalive";
const PROTOCOL_VERSION = "1";

let activePort = null;

function replyEnvelope(id, ok, payload) {
  if (ok) {
    return { id, ok: true, protocol_version: PROTOCOL_VERSION, result: payload };
  }
  const err = payload && typeof payload === "object"
    ? payload
    : { code: "bridge_error", message: String(payload || "Unknown bridge error.") };
  return {
    id,
    ok: false,
    protocol_version: PROTOCOL_VERSION,
    error: { code: String(err.code || "bridge_error"), message: String(err.message || "Error") },
  };
}

async function getConfig() {
  const data = await chrome.storage.local.get({ enabled: true });
  return { enabled: Boolean(data.enabled) };
}

async function setStatus(status, lastError) {
  await chrome.storage.session.set({
    bridgeStatus: status,
    lastError: String(lastError || ""),
    updatedAt: Date.now(),
  });
}

async function sendToTabContent(tabId, op, args) {
  try {
    return await chrome.tabs.sendMessage(tabId, { target: "nikki_content", op, args: args || {} });
  } catch (_err) {
    // Tab may have been open before extension load; inject once idempotently and retry.
    await chrome.scripting.executeScript({
      target: { tabId },
      files: ["guard.js", "dom_ops.js", "content.js"],
    });
    return await chrome.tabs.sendMessage(tabId, { target: "nikki_content", op, args: args || {} });
  }
}

async function resolveTab(tabIdArg) {
  if (typeof tabIdArg === "number" && tabIdArg > 0) {
    return await chrome.tabs.get(tabIdArg);
  }
  const tabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tabs || tabs.length === 0) {
    throw { code: "tab_not_found", message: "No active browser tab found." };
  }
  return tabs[0];
}

function sanitizeTab(tab) {
  const rawUrl = String(tab.url || "");
  const pageCheck = globalThis.NikkiGuard.isBlockedPage(rawUrl, String(tab.title || ""), false);
  return {
    id: tab.id,
    window_id: tab.windowId,
    title: pageCheck.blocked ? "[blocked page]" : String(tab.title || "").slice(0, 120),
    url: pageCheck.blocked ? "" : globalThis.NikkiGuard.stripUrl(rawUrl),
    is_selected: Boolean(tab.active),
    incognito: Boolean(tab.incognito),
    blocked: pageCheck.blocked,
    block_reason: pageCheck.reason,
  };
}

async function handleNativeCommand(msg) {
  const id = String((msg && msg.id) || "");
  const op = String((msg && msg.op) || "");
  const args = (msg && typeof msg.args === "object" && msg.args) || {};

  if (!id) return;
  const { enabled } = await getConfig();
  if (!enabled && op !== "ping") {
    postToHost(replyEnvelope(id, false, { code: "bridge_disabled", message: "Nikki Browser Bridge is paused in the extension popup." }));
    return;
  }

  try {
    if (op === "ping") {
      postToHost(replyEnvelope(id, true, { pong: true, enabled, protocol_version: PROTOCOL_VERSION, mode: "extension" }));
      return;
    }

    if (op === "list_tabs") {
      const tabs = await chrome.tabs.query({ lastFocusedWindow: true });
      const safeTabs = tabs.filter((t) => !t.incognito).map(sanitizeTab);
      postToHost(replyEnvelope(id, true, { count: safeTabs.length, tabs: safeTabs, mode: "extension" }));
      return;
    }

    if (op === "select_tab") {
      const query = String(args.query || "").trim().toLowerCase();
      const targetId = args.tab_id;
      const tabs = await chrome.tabs.query({ lastFocusedWindow: true });
      const candidates = tabs.filter((t) => !t.incognito);
      const chosen = typeof targetId === "number"
        ? candidates.find((t) => t.id === targetId)
        : candidates.find((t) => String(t.title || "").toLowerCase().includes(query));
      if (!chosen) {
        postToHost(replyEnvelope(id, false, { code: "tab_not_found", message: "Matching non-private tab not found." }));
        return;
      }
      await chrome.tabs.update(chosen.id, { active: true });
      if (chosen.windowId) {
        await chrome.windows.update(chosen.windowId, { focused: true });
      }
      postToHost(replyEnvelope(id, true, { activated: true, tab: sanitizeTab(chosen), mode: "extension" }));
      return;
    }

    if (op === "new_tab" || op === "navigate") {
      const url = String(args.url || "").trim();
      const check = globalThis.NikkiGuard.isBlockedPage(url, "", false);
      if (check.blocked) {
        postToHost(replyEnvelope(id, false, { code: "blocked_url", message: `Blocked URL (${check.reason}).` }));
        return;
      }
      const tab = op === "new_tab"
        ? await chrome.tabs.create({ url, active: true })
        : await chrome.tabs.update((await resolveTab(args.tab_id)).id, { url });
      postToHost(replyEnvelope(id, true, { tab: sanitizeTab(tab), verified: true, mode: "extension" }));
      return;
    }

    if (op === "close_tab") {
      const tab = await resolveTab(args.tab_id);
      if (tab.incognito) {
        postToHost(replyEnvelope(id, false, { code: "blocked_window", message: "Refused access to private tab." }));
        return;
      }
      await chrome.tabs.remove(tab.id);
      postToHost(replyEnvelope(id, true, { closed: true, mode: "extension" }));
      return;
    }

    if (op === "back") {
      const tab = await resolveTab(args.tab_id);
      if (tab.incognito) {
        postToHost(replyEnvelope(id, false, { code: "blocked_window", message: "Refused access to private tab." }));
        return;
      }
      await chrome.tabs.goBack(tab.id);
      postToHost(replyEnvelope(id, true, { sent: true, mode: "extension" }));
      return;
    }

    if (op === "snapshot" || op === "page_input" || op === "scroll") {
      const tab = await resolveTab(args.tab_id);
      if (tab.incognito) {
        postToHost(replyEnvelope(id, false, { code: "blocked_window", message: "Refused access to private tab." }));
        return;
      }
      const urlCheck = globalThis.NikkiGuard.isBlockedPage(String(tab.url || ""), String(tab.title || ""), false);
      if (urlCheck.blocked) {
        postToHost(replyEnvelope(id, false, { code: "blocked_window", message: `Blocked page (${urlCheck.reason}).` }));
        return;
      }
      const res = await sendToTabContent(tab.id, op, args);
      if (res && res.ok) {
        postToHost(replyEnvelope(id, true, { ...res.result, tab_id: tab.id }));
      } else {
        postToHost(replyEnvelope(id, false, (res && res.error) || { code: "content_error", message: "Content script rejected request." }));
      }
      return;
    }

    postToHost(replyEnvelope(id, false, { code: "unknown_op", message: `Unsupported bridge op: ${op}` }));
  } catch (err) {
    postToHost(replyEnvelope(id, false, err && err.code ? err : { code: "bridge_error", message: String(err && err.message || err) }));
  }
}

function postToHost(msg) {
  if (!activePort) return;
  try {
    activePort.postMessage(msg);
  } catch (_err) {
    activePort = null;
  }
}

async function ensureConnected() {
  const { enabled } = await getConfig();
  if (!enabled) {
    if (activePort) {
      activePort.disconnect();
      activePort = null;
    }
    await setStatus("paused", "");
    return;
  }
  if (activePort) return;
  try {
    const port = chrome.runtime.connectNative(HOST_NAME);
    activePort = port;
    await setStatus("connected", "");
    port.onMessage.addListener((msg) => {
      void handleNativeCommand(msg);
    });
    port.onDisconnect.addListener(() => {
      const errMsg = chrome.runtime.lastError ? chrome.runtime.lastError.message : "Host disconnected";
      activePort = null;
      void setStatus("disconnected", errMsg);
    });
  } catch (err) {
    activePort = null;
    await setStatus("disconnected", String(err && err.message || err));
  }
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create(KEEPALIVE_ALARM, { periodInMinutes: 0.5 });
  void ensureConnected();
});

chrome.runtime.onStartup.addListener(() => {
  chrome.alarms.create(KEEPALIVE_ALARM, { periodInMinutes: 0.5 });
  void ensureConnected();
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm && alarm.name === KEEPALIVE_ALARM) {
    void ensureConnected();
  }
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || message.target !== "nikki_sw") return undefined;
  (async () => {
    try {
      if (message.op === "get_state") {
        const cfg = await getConfig();
        const st = await chrome.storage.session.get({ bridgeStatus: "disconnected", lastError: "" });
        const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
        const pageBlock = tab
          ? globalThis.NikkiGuard.isBlockedPage(String(tab.url || ""), String(tab.title || ""), false)
          : { blocked: false, reason: "" };
        sendResponse({
          ok: true,
          enabled: cfg.enabled,
          status: activePort ? "connected" : st.bridgeStatus,
          lastError: st.lastError,
          pageBlocked: pageBlock.blocked,
          pageBlockReason: pageBlock.reason,
        });
        return;
      }
      if (message.op === "set_enabled") {
        await chrome.storage.local.set({ enabled: Boolean(message.enabled) });
        await ensureConnected();
        sendResponse({ ok: true, enabled: Boolean(message.enabled) });
        return;
      }
      if (message.op === "reconnect") {
        await ensureConnected();
        sendResponse({ ok: true });
        return;
      }
      sendResponse({ ok: false, error: "unknown_op" });
    } catch (err) {
      sendResponse({ ok: false, error: String(err && err.message || err) });
    }
  })();
  return true;
});
