"""The only JavaScript the agent browser runs in pages. Fixed text,
written here; nothing a model or a page supplies is ever evaluated."""

SNAPSHOT_JS = r"""
(maxItems) => {
  const SEL = 'a[href],button,input:not([type=hidden]),select,textarea,summary,' +
    '[role=button],[role=link],[role=checkbox],[role=radio],[role=tab],[role=menuitem],' +
    '[role=option],[role=combobox],[role=textbox],[role=switch],[contenteditable=""],[contenteditable=true]';
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const s = getComputedStyle(el);
    if (s.visibility === 'hidden' || s.display === 'none' || Number(s.opacity) < 0.05) return false;
    if (r.bottom < -2000 || r.right < -50 || r.left > (window.innerWidth + 2000)) return false;
    return true;
  };
  const rgb = (c) => {
    const m = String(c || '').match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(/[\s,\/]+/).filter(Boolean).map(Number);
    return {r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1};
  };
  const legible = (el) => {
    if (!visible(el) || el.closest('[aria-hidden=true]')) return false;
    const s = getComputedStyle(el);
    const fg = rgb(s.color);
    if (parseFloat(s.fontSize) < 4 || (fg && fg.a < 0.1)) return false;
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      const es = getComputedStyle(e);
      if (es.backgroundImage && es.backgroundImage !== 'none') return true;
      const bg = rgb(es.backgroundColor);
      if (bg && bg.a > 0.5) return !fg || Math.abs(fg.r - bg.r) + Math.abs(fg.g - bg.g) + Math.abs(fg.b - bg.b) >= 24;
    }
    return !fg || (255 - fg.r) + (255 - fg.g) + (255 - fg.b) >= 24;
  };
  const SECRET_AC = /^(cc-|one-time-code|current-password|new-password)/;
  const SECRET_NAME = /(passw|card.?num|cardnumber|cvv|cvc|security.?code|otp|one.?time|\bpin\b)/i;
  const isSecret = (el) => {
    if (el.tagName !== 'INPUT') return false;
    const t = (el.type || '').toLowerCase();
    if (t === 'password') return true;
    if (SECRET_AC.test((el.getAttribute('autocomplete') || '').toLowerCase())) return true;
    return SECRET_NAME.test((el.name || '') + ' ' + (el.id || ''));
  };
  const roleOf = (el) => {
    const r = (el.getAttribute('role') || '').toLowerCase();
    if (r) return r;
    const tag = el.tagName;
    if (tag === 'A') return 'link';
    if (tag === 'BUTTON' || tag === 'SUMMARY') return 'button';
    if (tag === 'SELECT') return 'combobox';
    if (tag === 'TEXTAREA') return 'textbox';
    if (tag === 'INPUT') {
      const t = (el.type || 'text').toLowerCase();
      if (t === 'checkbox' || t === 'radio') return t;
      if (['submit', 'button', 'reset', 'image'].includes(t)) return 'button';
      if (t === 'file') return 'file';
      return 'textbox';
    }
    return el.isContentEditable ? 'textbox' : 'generic';
  };
  const labelOf = (el) => {
    const aria = el.getAttribute('aria-label');
    if (clean(aria)) return aria;
    const lb = el.getAttribute('aria-labelledby');
    if (lb) {
      const t = lb.split(/\s+/).map((id) => document.getElementById(id)).filter(Boolean).map((e) => e.innerText).join(' ');
      if (clean(t)) return t;
    }
    if (el.labels && el.labels.length) {
      const t = Array.from(el.labels).map((l) => l.innerText).join(' ');
      if (clean(t)) return t;
    }
    if (el.tagName === 'INPUT' && ['submit', 'button', 'reset'].includes((el.type || '').toLowerCase())) return el.value;
    if (el.tagName !== 'INPUT' && el.tagName !== 'TEXTAREA' && el.tagName !== 'SELECT' && clean(el.innerText)) return el.innerText;
    const img = el.querySelector && el.querySelector('img[alt]');
    return el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('alt') ||
      (img ? img.alt : '') || el.getAttribute('name') || '';
  };
  const isSubmit = (el) => {
    if (el.tagName === 'BUTTON') return !!el.form && (el.getAttribute('type') || 'submit').toLowerCase() === 'submit';
    if (el.tagName === 'INPUT') return ['submit', 'image'].includes((el.type || '').toLowerCase());
    return false;
  };
  const formHasSecret = (f) => !!f && Array.from(f.elements || []).some(isSecret);
  const items = [];
  const els = [];
  let total = 0;
  for (const el of document.querySelectorAll(SEL)) {
    if (!visible(el)) continue;
    total += 1;
    if (items.length >= maxItems) continue;
    const form = el.form || null;
    let selected = '';
    if (el.tagName === 'SELECT' && el.selectedIndex >= 0) selected = clean(el.options[el.selectedIndex].text);
    items.push({
      role: roleOf(el),
      name: clean(labelOf(el)).slice(0, 80),
      tag: el.tagName.toLowerCase(),
      type: (el.type || '').toLowerCase(),
      secret: isSecret(el),
      submit: isSubmit(el),
      secret_form: formHasSecret(form),
      form_action: form ? (form.action || '') : '',
      href: el.tagName === 'A' ? (el.href || '') : '',
      filled: (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') && !!el.value,
      checked: !!el.checked,
      disabled: !!el.disabled,
      selected: selected,
    });
    els.push(el);
  }
  const headings = Array.from(document.querySelectorAll('h1,h2,h3'))
    .filter(legible).map((h) => clean(h.innerText).slice(0, 100)).filter(Boolean).slice(0, 8);
  const ALERT_SEL = '[role=alert],[role=status],[aria-live],.alert,.error,.errors,.success,.notice,.invalid-feedback,.form-error,.toast';
  const alerts = Array.from(document.querySelectorAll(ALERT_SEL))
    .filter(legible).map((a) => clean(a.innerText).slice(0, 160)).filter(Boolean);
  const invalid = Array.from(document.querySelectorAll('[aria-invalid=true]')).filter(visible).length;
  return {items, els, headings, total, alerts: Array.from(new Set(alerts)).slice(0, 5), invalid};
}
"""

FINGERPRINT_JS = r"""
(el) => {
  if (!el || !el.isConnected) return null;
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const r = el.getBoundingClientRect();
  const s = getComputedStyle(el);
  const visible = r.width >= 2 && r.height >= 2 && s.visibility !== 'hidden' && s.display !== 'none' && Number(s.opacity) >= 0.05;
  const form = el.form || null;
  const SECRET_AC = /^(cc-|one-time-code|current-password|new-password)/;
  const SECRET_NAME = /(passw|card.?num|cardnumber|cvv|cvc|security.?code|otp|one.?time|\bpin\b)/i;
  const isSecret = (e) => e.tagName === 'INPUT' && (
    (e.type || '').toLowerCase() === 'password' ||
    SECRET_AC.test((e.getAttribute('autocomplete') || '').toLowerCase()) ||
    SECRET_NAME.test((e.name || '') + ' ' + (e.id || '')));
  let name = el.getAttribute('aria-label') || '';
  if (!clean(name) && el.labels && el.labels.length) name = Array.from(el.labels).map((l) => l.innerText).join(' ');
  if (!clean(name) && el.tagName === 'INPUT' && ['submit', 'button', 'reset'].includes((el.type || '').toLowerCase())) name = el.value;
  if (!clean(name) && !['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName)) name = el.innerText;
  if (!clean(name)) name = el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('name') || '';
  return {
    tag: el.tagName.toLowerCase(),
    type: (el.type || '').toLowerCase(),
    name: clean(name).slice(0, 80),
    secret: isSecret(el),
    submit: (el.tagName === 'BUTTON' && !!form && (el.getAttribute('type') || 'submit').toLowerCase() === 'submit') ||
      (el.tagName === 'INPUT' && ['submit', 'image'].includes((el.type || '').toLowerCase())),
    secret_form: !!form && Array.from(form.elements || []).some(isSecret),
    form_action: form ? (form.action || '') : '',
    href: el.tagName === 'A' ? (el.href || '') : '',
    visible: visible,
    disabled: !!el.disabled,
    editable: el.isContentEditable || el.tagName === 'TEXTAREA' ||
      (el.tagName === 'INPUT' && !['checkbox', 'radio', 'file', 'submit', 'button', 'reset', 'image', 'range', 'color'].includes((el.type || 'text').toLowerCase())),
    search_form: (el.type || '').toLowerCase() === 'search' ||
      /^(q|query|search|s|keywords?|search_query)$/i.test(el.name || '') ||
      (!!form && ((form.getAttribute('role') || '').toLowerCase() === 'search' || /search/i.test(form.action || ''))),
  };
}
"""

SELECTED_JS = r"""
(el) => (el && el.options && el.selectedIndex >= 0) ? {label: el.options[el.selectedIndex].text.trim(), value: el.value} : null
"""

READ_JS = r"""
(maxChars) => {
  const pick = document.querySelector('main, article, [role=main]') || document.body;
  if (!pick) return {text: '', truncated: false, hidden: 0};
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE']);
  const W = Math.max(document.documentElement.scrollWidth, window.innerWidth);
  const H = Math.max(document.documentElement.scrollHeight, window.innerHeight);
  const rgb = (c) => {
    const m = String(c || '').match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(/[\s,\/]+/).filter(Boolean).map(Number);
    return {r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1};
  };
  const backdrop = (el) => {
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      const s = getComputedStyle(e);
      if (s.backgroundImage && s.backgroundImage !== 'none') return null;
      const c = rgb(s.backgroundColor);
      if (c && c.a > 0.5) return c;
    }
    return {r: 255, g: 255, b: 255, a: 1};
  };
  const shut = new Map();
  const structural = (el) => {
    if (!el || el.nodeType !== 1) return false;
    if (shut.has(el)) return shut.get(el);
    let out = false;
    const s = getComputedStyle(el);
    if (el.getAttribute('aria-hidden') === 'true' || el.hidden) out = true;
    else if (s.display === 'none' || s.visibility === 'hidden' || Number(s.opacity) < 0.05) out = true;
    else if (el.checkVisibility && !el.checkVisibility({opacityProperty: true, visibilityProperty: true})) out = true;
    else if (s.display !== 'contents') {
      const r = el.getBoundingClientRect();
      const x = r.left + window.scrollX;
      const y = r.top + window.scrollY;
      if (r.width < 2 || r.height < 2) out = true;
      else if (x + r.width <= 0 || y + r.height <= 0 || x >= W || y >= H) out = true;
    }
    if (!out && el !== pick && el.parentElement) out = structural(el.parentElement);
    shut.set(el, out);
    return out;
  };
  const faint = new Map();
  const unreadable = (el) => {
    if (faint.has(el)) return faint.get(el);
    let out = structural(el);
    if (!out) {
      const s = getComputedStyle(el);
      const fg = rgb(s.color);
      if (parseFloat(s.fontSize) < 4) out = true;
      else if (fg && fg.a < 0.1) out = true;
      else {
        const bg = backdrop(el);
        if (fg && bg && Math.abs(fg.r - bg.r) + Math.abs(fg.g - bg.g) + Math.abs(fg.b - bg.b) < 24) out = true;
      }
    }
    faint.set(el, out);
    return out;
  };
  const blocks = new Map();
  const blockOf = (el) => {
    if (blocks.has(el)) return blocks.get(el);
    let found = pick;
    for (let e = el; e && e !== pick; e = e.parentElement) {
      const d = getComputedStyle(e).display;
      if (!d.startsWith('inline') && d !== 'contents') { found = e; break; }
    }
    blocks.set(el, found);
    return found;
  };
  const lines = [];
  let current = null;
  let line = '';
  let dropped = 0;
  let seen = 0;
  const walker = document.createTreeWalker(pick, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n && seen < 20000; n = walker.nextNode()) {
    seen += 1;
    const t = n.nodeValue.replace(/\s+/g, ' ');
    if (!t.trim()) continue;
    const el = n.parentElement;
    if (!el || SKIP.has(el.tagName)) continue;
    if (unreadable(el)) { dropped += t.trim().length; continue; }
    const b = blockOf(el);
    if (b !== current) {
      if (line.trim()) lines.push(line.trim());
      line = '';
      current = b;
    }
    line += t;
  }
  if (line.trim()) lines.push(line.trim());
  const text = lines.join('\n');
  return {text: text.slice(0, maxChars), truncated: text.length > maxChars, hidden: dropped};
}
"""

GUARD_JS = r"""
(() => {
  if (window.__nikkiGuard) return;
  const g = {agent: false, allowUntil: 0, blocked: []};
  Object.defineProperty(window, '__nikkiGuard', {value: g});
  const now = () => performance.now();
  const methodOf = (form, submitter) => String(
    (submitter && submitter.getAttribute && submitter.getAttribute('formmethod')) ||
    (form && form.getAttribute && form.getAttribute('method')) || 'get').toLowerCase();
  const open = () => now() < g.allowUntil;
  const note = (form, how) => {
    if (g.blocked.length < 20) g.blocked.push({action: String((form && form.action) || location.href), how: how});
  };
  const trusted = (e) => { if (e.isTrusted && !g.agent) g.allowUntil = now() + 10000; };
  window.addEventListener('pointerdown', trusted, true);
  window.addEventListener('keydown', trusted, true);
  window.addEventListener('submit', (e) => {
    if (methodOf(e.target, e.submitter) !== 'post' || open()) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    note(e.target, 'submit');
  }, true);
  const proto = HTMLFormElement.prototype;
  const submit = proto.submit;
  proto.submit = function () {
    if (methodOf(this, null) === 'post' && !open()) { note(this, 'script'); return; }
    return submit.call(this);
  };
})();
"""

GUARD_SET_JS = r"""
([agent, allowMs]) => {
  const g = window.__nikkiGuard;
  if (!g) return false;
  g.agent = !!agent;
  g.allowUntil = allowMs > 0 ? performance.now() + allowMs : (agent ? 0 : g.allowUntil);
  return true;
}
"""

GUARD_TAKE_JS = r"""
() => {
  const g = window.__nikkiGuard;
  return g ? g.blocked.splice(0) : [];
}
"""

LINKS_JS = r"""
() => Array.from(document.querySelectorAll('a[href]')).map((a) => ({
  href: a.href,
  text: (a.innerText || a.getAttribute('aria-label') || a.title || '').replace(/\s+/g, ' ').trim().slice(0, 140),
})).filter((l) => l.href && l.text)
"""

SIGNATURE_JS = r"""
() => {
  const b = document.body;
  return b ? (b.innerText || '').length + ':' + document.querySelectorAll('*').length + ':' + location.href : location.href;
}
"""


MEDIA_JS = r"""
() => {
  const all = Array.from(document.querySelectorAll('video, audio'))
    .filter(m => Number.isFinite(m.duration) && m.duration > 0);
  if (!all.length) return null;
  const m = all.find(x => !x.paused) || all.sort((a, b) => b.duration - a.duration)[0];
  return {kind: m.tagName.toLowerCase(), playing: !m.paused && !m.ended, at: m.currentTime,
          length: m.duration, muted: m.muted || m.volume === 0};
}
"""
