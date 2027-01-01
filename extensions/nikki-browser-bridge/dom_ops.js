/* Pure DOM snapshot (including open Shadow DOM), SPA-safe form fill, click,
 * select, hover, and submit-guard helpers. Testable in Node.js with a minimal
 * mock DOM or injected into Chrome/Edge tabs via manifest content_scripts.
 */
(function (root) {
  "use strict";

  const Guard =
    (typeof module !== "undefined" && module.exports && typeof require === "function"
      ? require("./guard.js")
      : null) || root.NikkiGuard;

  const MAX_NODES = 160;
  const MAX_DEPTH = 40;
  const MAX_TEXT_LEN = 160;
  const INTERACTIVE_TAGS = new Set([
    "a",
    "button",
    "input",
    "textarea",
    "select",
    "summary",
    "option",
  ]);
  const ROLE_MAP = {
    a: "link",
    button: "btn",
    input: "edit",
    textarea: "edit",
    select: "combo",
    summary: "btn",
    option: "item",
    textbox: "edit",
    searchbox: "edit",
    combobox: "combo",
    listbox: "combo",
    checkbox: "chk",
    radio: "rad",
    tab: "tab",
    menuitem: "menu",
    link: "link",
    listitem: "item",
  };

  function normText(value, limit) {
    const clean = String(value || "").replace(/\s+/g, " ").trim();
    const cap = limit || MAX_TEXT_LEN;
    return clean.length > cap ? clean.slice(0, cap) : clean;
  }

  function elementRole(el) {
    const tag = String(el.tagName || "").toLowerCase();
    const ariaRole = String(el.getAttribute && el.getAttribute("role") || "").toLowerCase();
    const type = String(el.type || (el.getAttribute && el.getAttribute("type")) || "").toLowerCase();
    if (tag === "input") {
      if (type === "checkbox") return "chk";
      if (type === "radio") return "rad";
      if (type === "submit" || type === "button" || type === "reset") return "btn";
      return "edit";
    }
    if (ROLE_MAP[ariaRole]) return ROLE_MAP[ariaRole];
    if (ROLE_MAP[tag]) return ROLE_MAP[tag];
    if (el.isContentEditable) return "edit";
    return "text";
  }

  function isInteractive(el) {
    if (!el || el.nodeType !== 1) return false;
    const tag = String(el.tagName || "").toLowerCase();
    if (INTERACTIVE_TAGS.has(tag)) return true;
    const role = String((el.getAttribute && el.getAttribute("role")) || "").toLowerCase();
    if (ROLE_MAP[role]) return true;
    if (el.isContentEditable) return true;
    const tabIdx = el.getAttribute && el.getAttribute("tabindex");
    return tabIdx !== null && tabIdx !== undefined && tabIdx !== "-1" && tabIdx !== "";
  }

  function isVisible(el, win) {
    if (!el || el.nodeType !== 1) return false;
    if (el.hidden) return false;
    if (el.getAttribute && el.getAttribute("aria-hidden") === "true") return false;
    const style = win && typeof win.getComputedStyle === "function" ? win.getComputedStyle(el) : null;
    if (style) {
      if (style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0) {
        return false;
      }
    }
    if (typeof el.getBoundingClientRect === "function") {
      const r = el.getBoundingClientRect();
      if (r && r.width <= 0 && r.height <= 0) return false;
    }
    return true;
  }

  function associatedLabel(el, doc) {
    if (!el) return "";
    const ariaLabel = el.getAttribute && el.getAttribute("aria-label");
    if (ariaLabel) return normText(ariaLabel);
    const id = el.id || (el.getAttribute && el.getAttribute("id"));
    if (id && doc && typeof doc.querySelector === "function") {
      try {
        const lbl = doc.querySelector(`label[for="${String(id).replace(/"/g, '\\"')}"]`);
        if (lbl && lbl.textContent) return normText(lbl.textContent);
      } catch (_err) {
        // Ignore invalid CSS selector characters in legacy ids.
      }
    }
    if (el.placeholder) return normText(el.placeholder);
    const tag = String(el.tagName || "").toLowerCase();
    if (tag === "input") {
      const type = String(el.type || "").toLowerCase();
      if (type === "submit" || type === "button") return normText(el.value);
      return normText(el.name || id || "");
    }
    return normText(el.innerText || el.textContent || el.title || el.name || "");
  }

  function buildMeta(el, doc) {
    const tag = String(el.tagName || "").toLowerCase();
    const type = String(el.type || (el.getAttribute && el.getAttribute("type")) || "").toLowerCase();
    const inForm = Boolean(typeof el.closest === "function" ? el.closest("form") : el.form);
    const label = associatedLabel(el, doc);
    return {
      tag,
      type,
      role: elementRole(el),
      name: (el.getAttribute && el.getAttribute("name")) || el.name || "",
      id: (el.getAttribute && el.getAttribute("id")) || el.id || "",
      label,
      ariaLabel: (el.getAttribute && el.getAttribute("aria-label")) || "",
      placeholder: (el.getAttribute && el.getAttribute("placeholder")) || el.placeholder || "",
      autocomplete: (el.getAttribute && el.getAttribute("autocomplete")) || el.autocomplete || "",
      value: tag === "button" ? el.textContent || "" : type === "submit" || type === "button" ? el.value || "" : "",
      inForm,
    };
  }

  function walkDom(rootNode, visitor, maxDepth) {
    const limitDepth = maxDepth || MAX_DEPTH;
    const stack = [{ node: rootNode, depth: 0 }];
    while (stack.length > 0) {
      const current = stack.pop();
      if (!current || !current.node || current.depth > limitDepth) continue;
      const el = current.node;
      const shouldStop = visitor(el);
      if (shouldStop) return;
      if (el.shadowRoot && el.shadowRoot.children) {
        const sc = el.shadowRoot.children;
        for (let i = sc.length - 1; i >= 0; i -= 1) {
          stack.push({ node: sc[i], depth: current.depth + 1 });
        }
      }
      if (el.children) {
        const ch = el.children;
        for (let i = ch.length - 1; i >= 0; i -= 1) {
          stack.push({ node: ch[i], depth: current.depth + 1 });
        }
      }
    }
  }

  function createSnapshotter() {
    const refs = new Map();

    function snapshot(doc, win, opts) {
      const options = opts || {};
      const maxNodes = Math.max(1, Math.min(Number(options.maxNodes) || MAX_NODES, MAX_NODES));
      const rawUrl = String((win && win.location && win.location.href) || (doc && doc.URL) || "");
      const title = normText(doc && doc.title, 120);
      const safeUrl = Guard.stripUrl(rawUrl);

      let hasPasswordInput = false;
      const body = (doc && doc.body) || (doc && doc.documentElement);
      if (!body) {
        return { url: safeUrl, title, nodes: [], truncated: false, blocked: true, reason: "no_body", mode: "extension" };
      }

      walkDom(body, (el) => {
        const tag = String(el.tagName || "").toLowerCase();
        const type = String(el.type || (el.getAttribute && el.getAttribute("type")) || "").toLowerCase();
        if (tag === "input" && type === "password") {
          hasPasswordInput = true;
          return true;
        }
        return false;
      });

      const pageGuard = Guard.isBlockedPage(rawUrl, title, hasPasswordInput);
      if (pageGuard.blocked) {
        refs.clear();
        return {
          url: safeUrl,
          title,
          nodes: [],
          truncated: false,
          blocked: true,
          reason: pageGuard.reason,
          mode: "extension",
        };
      }

      refs.clear();
      const nodes = [];
      let truncated = false;
      let seq = 0;

      walkDom(body, (el) => {
        if (nodes.length >= maxNodes) {
          truncated = true;
          return true;
        }
        if (!isInteractive(el) || !isVisible(el, win)) return false;
        const meta = buildMeta(el, doc);
        if (meta.type === "hidden") return false;
        const isProtected = Guard.isSecretField(meta);
        const risk = Guard.isSubmitOrRisky(meta);
        const rectObj = typeof el.getBoundingClientRect === "function" ? el.getBoundingClientRect() : null;
        const rect = rectObj
          ? [Math.round(rectObj.left), Math.round(rectObj.top), Math.round(rectObj.right), Math.round(rectObj.bottom)]
          : [0, 0, 0, 0];
        seq += 1;
        const refId = `e${seq}`;
        refs.set(refId, { el, meta, isProtected, isSubmit: risk.isSubmit, isRisky: risk.isRisky });

        let state = "";
        if (meta.role === "chk" || meta.role === "rad") {
          state = el.checked ? "checked" : "unchecked";
        } else if (el.disabled) {
          state = "disabled";
        }

        const node = {
          id: refId,
          role: meta.role,
          name: isProtected ? "[protected]" : meta.label,
          rect,
          is_protected: isProtected,
          is_submit: risk.isSubmit,
          is_risky: risk.isRisky,
          in_shadow_dom: Boolean(typeof el.getRootNode === "function" && el.getRootNode() && el.getRootNode().host),
        };
        if (state) node.state = state;
        if (meta.role === "link" && el.href) {
          node.href = Guard.stripUrl(el.href);
        }
        if (!isProtected && (meta.role === "edit" || meta.role === "combo") && typeof el.value === "string" && el.value) {
          node.value = normText(el.value, 120);
        }
        nodes.push(node);
        return false;
      });

      return {
        url: safeUrl,
        title,
        nodes,
        truncated,
        blocked: false,
        reason: "",
        rect: [
          0,
          0,
          Number((win && win.innerWidth) || 0),
          Number((win && win.innerHeight) || 0),
        ],
        mode: "extension",
      };
    }

    function setNativeValue(el, value, win) {
      const tag = String(el.tagName || "").toLowerCase();
      const proto =
        tag === "textarea"
          ? win && win.HTMLTextAreaElement && win.HTMLTextAreaElement.prototype
          : win && win.HTMLInputElement && win.HTMLInputElement.prototype;
      const desc = proto ? Object.getOwnPropertyDescriptor(proto, "value") : null;
      if (desc && typeof desc.set === "function") {
        desc.set.call(el, value);
      } else {
        el.value = value;
      }
      if (typeof el.dispatchEvent === "function" && win && typeof win.Event === "function") {
        el.dispatchEvent(new win.Event("input", { bubbles: true, composed: true }));
        el.dispatchEvent(new win.Event("change", { bubbles: true, composed: true }));
      }
    }

    function act(refId, event, text, opts, win) {
      const options = opts || {};
      const entry = refs.get(String(refId || ""));
      if (!entry) {
        return { ok: false, error: "stale_ref", message: "That element is gone; read the page again." };
      }
      const el = entry.el;
      if (el.isConnected === false) {
        refs.delete(String(refId || ""));
        return { ok: false, error: "stale_ref", message: "That element detached from the page." };
      }
      if (el.disabled) {
        return { ok: false, error: "control_disabled", message: "That control is disabled." };
      }
      if (entry.isProtected && (event === "type" || event === "choose")) {
        return { ok: false, error: "protected_field", message: "Refused to modify protected credential field." };
      }

      if (event === "click") {
        if ((entry.isSubmit || entry.isRisky) && options.allowSubmit !== true) {
          return {
            ok: false,
            error: "submit_guarded",
            message: "Submit or consequential action requires explicit approval.",
          };
        }
        if (typeof el.focus === "function") el.focus();
        if (typeof el.click === "function") el.click();
        return { ok: true, sent: true, verified: true, event: "click" };
      }

      if (event === "hover") {
        if (typeof el.dispatchEvent === "function" && win && typeof win.Event === "function") {
          el.dispatchEvent(new win.Event("pointerover", { bubbles: true, composed: true }));
          el.dispatchEvent(new win.Event("mouseover", { bubbles: true, composed: true }));
        }
        return { ok: true, sent: true, verified: true, event: "hover" };
      }

      if (event === "type") {
        const value = String(text || "");
        if (typeof el.focus === "function") el.focus();
        if (el.isContentEditable) {
          el.textContent = value;
          if (typeof el.dispatchEvent === "function" && win && typeof win.Event === "function") {
            el.dispatchEvent(new win.Event("input", { bubbles: true, composed: true }));
          }
          const readBack = String(el.textContent || "");
          return { ok: true, sent: true, verified: readBack === value, event: "type" };
        }
        setNativeValue(el, value, win);
        const readBack = String(el.value || "");
        return { ok: true, sent: true, verified: readBack === value, event: "type" };
      }

      if (event === "choose") {
        const wanted = String(text || "").trim().toLowerCase();
        const optsList = Array.from(el.options || []);
        const match = optsList.find(
          (o) =>
            String(o.value || "").trim().toLowerCase() === wanted ||
            String(o.text || o.textContent || "").trim().toLowerCase() === wanted
        );
        if (!match) {
          return { ok: false, error: "option_not_found", message: "Option not found in select element." };
        }
        el.value = match.value;
        match.selected = true;
        if (typeof el.dispatchEvent === "function" && win && typeof win.Event === "function") {
          el.dispatchEvent(new win.Event("input", { bubbles: true, composed: true }));
          el.dispatchEvent(new win.Event("change", { bubbles: true, composed: true }));
        }
        const readBack = String(el.value || "");
        return {
          ok: true,
          sent: true,
          verified: readBack === String(match.value || ""),
          event: "choose",
          selected: String(match.text || match.value || ""),
        };
      }

      return { ok: false, error: "unsupported_event", message: `Unsupported page event: ${event}` };
    }

    return { snapshot, act, refs };
  }

  const api = { createSnapshotter, walkDom };
  root.NikkiDomOps = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this);
