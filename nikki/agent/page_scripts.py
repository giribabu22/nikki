"""The only JavaScript the agent browser runs in pages. Fixed text,
written here; nothing a model or a page supplies is ever evaluated."""

SNAPSHOT_JS = r"""
(maxItems) => {
  const SEL = 'a[href],button,input:not([type=hidden]),select,textarea,summary,' +
    '[role=button],[role=link],[role=checkbox],[role=radio],[role=tab],[role=menuitem],' +
    '[role=option],[role=combobox],[role=textbox],[role=switch],[contenteditable=""],[contenteditable=true]';
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const winOf = (el) => (el && el.ownerDocument && el.ownerDocument.defaultView) || window;
  const parentEl = (el) => el.parentElement || (el.getRootNode && el.getRootNode().host) || null;
  const visible = (el) => {
    const w = winOf(el);
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const s = w.getComputedStyle(el);
    if (s.visibility === 'hidden' || s.display === 'none' || Number(s.opacity) < 0.05) return false;
    if (r.bottom < -2000 || r.right < -50 || r.left > (w.innerWidth + 2000)) return false;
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
    const w = winOf(el);
    const s = w.getComputedStyle(el);
    const fg = rgb(s.color);
    if (parseFloat(s.fontSize) < 4 || (fg && fg.a < 0.1)) return false;
    for (let e = el; e; e = parentEl(e)) {
      if (e.nodeType !== 1) continue;
      const es = winOf(e).getComputedStyle(e);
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
      const root = (el.getRootNode && el.getRootNode()) || document;
      const doc = el.ownerDocument || document;
      const byId = (id) => (root.getElementById ? root.getElementById(id) : null) || doc.getElementById(id);
      const t = lb.split(/\s+/).map(byId).filter(Boolean).map((e) => e.innerText).join(' ');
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
  const headings = [];
  const alertsSet = new Set();
  let invalid = 0;
  let total = 0;
  let visited = 0;
  const MAX_NODES = 30000;
  const MAX_DEPTH = 5;
  const seenRoots = new Set();
  const ALERT_SEL = '[role=alert],[role=status],[aria-live],.alert,.error,.errors,.success,.notice,.invalid-feedback,.form-error,.toast';

  const scanRoot = (root, depth) => {
    if (!root || depth > MAX_DEPTH || visited >= MAX_NODES || seenRoots.has(root)) return;
    seenRoots.add(root);
    const doc = root.nodeType === 9 ? root : (root.ownerDocument || document);
    const start = root.nodeType === 9 ? (root.body || root.documentElement) : root;
    if (!start) return;
    const walker = doc.createTreeWalker(start, NodeFilter.SHOW_ELEMENT);
    for (let el = walker.currentNode; el && visited < MAX_NODES; el = walker.nextNode()) {
      visited += 1;
      if (el.nodeType !== 1) continue;
      if (el.matches && el.matches(SEL) && visible(el)) {
        total += 1;
        if (items.length < maxItems) {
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
      }
      if (headings.length < 8 && (el.tagName === 'H1' || el.tagName === 'H2' || el.tagName === 'H3') && legible(el)) {
        const ht = clean(el.innerText).slice(0, 100);
        if (ht) headings.push(ht);
      }
      if (alertsSet.size < 5 && el.matches && el.matches(ALERT_SEL) && legible(el)) {
        const at = clean(el.innerText).slice(0, 160);
        if (at) alertsSet.add(at);
      }
      if (el.getAttribute && el.getAttribute('aria-invalid') === 'true' && visible(el)) {
        invalid += 1;
      }
      if (el.shadowRoot && visible(el)) {
        scanRoot(el.shadowRoot, depth + 1);
      }
      if (el.tagName === 'IFRAME' && visible(el)) {
        try {
          const fdoc = el.contentDocument;
          if (fdoc && fdoc.documentElement) scanRoot(fdoc, depth + 1);
        } catch (_e) {}
      }
    }
  };
  scanRoot(document, 0);
  return {items, els, headings, total, alerts: Array.from(alertsSet).slice(0, 5), invalid};
}
"""

FINGERPRINT_JS = r"""
(el) => {
  if (!el || !el.isConnected) return null;
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const win = (el.ownerDocument && el.ownerDocument.defaultView) || window;
  const r = el.getBoundingClientRect();
  const s = win.getComputedStyle(el);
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
  const rgb = (c) => {
    const m = String(c || '').match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(/[\s,\/]+/).filter(Boolean).map(Number);
    return {r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1};
  };
  const lines = [];
  let current = null;
  let line = '';
  let dropped = 0;
  let seen = 0;
  const seenRoots = new Set();
  const MAX_DEPTH = 5;

  const flush = () => {
    if (line.trim()) lines.push(line.trim());
    line = '';
    current = null;
  };

  const readRoot = (root, doc, win, scopeEl, depth) => {
    if (!root || depth > MAX_DEPTH || seen >= 20000 || seenRoots.has(root)) return;
    seenRoots.add(root);
    const docEl = doc.documentElement;
    const W = Math.max((docEl && docEl.scrollWidth) || 0, win.innerWidth || 0);
    const H = Math.max((docEl && docEl.scrollHeight) || 0, win.innerHeight || 0);
    const parentEl = (el) => el.parentElement || (el.getRootNode && el.getRootNode().host) || null;
    const backdrop = (el) => {
      for (let e = el; e; e = parentEl(e)) {
        if (e.nodeType !== 1 || e.ownerDocument !== doc) continue;
        const s = win.getComputedStyle(e);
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
      const s = win.getComputedStyle(el);
      if (el.getAttribute('aria-hidden') === 'true' || el.hidden) out = true;
      else if (s.display === 'none' || s.visibility === 'hidden' || Number(s.opacity) < 0.05) out = true;
      else if (el.checkVisibility && !el.checkVisibility({opacityProperty: true, visibilityProperty: true})) out = true;
      else if (s.display !== 'contents') {
        const r = el.getBoundingClientRect();
        const x = r.left + (win.scrollX || 0);
        const y = r.top + (win.scrollY || 0);
        if (r.width < 2 || r.height < 2) out = true;
        else if (x + r.width <= 0 || y + r.height <= 0 || x >= W || y >= H) out = true;
      }
      if (!out && el !== scopeEl) {
        const p = parentEl(el);
        if (p && p.ownerDocument === doc) out = structural(p);
      }
      shut.set(el, out);
      return out;
    };
    const faint = new Map();
    const unreadable = (el) => {
      if (faint.has(el)) return faint.get(el);
      let out = structural(el);
      if (!out) {
        const s = win.getComputedStyle(el);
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
      let found = scopeEl;
      for (let e = el; e && e !== scopeEl; e = parentEl(e)) {
        if (e.nodeType !== 1 || e.ownerDocument !== doc) break;
        const d = win.getComputedStyle(e).display;
        if (!d.startsWith('inline') && d !== 'contents') { found = e; break; }
      }
      blocks.set(el, found);
      return found;
    };

    const walkNode = (node) => {
      if (!node || seen >= 20000) return;
      if (node.nodeType === 3) {
        seen += 1;
        const t = (node.nodeValue || '').replace(/\s+/g, ' ');
        if (!t.trim()) return;
        const el = node.parentElement || (node.parentNode && node.parentNode.host) || null;
        if (!el || SKIP.has(el.tagName)) return;
        if (unreadable(el)) { dropped += t.trim().length; return; }
        const b = blockOf(el);
        if (b !== current) {
          if (line.trim()) lines.push(line.trim());
          line = '';
          current = b;
        }
        line += t;
        return;
      }
      if (node.nodeType === 1) {
        if (SKIP.has(node.tagName)) return;
        if (node.tagName === 'SLOT' && node.assignedNodes && node.assignedNodes({flatten: true}).length) {
          return;
        }
        if (node.shadowRoot && !structural(node)) {
          readRoot(node.shadowRoot, doc, win, node, depth + 1);
        }
        if (node.tagName === 'IFRAME') {
          if (!structural(node)) {
            try {
              const fdoc = node.contentDocument;
              if (fdoc && (fdoc.body || fdoc.documentElement)) {
                const fpick = fdoc.querySelector('main, article, [role=main]') || fdoc.body || fdoc.documentElement;
                flush();
                readRoot(fpick, fdoc, fdoc.defaultView || win, fpick, depth + 1);
                flush();
              }
            } catch (_e) {}
          }
          return;
        }
      }
      for (let child = node.firstChild; child && seen < 20000; child = child.nextSibling) {
        walkNode(child);
      }
    };

    walkNode(root);
  };

  readRoot(pick, document, window, pick, 0);
  flush();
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

ELEMENT_AT_POINT_JS = r"""
([x, y]) => {
  let el = document.elementFromPoint(x, y);
  while (el && el.shadowRoot && el.shadowRoot.elementFromPoint) {
    const inner = el.shadowRoot.elementFromPoint(x, y);
    if (!inner || inner === el) break;
    el = inner;
  }
  if (!el) return null;
  return {tag: el.tagName.toLowerCase(), type: (el.type || '').toLowerCase()};
}
"""

SOM_BOXES_JS = r"""
(fullPage) => {
  const SEL = 'a[href],button,input:not([type=hidden]),select,textarea,summary,' +
    '[role=button],[role=link],[role=checkbox],[role=radio],[role=tab],[role=menuitem],' +
    '[role=option],[role=combobox],[role=textbox],[role=switch],[contenteditable=""],[contenteditable=true],' +
    '[tabindex]:not([tabindex="-1"])';
  const vw = window.innerWidth || document.documentElement.clientWidth || 1280;
  const vh = window.innerHeight || document.documentElement.clientHeight || 720;
  const docEl = document.documentElement || document.body;
  const sw = Math.max((docEl && docEl.scrollWidth) || 0, vw);
  const sh = Math.max((docEl && docEl.scrollHeight) || 0, vh);
  const sx = window.scrollX || 0;
  const sy = window.scrollY || 0;
  const boxes = [];
  const MAX_BOXES = 60;
  const MAX_NODES = 20000;
  const MAX_DEPTH = 5;
  let visited = 0;
  const seenRoots = new Set();

  const isVisible = (el, win) => {
    const s = win.getComputedStyle(el);
    if (s.visibility === 'hidden' || s.display === 'none' || Number(s.opacity) < 0.05) return false;
    if (el.closest && el.closest('[aria-hidden=true]')) return false;
    return true;
  };

  const scan = (root, ox, oy, depth) => {
    if (!root || depth > MAX_DEPTH || visited >= MAX_NODES || boxes.length >= MAX_BOXES || seenRoots.has(root)) return;
    seenRoots.add(root);
    const doc = root.nodeType === 9 ? root : (root.ownerDocument || document);
    const win = doc.defaultView || window;
    const start = root.nodeType === 9 ? (root.body || root.documentElement) : root;
    if (!start) return;
    const walker = doc.createTreeWalker(start, NodeFilter.SHOW_ELEMENT);
    for (let el = walker.currentNode; el && visited < MAX_NODES && boxes.length < MAX_BOXES; el = walker.nextNode()) {
      visited += 1;
      if (el.nodeType !== 1) continue;
      if (el.matches && el.matches(SEL) && isVisible(el, win)) {
        const r = el.getBoundingClientRect();
        if (r.width >= 4 && r.height >= 4) {
          const x = Math.round(r.left + ox + (fullPage ? sx : 0));
          const y = Math.round(r.top + oy + (fullPage ? sy : 0));
          const w = Math.round(r.width);
          const h = Math.round(r.height);
          const maxW = fullPage ? sw : vw;
          const maxH = fullPage ? sh : vh;
          if (x + w > 0 && y + h > 0 && x < maxW && y < maxH) {
            boxes.push({
              id: boxes.length + 1,
              x: Math.max(0, x),
              y: Math.max(0, y),
              w,
              h,
              tag: el.tagName.toLowerCase(),
            });
          }
        }
      }
      if (el.shadowRoot && isVisible(el, win)) {
        scan(el.shadowRoot, ox, oy, depth + 1);
      }
      if (el.tagName === 'IFRAME' && isVisible(el, win)) {
        try {
          const fdoc = el.contentDocument;
          if (fdoc && fdoc.documentElement) {
            const fr = el.getBoundingClientRect();
            scan(fdoc, ox + fr.left, oy + fr.top, depth + 1);
          }
        } catch (_e) {}
      }
    }
  };
  scan(document, 0, 0, 0);
  return {vw, vh, sw, sh, boxes};
}
"""
