//! Restricted application catalog (Start Menu `.lnk` + Registry App Paths +
//! registered Windows UWP/Store apps via `FOLDERID_AppsFolder` AUMIDs).
//!
//! Intentionally provides **no** unrestricted `ShellExecute`, URI (`://`, `ms-`,
//! `shell:`), PATH lookup, or incognito browser fallbacks.

use crate::error::DesktopError;
use serde::{Deserialize, Serialize};
use std::collections::HashSet;
use std::path::Path;
use std::sync::{Arc, RwLock};

/// Origin of a discovered [`InstalledApp`].
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum AppSource {
    StartMenuShortcut,
    RegistryAppPath,
    RegisteredApp,
}

/// A cataloged desktop application discovered from Start Menu or Registry App Paths.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct InstalledApp {
    pub name: String,
    pub launch_target: String,
    pub source: AppSource,
}

impl InstalledApp {
    /// Returns the discovered `.lnk` or `.exe` path so callers can validate targets
    /// and blocklists before calling [`AppCatalog::launch_entry`].
    pub fn launch_target(&self) -> &str {
        &self.launch_target
    }
}

/// Blocked URI schemes and shell pseudo-protocols rejected by [`is_safe_launch_target`].
const BLOCKED_URI_PREFIXES: &[&str] = &[
    "ms-",
    "shell:",
    "http:",
    "https:",
    "file:",
    "cmd:",
    "powershell:",
    "javascript:",
    "data:",
    "mailto:",
    "tel:",
];

/// Returns `true` only if `target` is an absolute local `.lnk` or `.exe` path
/// with no URI scheme, control characters, or parent-directory traversal (`..`).
pub fn is_safe_launch_target(target: &str) -> bool {
    let trimmed = target.trim();
    if trimmed.is_empty() || trimmed.len() > 520 {
        return false;
    }
    if trimmed.chars().any(|c| c.is_control()) {
        return false;
    }
    let lower = trimmed.to_ascii_lowercase();
    if lower.contains("://") {
        return false;
    }
    if BLOCKED_URI_PREFIXES.iter().any(|p| lower.starts_with(p)) {
        return false;
    }
    // Strip optional verbatim prefix for drive-letter validation.
    let stripped = lower.strip_prefix(r"\\?\").unwrap_or(&lower);
    let bytes = stripped.as_bytes();
    let is_windows_abs =
        bytes.len() >= 4 && bytes[0].is_ascii_alphabetic() && bytes[1] == b':' && (bytes[2] == b'\\' || bytes[2] == b'/');
    if !is_windows_abs {
        return false;
    }
    // Reject parent-directory traversal segments.
    if stripped.split(['\\', '/']).any(|seg| seg == "..") {
        return false;
    }
    // Reject quotes or trailing command-line arguments.
    if stripped.contains('"') || stripped.contains('\'') {
        return false;
    }
    stripped.ends_with(".lnk") || stripped.ends_with(".exe")
}

/// Returns `true` only if `aumid` is a strictly bounded AppUserModelId
/// (`PackageFamilyName!AppId`) with no URI scheme, paths, arguments, or control characters.
pub fn is_safe_aumid(aumid: &str) -> bool {
    let trimmed = aumid.trim();
    if trimmed.is_empty() || trimmed.len() > 256 {
        return false;
    }
    if trimmed.chars().any(|c| c.is_control() || c.is_whitespace()) {
        return false;
    }
    let lower = trimmed.to_ascii_lowercase();
    if lower.contains("://") || lower.contains("..") {
        return false;
    }
    if BLOCKED_URI_PREFIXES.iter().any(|p| lower.starts_with(p)) {
        return false;
    }
    let Some((family, app_id)) = trimmed.split_once('!') else {
        return false;
    };
    if family.is_empty() || app_id.is_empty() || app_id.contains('!') {
        return false;
    }
    let valid_part = |s: &str| {
        s.chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-'))
    };
    valid_part(family) && valid_part(app_id)
}

/// Validates `target` according to its catalog `source`.
pub fn is_safe_launch_target_for(source: AppSource, target: &str) -> bool {
    match source {
        AppSource::StartMenuShortcut | AppSource::RegistryAppPath => is_safe_launch_target(target),
        AppSource::RegisteredApp => is_safe_aumid(target),
    }
}

/// Normalizes a shortcut or executable stem into a display name.
pub fn normalize_app_name(raw: &str) -> String {
    let trimmed = raw.trim();
    let lower = trimmed.to_ascii_lowercase();
    let stripped = if lower.ends_with(".lnk") || lower.ends_with(".exe") {
        &trimmed[..trimmed.len() - 4]
    } else {
        trimmed
    };
    stripped.trim().to_string()
}

/// Filters unsafe targets, deduplicates case-insensitively by `name` (preferring
/// `StartMenuShortcut` over `RegistryAppPath`), and sorts alphabetically.
pub fn dedup_and_sort_apps(entries: Vec<InstalledApp>) -> Vec<InstalledApp> {
    let mut safe: Vec<InstalledApp> = entries
        .into_iter()
        .filter(|e| !e.name.trim().is_empty() && is_safe_launch_target_for(e.source, &e.launch_target))
        .collect();

    // Sort so StartMenuShortcut wins over RegistryAppPath on name collisions.
    safe.sort_by(|a, b| {
        a.name
            .to_ascii_lowercase()
            .cmp(&b.name.to_ascii_lowercase())
            .then_with(|| source_rank(a.source).cmp(&source_rank(b.source)))
            .then_with(|| a.launch_target.to_ascii_lowercase().cmp(&b.launch_target.to_ascii_lowercase()))
    });

    let mut seen = HashSet::new();
    safe.retain(|entry| seen.insert(entry.name.to_ascii_lowercase()));
    safe
}

const fn source_rank(source: AppSource) -> u8 {
    match source {
        AppSource::StartMenuShortcut => 0,
        AppSource::RegistryAppPath => 1,
        AppSource::RegisteredApp => 2,
    }
}

/// Scores how well `entry.name` matches `query` (higher is better; `None` means no match).
pub fn match_app_query(entry: &InstalledApp, query: &str) -> Option<u8> {
    let q = query.trim().to_ascii_lowercase();
    if q.is_empty() {
        return None;
    }
    let name = entry.name.to_ascii_lowercase();
    if name == q {
        Some(100)
    } else if name.starts_with(&q) {
        Some(80)
    } else if name
        .split(|c: char| !c.is_alphanumeric())
        .any(|word| word == q || word.starts_with(&q))
    {
        Some(60)
    } else if name.contains(&q) {
        Some(40)
    } else {
        None
    }
}

/// Thread-safe restricted catalog of Start Menu `.lnk` and Registry App Paths entries.
#[derive(Debug, Clone, Default)]
pub struct AppCatalog {
    entries: Arc<RwLock<Vec<InstalledApp>>>,
}

impl AppCatalog {
    /// Creates an empty catalog. Call [`Self::refresh`] to populate from Windows.
    pub fn new() -> Self {
        Self::default()
    }

    /// Creates a catalog pre-populated with validated entries (useful for unit tests).
    pub fn from_entries(entries: Vec<InstalledApp>) -> Self {
        Self {
            entries: Arc::new(RwLock::new(dedup_and_sort_apps(entries))),
        }
    }

    fn read_entries(&self) -> std::sync::RwLockReadGuard<'_, Vec<InstalledApp>> {
        self.entries.read().unwrap_or_else(|poison| poison.into_inner())
    }

    fn write_entries(&self) -> std::sync::RwLockWriteGuard<'_, Vec<InstalledApp>> {
        self.entries.write().unwrap_or_else(|poison| poison.into_inner())
    }

    /// Refreshes the catalog from Windows Start Menu `.lnk` files and Registry App Paths.
    pub fn refresh(&self) {
        let discovered = dedup_and_sort_apps(platform::discover_apps());
        *self.write_entries() = discovered;
    }

    /// Returns all currently cataloged applications.
    pub fn all(&self) -> Vec<InstalledApp> {
        self.read_entries().clone()
    }

    /// Returns the single best-matching application for `query`, if any.
    pub fn find(&self, query: &str) -> Option<InstalledApp> {
        let entries = self.read_entries();
        entries
            .iter()
            .filter_map(|entry| match_app_query(entry, query).map(|score| (score, entry)))
            .max_by(|(sa, ea), (sb, eb)| {
                sa.cmp(sb)
                    .then_with(|| eb.name.len().cmp(&ea.name.len()))
                    .then_with(|| eb.name.to_ascii_lowercase().cmp(&ea.name.to_ascii_lowercase()))
            })
            .map(|(_, entry)| entry.clone())
    }

    /// Searches cataloged entries (or lists all when `query` is `None`/empty), capped to `limit`.
    pub fn search(&self, query: Option<&str>, limit: usize) -> Vec<InstalledApp> {
        if limit == 0 {
            return Vec::new();
        }
        let entries = self.read_entries();
        match query.map(str::trim).filter(|q| !q.is_empty()) {
            None => entries.iter().take(limit).cloned().collect(),
            Some(q) => {
                let mut matches: Vec<(u8, &InstalledApp)> = entries
                    .iter()
                    .filter_map(|entry| match_app_query(entry, q).map(|score| (score, entry)))
                    .collect();
                matches.sort_by(|(sa, ea), (sb, eb)| {
                    sb.cmp(sa)
                        .then_with(|| ea.name.to_ascii_lowercase().cmp(&eb.name.to_ascii_lowercase()))
                });
                matches
                    .into_iter()
                    .take(limit)
                    .map(|(_, entry)| entry.clone())
                    .collect()
            }
        }
    }

    /// Launches a catalog entry **only** after verifying:
    /// 1. `entry.launch_target` passes [`is_safe_launch_target`].
    /// 2. The exact entry (`name`, `launch_target`, `source`) exists in this catalog.
    /// 3. The target path exists as a regular file on disk.
    ///
    /// Callers (e.g., `nikki-ctl`'s `native_actions.rs`) must inspect
    /// `entry.launch_target()` against `.lnk` parsers and blocklists *before*
    /// calling this method.
    pub fn launch_entry(&self, entry: &InstalledApp) -> Result<(), DesktopError> {
        if !is_safe_launch_target_for(entry.source, &entry.launch_target) {
            return Err(DesktopError::Blocked(
                "launch target failed safety validation".into(),
            ));
        }
        let exists_in_catalog = self.read_entries().iter().any(|item| {
            item.name.eq_ignore_ascii_case(&entry.name)
                && item.launch_target == entry.launch_target
                && item.source == entry.source
        });
        if !exists_in_catalog {
            return Err(DesktopError::NotFound(
                "entry is not present in the refreshed app catalog".into(),
            ));
        }
        if entry.source == AppSource::RegisteredApp {
            return platform::launch_registered_aumid(&entry.launch_target);
        }
        if !Path::new(&entry.launch_target).is_file() {
            return Err(DesktopError::NotFound(
                "cataloged launch target does not exist on disk".into(),
            ));
        }
        platform::launch_verified_file(&entry.launch_target)
    }
}

#[cfg(windows)]
mod platform {
    use super::{is_safe_aumid, is_safe_launch_target, normalize_app_name, AppSource, InstalledApp};
    use crate::error::DesktopError;
    use std::ffi::OsStr;
    use std::fs;
    use std::os::windows::ffi::OsStrExt;
    use std::path::{Path, PathBuf};
    use windows::core::{PCWSTR, PWSTR};
    use windows::Win32::Foundation::{HWND, RPC_E_CHANGED_MODE};
    use windows::Win32::System::Com::{
        CoCreateInstance, CoInitializeEx, CoTaskMemFree, CoUninitialize, CLSCTX_LOCAL_SERVER,
        COINIT_MULTITHREADED,
    };
    use windows::Win32::System::Registry::{
        RegCloseKey, RegEnumKeyExW, RegOpenKeyExW, RegQueryValueExW, HKEY, HKEY_CURRENT_USER,
        HKEY_LOCAL_MACHINE, KEY_READ, REG_EXPAND_SZ, REG_SZ,
    };
    use windows::Win32::UI::Shell::{
        ApplicationActivationManager, BHID_EnumItems, FOLDERID_AppsFolder,
        IApplicationActivationManager, IEnumShellItems, IShellItem, SHGetKnownFolderItem,
        ShellExecuteW, AO_NONE, KF_FLAG_DEFAULT, SIGDN_NORMALDISPLAY, SIGDN_PARENTRELATIVEPARSING,
    };
    use windows::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;

    struct ComInitGuard(bool);

    impl ComInitGuard {
        fn init_mta() -> Result<Self, DesktopError> {
            let hr = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) };
            if hr.is_ok() {
                Ok(Self(true))
            } else if hr == RPC_E_CHANGED_MODE {
                Ok(Self(false))
            } else {
                Err(DesktopError::Win32(format!(
                    "CoInitializeEx failed: 0x{:08x}",
                    hr.0 as u32
                )))
            }
        }
    }

    impl Drop for ComInitGuard {
        fn drop(&mut self) {
            if self.0 {
                unsafe { CoUninitialize() };
            }
        }
    }

    struct PwstrGuard(PWSTR);

    impl PwstrGuard {
        fn to_string_lossy(&self) -> Option<String> {
            if self.0.is_null() {
                return None;
            }
            unsafe { self.0.to_string().ok() }
        }
    }

    impl Drop for PwstrGuard {
        fn drop(&mut self) {
            if !self.0.is_null() {
                unsafe { CoTaskMemFree(Some(self.0.0 as *const core::ffi::c_void)) };
            }
        }
    }

    const MAX_SHORTCUT_DEPTH: usize = 4;
    const MAX_DISCOVERED_ENTRIES: usize = 1_024;
    const APP_PATHS_SUBKEY: &str = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths";

    struct RegKeyGuard(HKEY);

    impl Drop for RegKeyGuard {
        fn drop(&mut self) {
            unsafe {
                let _ = RegCloseKey(self.0);
            }
        }
    }

    fn to_wide_nul(s: &str) -> Vec<u16> {
        OsStr::new(s).encode_wide().chain(std::iter::once(0)).collect()
    }

    fn start_menu_roots() -> Vec<PathBuf> {
        let mut roots = Vec::new();
        for (var, rel) in [
            ("ProgramData", r"Microsoft\Windows\Start Menu\Programs"),
            ("APPDATA", r"Microsoft\Windows\Start Menu\Programs"),
        ] {
            if let Ok(base) = std::env::var(var) {
                let path = PathBuf::from(base).join(rel);
                if path.is_dir() {
                    roots.push(path);
                }
            }
        }
        roots
    }

    fn scan_shortcuts(dir: &Path, depth: usize, out: &mut Vec<InstalledApp>) {
        if depth > MAX_SHORTCUT_DEPTH || out.len() >= MAX_DISCOVERED_ENTRIES {
            return;
        }
        let Ok(read_dir) = fs::read_dir(dir) else {
            return;
        };
        for item in read_dir.flatten() {
            if out.len() >= MAX_DISCOVERED_ENTRIES {
                return;
            }
            let path = item.path();
            let Ok(meta) = fs::symlink_metadata(&path) else {
                continue;
            };
            if meta.file_type().is_symlink() {
                continue;
            }
            if meta.is_dir() {
                scan_shortcuts(&path, depth + 1, out);
                continue;
            }
            if !meta.is_file() {
                continue;
            }
            let Some(ext) = path.extension().and_then(|e| e.to_str()) else {
                continue;
            };
            if !ext.eq_ignore_ascii_case("lnk") {
                continue;
            }
            let Some(file_name) = path.file_name().and_then(|n| n.to_str()) else {
                continue;
            };
            let target = path.to_string_lossy().into_owned();
            if !is_safe_launch_target(&target) {
                continue;
            }
            let name = normalize_app_name(file_name);
            if !name.is_empty() {
                out.push(InstalledApp {
                    name,
                    launch_target: target,
                    source: AppSource::StartMenuShortcut,
                });
            }
        }
    }

    fn read_default_reg_string(key: HKEY) -> Option<String> {
        let mut value_type = 0u32;
        let mut byte_len = 0u32;
        let status = unsafe {
            RegQueryValueExW(
                key,
                PCWSTR::null(),
                None,
                Some(&mut value_type as *mut u32 as *mut _),
                None,
                Some(&mut byte_len),
            )
        };
        if status.is_err() || !(2..=2048).contains(&byte_len) {
            return None;
        }
        if value_type != REG_SZ.0 && value_type != REG_EXPAND_SZ.0 {
            return None;
        }
        let mut buf = vec![0u16; (byte_len as usize).div_ceil(2)];
        let status = unsafe {
            RegQueryValueExW(
                key,
                PCWSTR::null(),
                None,
                Some(&mut value_type as *mut u32 as *mut _),
                Some(buf.as_mut_ptr() as *mut u8),
                Some(&mut byte_len),
            )
        };
        if status.is_err() {
            return None;
        }
        let end = buf.iter().position(|&u| u == 0).unwrap_or(buf.len());
        let raw = String::from_utf16_lossy(&buf[..end]).trim().to_string();
        let unquoted = raw
            .strip_prefix('"')
            .and_then(|s| s.strip_suffix('"'))
            .unwrap_or(&raw)
            .trim()
            .to_string();
        let expanded = expand_env_vars(&unquoted);
        if expanded.is_empty() || expanded.contains('%') {
            return None;
        }
        Some(expanded)
    }

    fn expand_env_vars(input: &str) -> String {
        if !input.contains('%') {
            return input.to_string();
        }
        let mut out = String::with_capacity(input.len());
        let mut rest = input;
        while let Some(start) = rest.find('%') {
            out.push_str(&rest[..start]);
            let after_start = &rest[start + 1..];
            let Some(end) = after_start.find('%') else {
                out.push('%');
                out.push_str(after_start);
                return out;
            };
            let var_name = &after_start[..end];
            if !var_name.is_empty()
                && let Some((_, val)) = std::env::vars().find(|(k, _)| k.eq_ignore_ascii_case(var_name))
            {
                out.push_str(&val);
            } else {
                out.push('%');
                out.push_str(var_name);
                out.push('%');
            }
            rest = &after_start[end + 1..];
        }
        out.push_str(rest);
        out
    }

    fn scan_registry_app_paths(hive: HKEY, out: &mut Vec<InstalledApp>) {
        let subkey_wide = to_wide_nul(APP_PATHS_SUBKEY);
        let mut root_key = HKEY::default();
        if unsafe {
            RegOpenKeyExW(
                hive,
                PCWSTR(subkey_wide.as_ptr()),
                0,
                KEY_READ,
                &mut root_key,
            )
        }
        .is_err()
        {
            return;
        }
        let _root_guard = RegKeyGuard(root_key);

        let mut index = 0u32;
        let mut name_buf = [0u16; 256];
        while out.len() < MAX_DISCOVERED_ENTRIES {
            let mut name_len = name_buf.len() as u32;
            let status = unsafe {
                RegEnumKeyExW(
                    root_key,
                    index,
                    windows::core::PWSTR(name_buf.as_mut_ptr()),
                    &mut name_len,
                    None,
                    windows::core::PWSTR::null(),
                    None,
                    None,
                )
            };
            if status.is_err() {
                break;
            }
            index += 1;

            let exe_key_name = String::from_utf16_lossy(&name_buf[..name_len as usize]);
            let exe_wide = to_wide_nul(&exe_key_name);
            let mut child_key = HKEY::default();
            if unsafe {
                RegOpenKeyExW(
                    root_key,
                    PCWSTR(exe_wide.as_ptr()),
                    0,
                    KEY_READ,
                    &mut child_key,
                )
            }
            .is_err()
            {
                continue;
            }
            let _child_guard = RegKeyGuard(child_key);

            let Some(target) = read_default_reg_string(child_key) else {
                continue;
            };
            if !is_safe_launch_target(&target) || !Path::new(&target).is_file() {
                continue;
            }
            let name = normalize_app_name(&exe_key_name);
            if !name.is_empty() {
                out.push(InstalledApp {
                    name,
                    launch_target: target,
                    source: AppSource::RegistryAppPath,
                });
            }
        }
    }

    fn scan_registered_apps(out: &mut Vec<InstalledApp>) {
        let Ok(_com) = ComInitGuard::init_mta() else {
            return;
        };
        let Ok(folder_item) =
            (unsafe { SHGetKnownFolderItem::<_, IShellItem>(&FOLDERID_AppsFolder, KF_FLAG_DEFAULT, None) })
        else {
            return;
        };
        let Ok(enum_items) =
            (unsafe { folder_item.BindToHandler::<_, IEnumShellItems>(None, &BHID_EnumItems) })
        else {
            return;
        };
        while out.len() < MAX_DISCOVERED_ENTRIES {
            let mut item: [Option<IShellItem>; 1] = [None];
            let mut fetched = 0u32;
            let hr = unsafe { enum_items.Next(&mut item, Some(&mut fetched)) };
            if hr.is_err() || fetched == 0 {
                break;
            }
            let Some(shell_item) = item[0].take() else {
                continue;
            };
            let Ok(name_ptr) = (unsafe { shell_item.GetDisplayName(SIGDN_NORMALDISPLAY) }) else {
                continue;
            };
            let name_guard = PwstrGuard(name_ptr);
            let Ok(parsing_ptr) =
                (unsafe { shell_item.GetDisplayName(SIGDN_PARENTRELATIVEPARSING) })
            else {
                continue;
            };
            let parsing_guard = PwstrGuard(parsing_ptr);
            let Some(raw_name) = name_guard.to_string_lossy() else {
                continue;
            };
            let Some(raw_aumid) = parsing_guard.to_string_lossy() else {
                continue;
            };
            let name = raw_name.trim().to_string();
            let aumid = raw_aumid.trim().to_string();
            if name.is_empty() || !is_safe_aumid(&aumid) {
                continue;
            }
            out.push(InstalledApp {
                name,
                launch_target: aumid,
                source: AppSource::RegisteredApp,
            });
        }
    }

    pub fn discover_apps() -> Vec<InstalledApp> {
        let mut out = Vec::new();
        for root in start_menu_roots() {
            scan_shortcuts(&root, 0, &mut out);
        }
        scan_registry_app_paths(HKEY_CURRENT_USER, &mut out);
        scan_registry_app_paths(HKEY_LOCAL_MACHINE, &mut out);
        scan_registered_apps(&mut out);
        out
    }

    pub fn launch_registered_aumid(aumid: &str) -> Result<(), DesktopError> {
        if !is_safe_aumid(aumid) {
            return Err(DesktopError::Blocked(
                "refusing to launch unsafe application identity".into(),
            ));
        }
        let _com = ComInitGuard::init_mta()?;
        let manager: IApplicationActivationManager =
            unsafe { CoCreateInstance(&ApplicationActivationManager, None, CLSCTX_LOCAL_SERVER) }
                .map_err(|err| {
                    DesktopError::Win32(format!(
                        "CoCreateInstance(ApplicationActivationManager) failed: {err}"
                    ))
                })?;
        let wide_aumid = to_wide_nul(aumid);
        let pid = unsafe {
            manager.ActivateApplication(PCWSTR(wide_aumid.as_ptr()), PCWSTR::null(), AO_NONE)
        }
        .map_err(|err| {
            DesktopError::Win32(format!("ActivateApplication failed: {err}"))
        })?;
        if pid == 0 {
            return Err(DesktopError::Win32(
                "ActivateApplication returned PID 0".into(),
            ));
        }
        Ok(())
    }

    pub fn launch_verified_file(path: &str) -> Result<(), DesktopError> {
        if !is_safe_launch_target(path) {
            return Err(DesktopError::Blocked(
                "refusing to launch unsafe target path".into(),
            ));
        }
        let verb = to_wide_nul("open");
        let file = to_wide_nul(path);
        let result = unsafe {
            ShellExecuteW(
                HWND::default(),
                PCWSTR(verb.as_ptr()),
                PCWSTR(file.as_ptr()),
                PCWSTR::null(),
                PCWSTR::null(),
                SW_SHOWNORMAL,
            )
        };
        if result.0 as isize <= 32 {
            return Err(DesktopError::Win32(format!(
                "ShellExecuteW failed with code {}",
                result.0 as isize
            )));
        }
        Ok(())
    }
}

#[cfg(not(windows))]
use crate::stub::apps as platform;
