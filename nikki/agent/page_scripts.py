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
    .filter(visible).map((h) => clean(h.innerText).slice(0, 100)).filter(Boolean).slice(0, 8);
  const ALERT_SEL = '[role=alert],[role=status],[aria-live],.alert,.error,.errors,.success,.notice,.invalid-feedback,.form-error,.toast';
  const alerts = Array.from(document.querySelectorAll(ALERT_SEL))
    .filter(visible).map((a) => clean(a.innerText).slice(0, 160)).filter(Boolean);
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
  if (!pick) return {text: '', headings: []};
  const text = (pick.innerText || '').replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
  return {text: text.slice(0, maxChars), truncated: text.length > maxChars};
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
