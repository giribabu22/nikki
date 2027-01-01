"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const EXT_DIR = path.resolve(__dirname, "..", "..", "extensions", "nikki-browser-bridge");
const Guard = require(path.join(EXT_DIR, "guard.js"));
const DomOps = require(path.join(EXT_DIR, "dom_ops.js"));

class FakeEvent {
  constructor(type, init = {}) {
    this.type = type;
    this.bubbles = Boolean(init.bubbles);
    this.composed = Boolean(init.composed);
  }
}

function makeEl(tagName, attrs = {}, extra = {}) {
  const events = [];
  const el = {
    nodeType: 1,
    tagName: tagName.toUpperCase(),
    attrs: { ...attrs },
    children: extra.children || [],
    shadowRoot: extra.shadowRoot || null,
    hidden: Boolean(extra.hidden),
    disabled: Boolean(extra.disabled),
    isConnected: extra.isConnected !== false,
    isContentEditable: Boolean(extra.isContentEditable),
    type: attrs.type || extra.type || "",
    name: attrs.name || extra.name || "",
    id: attrs.id || extra.id || "",
    placeholder: attrs.placeholder || extra.placeholder || "",
    autocomplete: attrs.autocomplete || extra.autocomplete || "",
    href: attrs.href || extra.href || "",
    value: extra.value !== undefined ? extra.value : attrs.value || "",
    textContent: extra.textContent || "",
    innerText: extra.innerText || extra.textContent || "",
    checked: Boolean(extra.checked),
    options: extra.options || [],
    _form: Boolean(extra.inForm),
    _rootHost: extra.rootHost || null,
    _clicked: 0,
    _focused: 0,
    _events: events,
    getAttribute(k) {
      return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null;
    },
    getBoundingClientRect() {
      return extra.rect || { left: 10, top: 20, right: 110, bottom: 50, width: 100, height: 30 };
    },
    closest(sel) {
      return sel === "form" && this._form ? {} : null;
    },
    getRootNode() {
      return this._rootHost ? { host: this._rootHost } : {};
    },
    dispatchEvent(ev) {
      events.push(ev);
      return true;
    },
    click() {
      this._clicked += 1;
    },
    focus() {
      this._focused += 1;
    },
  };
  return el;
}

test("manifest.json is valid MV3 with existing files and CSP-safe popup", () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(EXT_DIR, "manifest.json"), "utf8"));
  assert.equal(manifest.manifest_version, 3);
  assert.ok(manifest.permissions.includes("nativeMessaging"));
  assert.ok(manifest.permissions.includes("tabs"));
  assert.ok(manifest.permissions.includes("storage"));
  assert.equal(manifest.icons, undefined); // never reference missing icon files
  assert.ok(fs.existsSync(path.join(EXT_DIR, manifest.background.service_worker)));
  assert.ok(fs.existsSync(path.join(EXT_DIR, manifest.action.default_popup)));
  for (const cs of manifest.content_scripts) {
    for (const file of cs.js) {
      assert.ok(fs.existsSync(path.join(EXT_DIR, file)), `missing content script ${file}`);
    }
  }
  const popupHtml = fs.readFileSync(path.join(EXT_DIR, "popup.html"), "utf8");
  assert.doesNotMatch(popupHtml, /\bon[a-z]+\s*=/i);
  assert.doesNotMatch(popupHtml, /<script>(?!<\/script>)/i);
});

test("guard strips URL secrets and blocks private, auth, and banking pages", () => {
  assert.equal(
    Guard.stripUrl("https://user:pass@example.org/search?q=desk&token=abc&api_key=xyz#sec"),
    "https://example.org/search?q=desk&token=%5Bredacted%5D&api_key=%5Bredacted%5D"
  );
  assert.equal(Guard.stripUrl("chrome://settings"), "chrome://[blocked]");

  for (const url of [
    "chrome://extensions",
    "edge://settings",
    "file:///C:/Users/me/a.html",
    "http://localhost:8080/",
    "http://127.0.0.1:5000/",
    "http://192.168.1.10/",
    "http://[::1]:3000/",
    "http://[::ffff:10.0.0.2]/",
  ]) {
    assert.equal(Guard.isBlockedUrl(url).blocked, true, `expected blocked: ${url}`);
  }
  assert.equal(Guard.isBlockedUrl("https://example.org/docs").blocked, false);

  assert.equal(Guard.isBlockedPage("https://example.org/login", "Welcome", false).blocked, true);
  assert.equal(Guard.isBlockedPage("https://example.org/home", "Two-Factor Authentication", false).blocked, true);
  assert.equal(Guard.isBlockedPage("https://chase.com/dashboard", "Dashboard", false).blocked, true);
  assert.equal(Guard.isBlockedPage("https://example.org/form", "Feedback", true).blocked, true);
  assert.equal(Guard.isBlockedPage("https://example.org/shop", "Headphones", false).blocked, false);

  assert.equal(Guard.isSecretField({ type: "password" }), true);
  assert.equal(Guard.isSecretField({ type: "text", autocomplete: "one-time-code" }), true);
  assert.equal(Guard.isSecretField({ type: "text", name: "cvv" }), true);
  assert.equal(Guard.isSecretField({ type: "text", label: "Search query" }), false);

  assert.deepEqual(Guard.isSubmitOrRisky({ type: "submit", tag: "button", label: "Continue" }), {
    isSubmit: true,
    isRisky: true,
  });
  assert.deepEqual(Guard.isSubmitOrRisky({ type: "button", tag: "button", label: "Delete item" }), {
    isSubmit: false,
    isRisky: true,
  });
  assert.deepEqual(Guard.isSubmitOrRisky({ type: "button", tag: "button", label: "Next page" }), {
    isSubmit: false,
    isRisky: false,
  });
});

test("dom_ops traverses open Shadow DOM, fills SPA inputs with native setter, and enforces submit guard", () => {
  const shadowBtn = makeEl("button", { type: "button" }, { textContent: "Open details", rootHost: {} });
  const host = makeEl("my-widget", {}, { shadowRoot: { children: [shadowBtn] } });
  const searchInput = makeEl("input", { type: "text", id: "q", placeholder: "Search items" });
  const sizeSelect = makeEl(
    "select",
    { id: "size", "aria-label": "Size" },
    { options: [{ value: "s", text: "Small", selected: true }, { value: "l", text: "Large", selected: false }], value: "s" }
  );
  const submitBtn = makeEl("button", { type: "submit" }, { textContent: "Place order", inForm: true });

  const nativeWrites = [];
  function FakeInput() {}
  Object.defineProperty(FakeInput.prototype, "value", {
    set(v) {
      nativeWrites.push(v);
      this._v = v;
    },
    get() {
      return this._v || "";
    },
  });
  delete searchInput.value;
  Object.setPrototypeOf(searchInput, FakeInput.prototype);
  searchInput.value = "";

  const win = {
    location: { href: "https://example.org/products?q=lamp&token=secret#top" },
    innerWidth: 1280,
    innerHeight: 720,
    Event: FakeEvent,
    HTMLInputElement: FakeInput,
    getComputedStyle: () => ({ display: "block", visibility: "visible", opacity: "1" }),
  };
  const doc = {
    title: "Catalog",
    body: makeEl("body", {}, { children: [host, searchInput, sizeSelect, submitBtn] }),
    querySelector: () => null,
  };

  const snapObj = DomOps.createSnapshotter();
  const snap = snapObj.snapshot(doc, win);
  assert.equal(snap.blocked, false);
  assert.equal(snap.url, "https://example.org/products?q=lamp&token=%5Bredacted%5D");

  const shadowNode = snap.nodes.find((n) => n.name === "Open details");
  assert.ok(shadowNode);
  assert.equal(shadowNode.in_shadow_dom, true);

  const inputNode = snap.nodes.find((n) => n.name === "Search items");
  const typed = snapObj.act(inputNode.id, "type", "desk lamp", {}, win);
  assert.equal(typed.ok, true);
  assert.equal(typed.verified, true);
  assert.deepEqual(nativeWrites, ["", "desk lamp"]);
  assert.deepEqual(
    searchInput._events.map((e) => `${e.type}:${e.bubbles}:${e.composed}`),
    ["input:true:true", "change:true:true"]
  );

  const selectNode = snap.nodes.find((n) => n.name === "Size");
  const chosen = snapObj.act(selectNode.id, "choose", "Large", {}, win);
  assert.equal(chosen.ok, true);
  assert.equal(chosen.verified, true);
  assert.equal(chosen.selected, "Large");

  const submitNode = snap.nodes.find((n) => n.name === "Place order");
  assert.equal(submitNode.is_submit, true);
  assert.equal(submitNode.is_risky, true);
  const blockedClick = snapObj.act(submitNode.id, "click", "", { allowSubmit: false }, win);
  assert.equal(blockedClick.ok, false);
  assert.equal(blockedClick.error, "submit_guarded");
  assert.equal(submitBtn._clicked, 0);

  const approvedClick = snapObj.act(submitNode.id, "click", "", { allowSubmit: true }, win);
  assert.equal(approvedClick.ok, true);
  assert.equal(submitBtn._clicked, 1);

  shadowBtn.isConnected = false;
  assert.equal(snapObj.act(shadowNode.id, "click", "", {}, win).error, "stale_ref");
});

test("dom_ops blocks entire snapshot when a password field exists inside Shadow DOM", () => {
  const pwd = makeEl("input", { type: "password", name: "pwd" }, { rootHost: {} });
  const host = makeEl("auth-box", {}, { shadowRoot: { children: [pwd] } });
  const doc = { title: "Account", body: makeEl("body", {}, { children: [host] }), querySelector: () => null };
  const win = { location: { href: "https://example.org/account" }, getComputedStyle: () => ({}) };

  const snap = DomOps.createSnapshotter().snapshot(doc, win);
  assert.equal(snap.blocked, true);
  assert.equal(snap.reason, "password_form_present");
  assert.deepEqual(snap.nodes, []);
});
