/* Thin MV3 content script delegating DOM snapshot and actions to NikkiDomOps. */
(() => {
  "use strict";

  if (globalThis.__nikkiContentLoaded) return;
  globalThis.__nikkiContentLoaded = true;

  const snapshotter = globalThis.NikkiDomOps.createSnapshotter();

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message || message.target !== "nikki_content") {
      return undefined;
    }
    try {
      if (message.op === "snapshot") {
        const result = snapshotter.snapshot(document, window, message.args || {});
        sendResponse({ ok: true, result });
      } else if (message.op === "page_input") {
        const args = message.args || {};
        const out = snapshotter.act(
          args.element_id,
          args.event,
          args.text || "",
          { allowSubmit: args.allow_submit === true },
          window
        );
        if (out.ok) {
          sendResponse({ ok: true, result: out });
        } else {
          sendResponse({ ok: false, error: { code: out.error || "action_failed", message: out.message || "Action failed." } });
        }
      } else if (message.op === "scroll") {
        const dir = String((message.args && message.args.direction) || "down");
        const px = Math.max(80, Math.min(Number((message.args && message.args.amount) || 500), 4000));
        if (dir === "top") {
          window.scrollTo({ top: 0, behavior: "instant" });
        } else if (dir === "bottom") {
          window.scrollTo({ top: document.documentElement.scrollHeight, behavior: "instant" });
        } else {
          window.scrollBy({ top: dir === "up" ? -px : px, behavior: "instant" });
        }
        sendResponse({ ok: true, result: { sent: true, scrollY: Math.round(window.scrollY || 0) } });
      } else {
        sendResponse({ ok: false, error: { code: "unknown_op", message: `Unsupported content op: ${message.op}` } });
      }
    } catch (err) {
      sendResponse({ ok: false, error: { code: "content_error", message: String(err && err.message || err) } });
    }
    return false;
  });
})();
