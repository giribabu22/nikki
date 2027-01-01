/* Pure URL stripping, host blocking, and password/2FA/banking/submit guards.
 * Works both as a browser content/worker script (globalThis.NikkiGuard) and
 * as a CommonJS module for Node.js unit testing.
 */
(function (root) {
  "use strict";

  const SENSITIVE_QUERY_KEYS = new Set([
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "auth",
    "authorization",
    "code",
    "oauth_token",
    "session",
    "sessionid",
    "sid",
    "key",
    "api_key",
    "apikey",
    "secret",
    "password",
    "passwd",
    "pwd",
    "otp",
    "pin",
    "sig",
    "signature",
    "jwt",
    "csrf",
    "xsrf",
  ]);

  const LOCAL_SUFFIXES = [
    ".localhost",
    ".local",
    ".internal",
    ".lan",
    ".home.arpa",
    ".intranet",
    ".corp",
  ];
  const LOCAL_HOSTS = new Set([
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
  ]);

  const SECRET_FIELD_RE =
    /\b(?:password|passwd|pwd|passcode|pin|cvv|cvc|security[\s_-]?code|card[\s_-]?number|credit[\s_-]?card|cc[\s_-]?(?:number|csc|exp)|otp|one[\s_-]?time[\s_-]?(?:password|code)|2fa|two[\s_-]?factor|authenticator|verification[\s_-]?code|routing[\s_-]?number|account[\s_-]?number|ssn|aadhaar|iban|secret|api[\s_-]?key|private[\s_-]?key)\b/i;

  const BANK_AUTH_RE =
    /\b(?:bank(?:ing)?|netbanking|chase|wells[\s-]?fargo|citibank|hdfc|icici|sbi|kotak|paypal|stripe|razorpay|sign[\s-]?in|log[\s-]?in|login|signin|two[\s-]?factor|2fa|mfa|authenticator|verification[\s-]?code|one[\s-]?time[\s-]?password|otp|password[\s-]?reset|checkout|credit[\s-]?card|oauth|authorize)\b/i;

  const SENSITIVE_PATH_RE =
    /(?:^|\/)(?:login|signin|sign-in|logout|auth|oauth|2fa|mfa|verify|otp|password|reset-password|checkout|payment|billing|banking|transfer|wallet)(?:\/|$|\?)/i;

  const SUBMIT_VERB_RE =
    /\b(?:submit|pay|buy|purchase|checkout|place[\s-]?order|send|transfer|wire|delete|remove|erase|confirm|post|publish|approve|authorize|sign[\s-]?out)\b/i;

  const SECRET_AUTOCOMPLETE_RE =
    /\b(?:current-password|new-password|one-time-code|cc-number|cc-csc|cc-exp|cc-name)\b/i;

  function isPrivateIpv4(host) {
    const m = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(host);
    if (!m) return false;
    const nums = m.slice(1).map((n) => Number(n));
    if (nums.some((n) => n < 0 || n > 255)) return false;
    const [a, b] = nums;
    if (a === 0 || a === 10 || a === 127) return true;
    if (a === 169 && b === 254) return true;
    if (a === 172 && b >= 16 && b <= 31) return true;
    if (a === 192 && b === 168) return true;
    if (a === 100 && b >= 64 && b <= 127) return true;
    return a >= 224;
  }

  function isPrivateHost(hostname) {
    const host = String(hostname || "").trim().toLowerCase().replace(/\.$/, "");
    if (!host) return true;
    if (LOCAL_HOSTS.has(host)) return true;
    if (LOCAL_SUFFIXES.some((suffix) => host.endsWith(suffix))) return true;
    if (host.startsWith("[") && host.endsWith("]")) {
      const inner = host.slice(1, -1).toLowerCase();
      if (inner === "::1" || inner === "::" || inner.startsWith("fe80:") || inner.startsWith("fc") || inner.startsWith("fd")) {
        return true;
      }
      const mapped = /^::ffff:(\d{1,3}(?:\.\d{1,3}){3})$/.exec(inner);
      if (mapped) return isPrivateIpv4(mapped[1]);
      const mappedHex = /^::ffff:([0-9a-f]{1,4}):([0-9a-f]{1,4})$/.exec(inner);
      if (mappedHex) {
        const hi = parseInt(mappedHex[1], 16);
        const lo = parseInt(mappedHex[2], 16);
        return isPrivateIpv4(`${(hi >> 8) & 255}.${hi & 255}.${(lo >> 8) & 255}.${lo & 255}`);
      }
      if (inner.startsWith("::ffff:")) return true;
    }
    return isPrivateIpv4(host);
  }

  /** Strips userinfo, URL fragments, and sensitive query parameters. */
  function stripUrl(rawUrl) {
    const raw = String(rawUrl || "").trim();
    if (!raw) return "";
    let parsed;
    try {
      parsed = new URL(raw);
    } catch (_err) {
      return "";
    }
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return `${parsed.protocol}//[blocked]`;
    }
    parsed.username = "";
    parsed.password = "";
    parsed.hash = "";
    const keys = Array.from(parsed.searchParams.keys());
    for (const key of keys) {
      const low = key.toLowerCase();
      if (SENSITIVE_QUERY_KEYS.has(low) || low.includes("token") || low.includes("secret") || low.includes("key")) {
        parsed.searchParams.set(key, "[redacted]");
      }
    }
    return parsed.toString();
  }

  function isBlockedUrl(rawUrl) {
    const raw = String(rawUrl || "").trim();
    if (!raw) return { blocked: true, reason: "empty_url" };
    let parsed;
    try {
      parsed = new URL(raw);
    } catch (_err) {
      return { blocked: true, reason: "invalid_url" };
    }
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return { blocked: true, reason: "blocked_scheme" };
    }
    if (isPrivateHost(parsed.hostname)) {
      return { blocked: true, reason: "private_host" };
    }
    return { blocked: false, reason: "" };
  }

  function isBlockedPage(rawUrl, title, hasPasswordInput) {
    const urlCheck = isBlockedUrl(rawUrl);
    if (urlCheck.blocked) return urlCheck;
    let parsed;
    try {
      parsed = new URL(rawUrl);
    } catch (_err) {
      return { blocked: true, reason: "invalid_url" };
    }
    if (SENSITIVE_PATH_RE.test(parsed.pathname || "")) {
      return { blocked: true, reason: "auth_or_banking_path" };
    }
    if (BANK_AUTH_RE.test(parsed.hostname || "") || BANK_AUTH_RE.test(String(title || ""))) {
      return { blocked: true, reason: "auth_or_banking_page" };
    }
    if (hasPasswordInput) {
      return { blocked: true, reason: "password_form_present" };
    }
    return { blocked: false, reason: "" };
  }

  function isSecretField(meta) {
    if (!meta || typeof meta !== "object") return false;
    const type = String(meta.type || "").toLowerCase();
    if (type === "password" || type === "hidden") return true;
    const auto = String(meta.autocomplete || "");
    if (SECRET_AUTOCOMPLETE_RE.test(auto)) return true;
    const joined = [meta.name, meta.id, meta.label, meta.placeholder, meta.ariaLabel]
      .filter(Boolean)
      .join(" ");
    return SECRET_FIELD_RE.test(joined);
  }

  function isSubmitOrRisky(meta) {
    if (!meta || typeof meta !== "object") return { isSubmit: false, isRisky: false };
    const type = String(meta.type || "").toLowerCase();
    const role = String(meta.role || "").toLowerCase();
    const tag = String(meta.tag || "").toLowerCase();
    const label = [meta.name, meta.label, meta.ariaLabel, meta.value]
      .filter(Boolean)
      .join(" ");
    const isSubmit =
      type === "submit" ||
      (tag === "button" && !type && Boolean(meta.inForm)) ||
      (role === "btn" && /\bsubmit\b/i.test(label));
    const isRisky = isSubmit || SUBMIT_VERB_RE.test(label);
    return { isSubmit, isRisky };
  }

  const api = {
    stripUrl,
    isPrivateHost,
    isBlockedUrl,
    isBlockedPage,
    isSecretField,
    isSubmitOrRisky,
  };

  root.NikkiGuard = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this);
