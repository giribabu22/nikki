//! Clean-room browser understanding and accessibility helpers for Nikki.
//!
//! Provides exact browser process allowlisting, sensitive-tab title detection,
//! deterministic tab-query scoring with active-tab tiebreaking, and bounded
//! Chromium/Electron accessibility wake via `WM_GETOBJECT`.

use serde::{Deserialize, Serialize};
use thiserror::Error;

/// Default timeout (in milliseconds) for bounded `WM_GETOBJECT` wake messages.
pub const DEFAULT_WAKE_TIMEOUT_MS: u32 = 40;

/// Exact allowlist of recognized desktop browser executable stems (lowercase, without `.exe`).
pub const BROWSER_PROCESS_STEMS: &[&str] = &[
    "chrome",
    "msedge",
    "brave",
    "firefox",
    "opera",
    "vivaldi",
    "arc",
    "chromium",
    "waterfox",
    "librewolf",
    "zen",
    "dia",
    "helium",
];

const PRIVATE_PHRASES: &[&str] = &[
    "inprivate",
    "incognito",
    "private browsing",
    "private window",
    "tor browser",
    "(private)",
    "[private]",
    "- private",
    "\u{2014} private",
    "\u{2013} private",
    "private - brave",
    "private - opera",
    // Localized private-browsing phrases
    "privado",
    "incógnito",
    "privée",
    "navigation privée",
    "inkognito",
    "privates fenster",
    "privater modus",
    "privatmodus",
    "anônima",
    "privada",
    "privata",
    "privé",
    "инкогнито",
    "приватн",
    "シークレット",
    "プライベート",
    "无痕",
    "隐私",
    "시크릿",
    "사생활",
    "خاص",
    "تصفح متخفي",
    "गुप्त",
    "निजी",
];

const PASSWORD_MANAGER_PHRASES: &[&str] = &[
    "1password",
    "bitwarden",
    "keepass",
    "keepassxc",
    "lastpass",
    "dashlane",
    "enpass",
    "nordpass",
    "roboform",
    "proton pass",
    "protonpass",
    "keeper vault",
    "keeper security",
    "password manager",
    "saved passwords",
    "credential manager",
    "unlock vault",
];

const AUTH_AND_SECRET_PHRASES: &[&str] = &[
    "password",
    "passwd",
    "passkey",
    "sign in",
    "sign-in",
    "log in",
    "log-in",
    "login",
    "two-factor",
    "two factor",
    "one-time password",
    "one-time code",
    "one time code",
    "verification code",
    "security code",
    "authenticator",
    "oauth",
    "single sign-on",
    "re-auth",
    "reauthenticate",
];

const BANKING_AND_PAYMENT_PHRASES: &[&str] = &[
    "online banking",
    "internet banking",
    "netbanking",
    "mobile banking",
    "banking",
    "bank account",
    "bank login",
    "wire transfer",
    "credit card",
    "debit card",
    "card number",
    "routing number",
    "account statement",
    "payment method",
    "billing info",
    "checkout",
    "paypal",
    "venmo",
    "zelle",
    "cash app",
    "coinbase",
    "binance",
    "brokerage",
    "tax return",
    "irs.gov",
];

/// Whole-word sensitive tokens to avoid false positives such as "shipping",
/// "spinner", "opinion", "hotpot", or "Private Repo".
const SENSITIVE_WHOLE_WORDS: &[&str] = &[
    "2fa",
    "mfa",
    "otp",
    "totp",
    "sso",
    "pin",
    "cvv",
    "cvc",
    "ssn",
    "pwd",
    "iban",
    "aadhaar",
    "privat",
];

/// Errors returned by browser understanding and accessibility operations.
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum BrowserError {
    #[error("not_supported:{0}")]
    NotSupported(&'static str),
    #[error("invalid_hwnd:Invalid window handle: {0}")]
    InvalidHwnd(isize),
    #[error("timeout:Browser accessibility wake timed out after {0}ms")]
    Timeout(u64),
    #[error("win32_error:{0}")]
    Win32(String),
}

/// Normalized metadata describing a single browser tab.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct BrowserTab {
    #[serde(default)]
    pub index: usize,
    pub title: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub url: Option<String>,
    #[serde(default)]
    pub is_active: bool,
    #[serde(default)]
    pub is_pinned: bool,
    #[serde(default)]
    pub is_audible: bool,
    #[serde(default)]
    pub window_hwnd: isize,
    #[serde(default)]
    pub process_name: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pid: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub rect: Option<[i32; 4]>,
}

/// Extracts the normalized executable stem (lowercase basename without a single
/// trailing `.exe` suffix).
pub fn process_stem(name: &str) -> String {
    let trimmed = name.trim();
    let basename = trimmed
        .rsplit(['\\', '/'])
        .next()
        .unwrap_or(trimmed)
        .trim();
    let lower = basename.to_ascii_lowercase();
    lower
        .strip_suffix(".exe")
        .unwrap_or(&lower)
        .trim()
        .to_string()
}

/// Returns `true` iff `name` matches an exact allowlisted browser process stem.
///
/// Rejects substring false positives such as `obsidian.exe`, `mychrome.exe`,
/// `chrome-helper.exe`, or `chrome.exe.bak`.
pub fn is_browser_process_exact(name: &str) -> bool {
    let stem = process_stem(name);
    BROWSER_PROCESS_STEMS.contains(&stem.as_str())
}

/// Returns `true` if `title` looks like a private/incognito tab, password
/// manager, authentication/2FA flow, or banking/payment page.
pub fn is_sensitive_tab_title(title: &str) -> bool {
    let low = title.trim().to_lowercase();
    if low.is_empty() {
        return false;
    }

    if PRIVATE_PHRASES.iter().any(|p| low.contains(p))
        || PASSWORD_MANAGER_PHRASES.iter().any(|p| low.contains(p))
        || AUTH_AND_SECRET_PHRASES.iter().any(|p| low.contains(p))
        || BANKING_AND_PAYMENT_PHRASES.iter().any(|p| low.contains(p))
    {
        return true;
    }

    low.split(|c: char| !c.is_alphanumeric())
        .filter(|w| !w.is_empty())
        .any(|word| SENSITIVE_WHOLE_WORDS.contains(&word))
}

fn normalize_ws_lower(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    for part in input.split_whitespace() {
        if !out.is_empty() {
            out.push(' ');
        }
        out.push_str(&part.to_ascii_lowercase());
    }
    out
}

fn extract_host_lower(url: &str) -> String {
    let trimmed = url.trim().to_ascii_lowercase();
    if trimmed.is_empty() {
        return String::new();
    }
    let after_scheme = match trimmed.split_once("://") {
        Some((_, rest)) => rest,
        None => trimmed.as_str(),
    };
    let authority = after_scheme
        .split(['/', '?', '#'])
        .next()
        .unwrap_or(after_scheme);
    let host_port = match authority.rsplit_once('@') {
        Some((_, hp)) => hp,
        None => authority,
    };
    if host_port.starts_with('[') {
        // IPv6 literal like [::1]:8080
        match host_port.split_once(']') {
            Some((addr, _)) => format!("{addr}]"),
            None => host_port.to_string(),
        }
    } else {
        host_port
            .split_once(':')
            .map(|(h, _)| h)
            .unwrap_or(host_port)
            .to_string()
    }
}

fn split_tokens(text: &str) -> Vec<&str> {
    let mut tokens: Vec<&str> = text
        .split(|c: char| !c.is_alphanumeric())
        .filter(|t| t.chars().count() >= 2)
        .collect();
    if tokens.is_empty() {
        tokens = text
            .split(|c: char| !c.is_alphanumeric())
            .filter(|t| !t.is_empty())
            .collect();
    }
    tokens
}

/// Scores how well `tab` matches `query` using deterministic tiered ranking.
///
/// Scoring tiers (higher is better):
/// - Exact title match: `1000`
/// - Exact domain/host match: `950`
/// - Exact URL match: `920`
/// - Title prefix match: `880`
/// - Title suffix match: `840`
/// - Domain/host prefix match: `820`
/// - Title substring match: `740`
/// - Domain/host substring match: `700`
/// - URL substring match: `640`
/// - All query tokens in title: `600`
/// - All query tokens across title + URL: `540`
/// - Partial token overlap: `200..440` (weighted toward title matches)
///
/// Active tabs receive a small `+5` tiebreaker bonus that never overrides a
/// stronger match tier. Returns `None` for empty/1-char queries or non-matches.
pub fn score_browser_tab_match(tab: &BrowserTab, query: &str) -> Option<i32> {
    let q = normalize_ws_lower(query);
    if q.chars().count() < 2 {
        return None;
    }

    let title = normalize_ws_lower(&tab.title);
    let url = tab.url.as_deref().map(normalize_ws_lower).unwrap_or_default();
    let host = extract_host_lower(&url);
    let host_no_www = host.strip_prefix("www.").unwrap_or(&host);

    let base: Option<i32> = if !title.is_empty() && title == q {
        Some(1000)
    } else if !host.is_empty() && (host == q || host_no_www == q) {
        Some(950)
    } else if !url.is_empty() && url == q {
        Some(920)
    } else if !title.is_empty() && title.starts_with(&q) {
        Some(880)
    } else if !title.is_empty() && title.ends_with(&q) {
        Some(840)
    } else if !host_no_www.is_empty() && host_no_www.starts_with(&q) {
        Some(820)
    } else if !title.is_empty() && title.contains(&q) {
        Some(740)
    } else if !host.is_empty() && host.contains(&q) {
        Some(700)
    } else if !url.is_empty() && url.contains(&q) {
        Some(640)
    } else {
        let tokens = split_tokens(&q);
        if tokens.is_empty() {
            None
        } else if !title.is_empty() && tokens.iter().all(|t| title.contains(t)) {
            Some(600)
        } else if (!title.is_empty() || !url.is_empty())
            && tokens.iter().all(|t| title.contains(t) || url.contains(t))
        {
            Some(540)
        } else {
            let title_hits = tokens.iter().filter(|t| title.contains(**t)).count() as i32;
            let url_only_hits = tokens
                .iter()
                .filter(|t| !title.contains(**t) && url.contains(**t))
                .count() as i32;
            let total_hits = title_hits + url_only_hits;
            if total_hits == 0 {
                None
            } else {
                let total = tokens.len() as i32;
                let bonus = (title_hits * 240 + url_only_hits * 120) / total;
                Some(200 + bonus)
            }
        }
    };

    base.map(|score| if tab.is_active { score + 5 } else { score })
}

/// Wakes Chromium/Electron renderer accessibility on `hwnd` by sending a
/// bounded `WM_GETOBJECT` (`OBJID_CLIENT`) message with `SMTO_ABORTIFHUNG`.
///
/// Returns `Ok(true)` if the target responded with a non-zero accessibility
/// object handle, `Ok(false)` if the message succeeded with a zero result, or
/// an error on invalid handle, timeout, or unsupported platform.
#[cfg(windows)]
pub fn wake_chromium_accessibility(hwnd: isize) -> Result<bool, BrowserError> {
    wake_chromium_accessibility_with_timeout(hwnd, DEFAULT_WAKE_TIMEOUT_MS)
}

/// Same as [`wake_chromium_accessibility`], with an explicit timeout in milliseconds.
#[cfg(windows)]
pub fn wake_chromium_accessibility_with_timeout(
    hwnd: isize,
    timeout_ms: u32,
) -> Result<bool, BrowserError> {
    use windows::Win32::Foundation::{ERROR_TIMEOUT, GetLastError, HWND, LPARAM, WPARAM};
    use windows::Win32::UI::WindowsAndMessaging::{
        IsWindow, OBJID_CLIENT, SMTO_ABORTIFHUNG, SendMessageTimeoutW, WM_GETOBJECT,
    };

    if hwnd == 0 {
        return Err(BrowserError::InvalidHwnd(hwnd));
    }

    let handle = HWND(hwnd as *mut core::ffi::c_void);
    if !unsafe { IsWindow(handle) }.as_bool() {
        return Err(BrowserError::InvalidHwnd(hwnd));
    }

    let mut result: usize = 0;
    let sent = unsafe {
        SendMessageTimeoutW(
            handle,
            WM_GETOBJECT,
            WPARAM(0),
            LPARAM(OBJID_CLIENT.0 as isize),
            SMTO_ABORTIFHUNG,
            timeout_ms,
            Some(&mut result),
        )
    };

    if sent.0 == 0 {
        let err = unsafe { GetLastError() };
        if err == ERROR_TIMEOUT {
            return Err(BrowserError::Timeout(timeout_ms as u64));
        }
        return Err(BrowserError::Win32(format!(
            "SendMessageTimeoutW(WM_GETOBJECT) failed with Win32 error {}",
            err.0
        )));
    }

    Ok(result != 0)
}

/// Non-Windows stub returning [`BrowserError::NotSupported`].
#[cfg(not(windows))]
pub fn wake_chromium_accessibility(_hwnd: isize) -> Result<bool, BrowserError> {
    Err(BrowserError::NotSupported(
        "Chromium accessibility wake requires Windows",
    ))
}

/// Non-Windows stub returning [`BrowserError::NotSupported`].
#[cfg(not(windows))]
pub fn wake_chromium_accessibility_with_timeout(
    _hwnd: isize,
    _timeout_ms: u32,
) -> Result<bool, BrowserError> {
    Err(BrowserError::NotSupported(
        "Chromium accessibility wake requires Windows",
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tab(title: &str, url: Option<&str>, is_active: bool) -> BrowserTab {
        BrowserTab {
            index: 0,
            title: title.to_string(),
            url: url.map(str::to_string),
            is_active,
            is_pinned: false,
            is_audible: false,
            window_hwnd: 42,
            process_name: "chrome.exe".to_string(),
            pid: Some(1234),
            rect: Some([0, 0, 200, 32]),
        }
    }

    #[test]
    fn browser_stem_allowlist_accepts_known_browsers() {
        for stem in BROWSER_PROCESS_STEMS {
            assert!(is_browser_process_exact(stem), "should accept stem {stem}");
            let exe = format!("{stem}.exe");
            assert!(is_browser_process_exact(&exe), "should accept {exe}");
            let upper = format!("{}.EXE", stem.to_ascii_uppercase());
            assert!(is_browser_process_exact(&upper), "should accept {upper}");
            let path = format!(r"C:\Program Files\Browser\{stem}.exe");
            assert!(is_browser_process_exact(&path), "should accept path {path}");
        }
        assert!(is_browser_process_exact("  msedge.exe  "));
    }

    #[test]
    fn browser_stem_allowlist_rejects_substrings_and_non_browsers() {
        let rejected = [
            "",
            "   ",
            "obsidian.exe",
            "mychrome.exe",
            "chrome-helper.exe",
            "chrome_proxy.exe",
            "chrome.exe.bak",
            "msedgewebview2.exe",
            "brave-update.exe",
            "firefox_installer.exe",
            "arc_helper.exe",
            "operagx_setup.exe",
            "notepad.exe",
            "code.exe",
            "electron.exe",
            "explorer.exe",
            r"C:\Apps\mychrome.exe",
            "notchromium",
            "zenith.exe",
            "diamond.exe",
            "helium-helper.exe",
        ];
        for name in rejected {
            assert!(
                !is_browser_process_exact(name),
                "should reject non-browser process {name:?}"
            );
        }
    }

    #[test]
    fn sensitive_tab_title_filters_private_auth_banking_and_passwords() {
        let sensitive = [
            "New Tab - InPrivate",
            "Search (Incognito)",
            "Private Browsing - Firefox",
            "Private Window",
            "Tor Browser",
            "Mail - Brave (Private)",
            "1Password Vault",
            "Bitwarden Web Vault",
            "KeePassXC Database",
            "LastPass - All Items",
            "Saved Passwords - Chrome",
            "Reset Password - Example",
            "Sign in to GitHub",
            "Google Log In",
            "Two-Factor Authentication",
            "Enter 2FA code",
            "Verify MFA",
            "Your OTP code",
            "Verification Code Required",
            "Online Banking - Account Summary",
            "NetBanking Portal",
            "Wire Transfer Confirmation",
            "Credit Card Payment Method",
            "Checkout - Order Review",
            "PayPal: Summary",
            "Coinbase Portfolio",
            "Enter PIN to unlock",
            "CVV security check",
        ];
        for title in sensitive {
            assert!(
                is_sensitive_tab_title(title),
                "expected sensitive title to be filtered: {title:?}"
            );
        }
    }

    #[test]
    fn sensitive_tab_title_allows_benign_titles() {
        let benign = [
            "",
            "   ",
            "GitHub - rust-lang/rust",
            "MDN Web Docs",
            "Shipping Tracker - Order #42",
            "CSS Spinner Examples",
            "Opinion: Local-first Software",
            "Hotpot Recipe Guide",
            "Wikipedia - River Bank",
            "YouTube - Rust Async Deep Dive",
            "Calendar - Team Standup",
            "Author Bio Page",
            "Assignment Submission Guidelines",
            "Vector Graphics Tutorial",
        ];
        for title in benign {
            assert!(
                !is_sensitive_tab_title(title),
                "benign title falsely flagged as sensitive: {title:?}"
            );
        }
    }

    #[test]
    fn sensitive_tab_title_blocks_localized_private_titles() {
        let localized_private = [
            "Nueva pestaña - Privado",
            "Búsqueda - INCÓGNITO",
            "Navigation privée - Firefox",
            "Nouvel onglet (Privée)",
            "Neuer Tab - Privat",
            "Privates Fenster - Firefox",
            "Suche - Inkognito",
            "Nova guia - Anônima",
            "Navegação privada",
            "Nuova scheda - Privata",
            "Nieuw tabblad - Privé",
            "Новая вкладка — ИНКОГНИТО",
            "Приватное окно",
            "シークレット タブ",
            "プライベートブラウジング",
            "无痕浏览",
            "隐私窗口",
            "시크릿 모드",
            "사생활 보호 모드",
            "تصفح متخفي",
            "تبويب خاص",
            "गुप्त विंडो",
            "निजी ब्राउज़िंग",
            "InPrivate - Microsoft Edge",
        ];
        for title in localized_private {
            assert!(
                is_sensitive_tab_title(title),
                "expected localized private title to be blocked: {title:?}"
            );
        }

        let benign_multilingual = [
            "Private Repo - GitHub",
            "Privatization News - Article",
            "Privacy Policy - MDN",
            "Noticias de tecnología en español",
            "Documentation française - Rust",
            "Deutsche Nachrichten heute",
            "日本語ドキュメント",
            "中文技术博客",
            "한국어 뉴스",
            "الأخبار اليومية",
            "हिंदी समाचार",
        ];
        for title in benign_multilingual {
            assert!(
                !is_sensitive_tab_title(title),
                "ordinary title falsely blocked as private: {title:?}"
            );
        }
    }

    #[test]
    fn score_browser_tab_match_orders_tiers_deterministically() {
        let exact = tab("Docs", Some("https://example.com/a"), false);
        let host_exact = tab("Overview", Some("https://docs/start"), false);
        let prefix = tab("Docs - Settings", Some("https://example.com/b"), false);
        let suffix = tab("API Docs", Some("https://example.com/c"), false);
        let host_prefix = tab("Home Page", Some("https://docs.example.org/"), false);
        let substr = tab("Read the Docs Today", Some("https://example.com/d"), false);
        let host_substr = tab("Portal", Some("https://my-docs.example.org/"), false);
        let url_only = tab("Reference", Some("https://example.com/docs/intro"), false);
        let unrelated = tab("Weather Forecast", Some("https://weather.example/"), false);

        let s_exact = score_browser_tab_match(&exact, "docs").unwrap();
        let s_host_exact = score_browser_tab_match(&host_exact, "docs").unwrap();
        let s_prefix = score_browser_tab_match(&prefix, "docs").unwrap();
        let s_suffix = score_browser_tab_match(&suffix, "docs").unwrap();
        let s_host_prefix = score_browser_tab_match(&host_prefix, "docs").unwrap();
        let s_substr = score_browser_tab_match(&substr, "docs").unwrap();
        let s_host_substr = score_browser_tab_match(&host_substr, "docs").unwrap();
        let s_url_only = score_browser_tab_match(&url_only, "docs").unwrap();

        assert!(s_exact > s_host_exact);
        assert!(s_host_exact > s_prefix);
        assert!(s_prefix > s_suffix);
        assert!(s_suffix > s_host_prefix);
        assert!(s_host_prefix > s_substr);
        assert!(s_substr > s_host_substr);
        assert!(s_host_substr > s_url_only);
        assert_eq!(score_browser_tab_match(&unrelated, "docs"), None);
    }

    #[test]
    fn score_browser_tab_match_supports_case_insensitive_domain_and_tokens() {
        let gh_repo = tab(
            "rust-lang/rust: Empowering everyone",
            Some("https://www.GitHub.com/rust-lang/rust"),
            false,
        );
        let notes = tab("Notes about github.com", Some("https://notes.local/1"), false);
        let partial = tab("Rust Conference", Some("https://conf.example/"), false);

        let s_domain = score_browser_tab_match(&gh_repo, "GITHUB.COM").unwrap();
        let s_title_substr = score_browser_tab_match(&notes, "github.com").unwrap();
        assert!(s_domain > s_title_substr);

        let s_all_title = score_browser_tab_match(&gh_repo, "rust empowering").unwrap();
        let s_all_combined = score_browser_tab_match(&gh_repo, "github empowering").unwrap();
        let s_partial = score_browser_tab_match(&partial, "rust empowering").unwrap();
        assert!(s_all_title > s_all_combined);
        assert!(s_all_combined > s_partial);

        assert_eq!(score_browser_tab_match(&gh_repo, ""), None);
        assert_eq!(score_browser_tab_match(&gh_repo, "   "), None);
        assert_eq!(score_browser_tab_match(&gh_repo, "r"), None);
        assert_eq!(score_browser_tab_match(&gh_repo, "zzz-nonexistent"), None);
    }

    #[test]
    fn score_browser_tab_match_uses_active_tab_as_tiebreaker_only() {
        let inactive_exact = tab("Docs", Some("https://a.example/"), false);
        let active_exact = tab("Docs", Some("https://b.example/"), true);
        let active_prefix = tab("Docs - Guide", Some("https://c.example/"), true);

        let s_inactive_exact = score_browser_tab_match(&inactive_exact, "docs").unwrap();
        let s_active_exact = score_browser_tab_match(&active_exact, "docs").unwrap();
        let s_active_prefix = score_browser_tab_match(&active_prefix, "docs").unwrap();

        assert_eq!(s_active_exact - s_inactive_exact, 5);
        assert!(s_inactive_exact > s_active_prefix);
    }

    #[test]
    fn browser_tab_serde_round_trip_and_defaults() {
        let original = BrowserTab {
            index: 3,
            title: "Rust Docs".to_string(),
            url: Some("https://doc.rust-lang.org/std/".to_string()),
            is_active: true,
            is_pinned: true,
            is_audible: false,
            window_hwnd: 0x1234,
            process_name: "msedge.exe".to_string(),
            pid: Some(9876),
            rect: Some([10, 20, 210, 52]),
        };

        let json = serde_json::to_string(&original).expect("serialize BrowserTab");
        let decoded: BrowserTab = serde_json::from_str(&json).expect("deserialize BrowserTab");
        assert_eq!(decoded, original);

        let minimal = r#"{"title":"Home"}"#;
        let parsed: BrowserTab = serde_json::from_str(minimal).expect("deserialize minimal");
        assert_eq!(parsed.title, "Home");
        assert_eq!(parsed.index, 0);
        assert_eq!(parsed.url, None);
        assert!(!parsed.is_active);
        assert!(!parsed.is_pinned);
        assert!(!parsed.is_audible);
        assert_eq!(parsed.window_hwnd, 0);
        assert_eq!(parsed.pid, None);
        assert_eq!(parsed.rect, None);
    }

    #[test]
    fn wake_chromium_accessibility_rejects_invalid_hwnd() {
        let err = wake_chromium_accessibility(0).unwrap_err();
        #[cfg(windows)]
        assert_eq!(err, BrowserError::InvalidHwnd(0));
        #[cfg(not(windows))]
        assert!(matches!(err, BrowserError::NotSupported(_)));
    }
}
