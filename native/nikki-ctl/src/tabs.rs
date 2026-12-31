//! Bounded, cycle-safe, deduplicating browser-tab discovery and activation for `nikki-ctl`.
//!
//! Uses clean-room `nikki-browser` types, scoring, and Chromium accessibility wake,
//! paired with a bounded chrome-tree walker:
//!   - Strict bounds: `MAX_TAB_DEPTH = 18`, `MAX_TAB_VISITED = 320`, `MAX_TABS = 48`,
//!     `MAX_CHILDREN_PER_NODE = 96`.
//!   - Cycle protection via `RuntimeId` set (`visited_ids`).
//!   - Duplicate tab deduplication (`seen_tabs`).
//!   - Skips web content / unrelated subtrees (`Document`, `ArcWebContents`, `MenuBar`,
//!     `Text`, `Image`, `Edit`, `Hyperlink`, `Button`, `SplitButton`, `ToolTip`,
//!     `StatusBar`, `ScrollBar`).
//!   - No URL shell-launch fallback; returns `None` when no tab matches.

use anyhow::{anyhow, Result};
use nikki_browser::{score_browser_tab_match, BrowserTab};
use std::collections::HashSet;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{mpsc, Arc};
use std::time::Duration;
use tokio::sync::oneshot;

pub const MAX_TAB_DEPTH: usize = 18;
pub const MAX_TAB_VISITED: usize = 320;
pub const MAX_TABS: usize = 48;
pub const MAX_CHILDREN_PER_NODE: usize = 96;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum TabRole {
    TabItem,
    ListItem,
    SkipSubtree,
    Container,
}

/// Abstract node descriptor so the traversal logic is unit-testable without live COM.
#[derive(Debug, Clone)]
pub struct NodeMeta {
    pub role: TabRole,
    pub name: String,
    pub automation_id: String,
    pub runtime_id: Vec<i32>,
    pub is_selected: bool,
    pub has_finite_rect: bool,
}

pub trait TabTreeSource {
    type Handle: Clone;
    fn meta(&self, node: &Self::Handle) -> Option<NodeMeta>;
    fn children(&self, node: &Self::Handle) -> Vec<Self::Handle>;
}

#[derive(Debug, Clone)]
pub struct FoundTab<H> {
    pub tab: BrowserTab,
    pub has_finite_rect: bool,
    pub handle: H,
}

#[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
pub struct WalkStats {
    pub visited: usize,
    pub max_depth_seen: usize,
    pub cycles_skipped: usize,
    pub duplicates_skipped: usize,
    pub hit_visit_cap: bool,
}

fn should_skip_tab_name(name: &str) -> bool {
    let trimmed = name.trim();
    trimmed.is_empty() || trimmed.eq_ignore_ascii_case("new tab")
}

/// Pure, bounded, cycle-safe, deduplicating chrome-tree walker.
pub fn walk_tab_tree<S: TabTreeSource>(
    src: &S,
    root: &S::Handle,
    hwnd: isize,
    process_name: &str,
    max_depth: usize,
    max_visited: usize,
    max_tabs: usize,
) -> (Vec<FoundTab<S::Handle>>, WalkStats) {
    let mut out: Vec<FoundTab<S::Handle>> = Vec::new();
    let mut visited_ids: HashSet<Vec<i32>> = HashSet::new();
    let mut seen_tabs: HashSet<(String, bool, bool)> = HashSet::new();
    let mut stats = WalkStats::default();

    #[allow(clippy::too_many_arguments)]
    fn push_tab<H>(
        title: &str,
        is_selected: bool,
        has_finite_rect: bool,
        handle: H,
        hwnd: isize,
        process_name: &str,
        seen_tabs: &mut HashSet<(String, bool, bool)>,
        out: &mut Vec<FoundTab<H>>,
        stats: &mut WalkStats,
    ) {
        if should_skip_tab_name(title) {
            return;
        }
        let key = (title.trim().to_ascii_lowercase(), is_selected, has_finite_rect);
        if !seen_tabs.insert(key) {
            stats.duplicates_skipped += 1;
            return;
        }
        out.push(FoundTab {
            tab: BrowserTab {
                index: out.len(),
                title: title.trim().to_string(),
                url: None,
                is_active: is_selected,
                is_pinned: false,
                is_audible: false,
                window_hwnd: hwnd,
                process_name: process_name.to_string(),
                pid: None,
                rect: None,
            },
            has_finite_rect,
            handle,
        });
    }

    #[allow(clippy::too_many_arguments)]
    fn walk<S: TabTreeSource>(
        src: &S,
        node: &S::Handle,
        hwnd: isize,
        process_name: &str,
        depth: usize,
        max_depth: usize,
        max_visited: usize,
        max_tabs: usize,
        visited_ids: &mut HashSet<Vec<i32>>,
        seen_tabs: &mut HashSet<(String, bool, bool)>,
        out: &mut Vec<FoundTab<S::Handle>>,
        stats: &mut WalkStats,
    ) {
        if depth > max_depth || out.len() >= max_tabs {
            return;
        }
        if stats.visited >= max_visited {
            stats.hit_visit_cap = true;
            return;
        }
        stats.visited += 1;
        if depth > stats.max_depth_seen {
            stats.max_depth_seen = depth;
        }

        let Some(meta) = src.meta(node) else {
            return;
        };
        if !meta.runtime_id.is_empty() && !visited_ids.insert(meta.runtime_id.clone()) {
            stats.cycles_skipped += 1;
            return;
        }

        let children = src.children(node);
        for child in children.into_iter().take(MAX_CHILDREN_PER_NODE) {
            if out.len() >= max_tabs {
                return;
            }
            if stats.visited >= max_visited {
                stats.hit_visit_cap = true;
                return;
            }
            let Some(cm) = src.meta(&child) else {
                continue;
            };
            if cm.role == TabRole::SkipSubtree {
                continue;
            }
            if cm.name.trim() == "ArcWebContents" {
                continue;
            }
            // Dia / Arc sidebar tab container
            if cm.automation_id == "TabListScrollViewer" {
                for item in src.children(&child).into_iter().take(max_tabs) {
                    if out.len() >= max_tabs {
                        return;
                    }
                    let Some(im) = src.meta(&item) else {
                        continue;
                    };
                    if im.role != TabRole::ListItem {
                        continue;
                    }
                    if !im.runtime_id.is_empty() && !visited_ids.insert(im.runtime_id.clone()) {
                        stats.cycles_skipped += 1;
                        continue;
                    }
                    push_tab(
                        &im.name,
                        im.is_selected,
                        im.has_finite_rect,
                        item,
                        hwnd,
                        process_name,
                        seen_tabs,
                        out,
                        stats,
                    );
                }
                continue;
            }
            if cm.role == TabRole::TabItem {
                if !cm.runtime_id.is_empty() && !visited_ids.insert(cm.runtime_id.clone()) {
                    stats.cycles_skipped += 1;
                    continue;
                }
                push_tab(
                    &cm.name,
                    cm.is_selected,
                    cm.has_finite_rect,
                    child,
                    hwnd,
                    process_name,
                    seen_tabs,
                    out,
                    stats,
                );
                continue;
            }
            walk(
                src,
                &child,
                hwnd,
                process_name,
                depth + 1,
                max_depth,
                max_visited,
                max_tabs,
                visited_ids,
                seen_tabs,
                out,
                stats,
            );
        }
    }

    walk(
        src,
        root,
        hwnd,
        process_name,
        0,
        max_depth,
        max_visited,
        max_tabs,
        &mut visited_ids,
        &mut seen_tabs,
        &mut out,
        &mut stats,
    );

    // Prefer tabs from the currently active strip/space (finite rect) before background spaces.
    out.sort_by_key(|item| !item.has_finite_rect);
    (out, stats)
}

/// Selects the best matching tab using `nikki_browser::score_browser_tab_match`.
pub fn pick_best_tab<H>(tabs: &[FoundTab<H>], queries: &[String]) -> Option<usize> {
    let mut best: Option<(i32, bool, usize)> = None;
    for (idx, item) in tabs.iter().enumerate() {
        let score = queries
            .iter()
            .filter_map(|q| score_browser_tab_match(&item.tab, q))
            .max()
            .unwrap_or(0);
        if score <= 0 {
            continue;
        }
        let better = match best {
            None => true,
            Some((best_score, best_rect, _)) => {
                score > best_score || (score == best_score && item.has_finite_rect && !best_rect)
            }
        };
        if better {
            best = Some((score, item.has_finite_rect, idx));
        }
    }
    best.map(|(_, _, idx)| idx)
}

pub fn validate_tab_activation_guard(
    cancelled: bool,
    is_valid: bool,
    live_pid: Option<u32>,
    expected_pid: u32,
    blocked_reason: Option<&'static str>,
) -> Result<()> {
    if cancelled {
        return Err(anyhow!("cancelled:Operation cancelled."));
    }
    if !is_valid {
        return Err(anyhow!("stale_target:Window handle is no longer valid."));
    }
    if expected_pid == 0 || live_pid != Some(expected_pid) {
        return Err(anyhow!("stale_target:Window PID changed."));
    }
    if let Some(reason) = blocked_reason {
        return Err(anyhow!("blocked_window:{reason}"));
    }
    Ok(())
}

pub fn filter_sensitive_tabs(tabs: Vec<BrowserTab>) -> Vec<BrowserTab> {
    tabs.into_iter()
        .filter(|t| !crate::protocol::is_sensitive_tab_title(&t.title))
        .collect()
}

pub fn check_tab_activation_allowed(title: &str) -> Result<()> {
    if crate::protocol::is_sensitive_tab_title(title) {
        return Err(anyhow!(
            "blocked_window:Refused to activate private or password-manager tab."
        ));
    }
    Ok(())
}

enum TabCmd {
    List {
        hwnd: isize,
        process_name: String,
        class_name: String,
        reply: oneshot::Sender<Result<Vec<BrowserTab>>>,
    },
    Activate {
        hwnd: isize,
        expected_pid: u32,
        process_name: String,
        class_name: String,
        queries: Vec<String>,
        cancel_flag: Arc<AtomicBool>,
        exclude_pids: HashSet<u32>,
        reply: oneshot::Sender<Result<Option<BrowserTab>>>,
    },
}

#[derive(Clone)]
pub struct TabDiscoveryEngine {
    tx: Arc<std::sync::Mutex<mpsc::Sender<TabCmd>>>,
}

impl TabDiscoveryEngine {
    fn spawn_worker() -> Result<mpsc::Sender<TabCmd>> {
        let (tx, rx) = mpsc::channel::<TabCmd>();
        let (ready_tx, ready_rx) = mpsc::channel::<Result<()>>();

        std::thread::Builder::new()
            .name("nikki-ctl-tabs".into())
            .spawn(move || {
                #[cfg(windows)]
                {
                    let mut backend = match win::TabBackend::new() {
                        Ok(b) => {
                            let _ = ready_tx.send(Ok(()));
                            b
                        }
                        Err(e) => {
                            let _ = ready_tx.send(Err(e));
                            return;
                        }
                    };
                    while let Ok(cmd) = rx.recv() {
                        match cmd {
                            TabCmd::List {
                                hwnd,
                                process_name,
                                class_name,
                                reply,
                            } => {
                                let out = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                                    backend.list(hwnd, &process_name, &class_name)
                                }))
                                .unwrap_or_else(|_| Err(anyhow!("tab_worker_panic:Tab listing panicked.")));
                                let _ = reply.send(out);
                            }
                            TabCmd::Activate {
                                hwnd,
                                expected_pid,
                                process_name,
                                class_name,
                                queries,
                                cancel_flag,
                                exclude_pids,
                                reply,
                            } => {
                                let out = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                                    backend.activate(
                                        hwnd,
                                        expected_pid,
                                        &process_name,
                                        &class_name,
                                        &queries,
                                        &cancel_flag,
                                        &exclude_pids,
                                    )
                                }))
                                .unwrap_or_else(|_| Err(anyhow!("tab_worker_panic:Tab activation panicked.")));
                                let _ = reply.send(out);
                            }
                        }
                    }
                }
                #[cfg(not(windows))]
                {
                    let _ = ready_tx.send(Ok(()));
                    while let Ok(cmd) = rx.recv() {
                        match cmd {
                            TabCmd::List { reply, .. } => {
                                let _ = reply.send(Ok(Vec::new()));
                            }
                            TabCmd::Activate { reply, .. } => {
                                let _ = reply.send(Ok(None));
                            }
                        }
                    }
                }
            })?;

        ready_rx
            .recv_timeout(Duration::from_millis(2500))
            .map_err(|_| anyhow!("Tab discovery worker failed or timed out during startup"))??;
        Ok(tx)
    }

    pub fn start() -> Result<Self> {
        Ok(Self {
            tx: Arc::new(std::sync::Mutex::new(Self::spawn_worker()?)),
        })
    }

    fn send_with_restart(&self, cmd: TabCmd) -> Result<()> {
        let mut guard = self.tx.lock().unwrap_or_else(|e| e.into_inner());
        match guard.send(cmd) {
            Ok(()) => Ok(()),
            Err(mpsc::SendError(unsent)) => {
                let fresh = Self::spawn_worker()?;
                fresh
                    .send(unsent)
                    .map_err(|_| anyhow!("Tab discovery worker disconnected after restart"))?;
                *guard = fresh;
                Ok(())
            }
        }
    }

    pub async fn list_browser_tabs(
        &self,
        hwnd: isize,
        process_name: String,
        class_name: String,
    ) -> Result<Vec<BrowserTab>> {
        let (reply, rx) = oneshot::channel();
        self.send_with_restart(TabCmd::List {
            hwnd,
            process_name,
            class_name,
            reply,
        })?;
        match tokio::time::timeout(Duration::from_millis(2500), rx).await {
            Ok(Ok(res)) => res,
            Ok(Err(_)) => Err(anyhow!("Tab discovery cancelled")),
            Err(_) => Err(anyhow!("Tab discovery timed out after 2500ms")),
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub async fn activate_browser_tab(
        &self,
        hwnd: isize,
        expected_pid: u32,
        process_name: String,
        class_name: String,
        queries: Vec<String>,
        cancel_flag: Arc<AtomicBool>,
        exclude_pids: HashSet<u32>,
    ) -> Result<Option<BrowserTab>> {
        let (reply, rx) = oneshot::channel();
        self.send_with_restart(TabCmd::Activate {
            hwnd,
            expected_pid,
            process_name,
            class_name,
            queries,
            cancel_flag,
            exclude_pids,
            reply,
        })?;
        match tokio::time::timeout(Duration::from_millis(2500), rx).await {
            Ok(Ok(res)) => res,
            Ok(Err(_)) => Err(anyhow!("Tab activation cancelled")),
            Err(_) => Err(anyhow!("Tab activation timed out after 2500ms")),
        }
    }
}

#[cfg(windows)]
mod win {
    use super::*;
    use anyhow::Context;
    use nikki_browser::wake_chromium_accessibility;
    use windows::core::Interface;
    use windows::Win32::Foundation::HWND;
    use windows::Win32::System::Com::{
        CoCreateInstance, CoInitializeEx, CoUninitialize, CLSCTX_INPROC_SERVER,
        COINIT_MULTITHREADED,
    };
    use windows::Win32::System::Ole::{
        SafeArrayAccessData, SafeArrayDestroy, SafeArrayGetLBound, SafeArrayGetUBound,
        SafeArrayUnaccessData,
    };
    use windows::Win32::UI::Accessibility::{
        CUIAutomation, IUIAutomation, IUIAutomationCacheRequest, IUIAutomationCondition,
        IUIAutomationElement, IUIAutomationInvokePattern, IUIAutomationLegacyIAccessiblePattern,
        IUIAutomationSelectionItemPattern, TreeScope_Children, TreeScope_Element,
        UIA_AutomationIdPropertyId, UIA_BoundingRectanglePropertyId, UIA_ButtonControlTypeId,
        UIA_ControlTypePropertyId, UIA_DocumentControlTypeId, UIA_EditControlTypeId,
        UIA_HyperlinkControlTypeId, UIA_ImageControlTypeId, UIA_InvokePatternId,
        UIA_LegacyIAccessiblePatternId, UIA_ListItemControlTypeId, UIA_MenuBarControlTypeId,
        UIA_NamePropertyId, UIA_ScrollBarControlTypeId, UIA_SelectionItemIsSelectedPropertyId,
        UIA_SelectionItemPatternId, UIA_SplitButtonControlTypeId, UIA_StatusBarControlTypeId,
        UIA_TabItemControlTypeId, UIA_TextControlTypeId, UIA_ToolTipControlTypeId,
    };
    use windows::Win32::UI::WindowsAndMessaging::IsWindow;

    struct ComGuard;
    impl Drop for ComGuard {
        fn drop(&mut self) {
            unsafe { CoUninitialize() };
        }
    }

    pub struct TabBackend {
        automation: IUIAutomation,
        cache_req: IUIAutomationCacheRequest,
        true_cond: IUIAutomationCondition,
        woken_hwnds: HashSet<(isize, u32)>,
        _com: ComGuard,
    }

    struct UiaSource<'a> {
        cache_req: &'a IUIAutomationCacheRequest,
        true_cond: &'a IUIAutomationCondition,
    }

    fn runtime_id_of(elem: &IUIAutomationElement) -> Vec<i32> {
        let Ok(sa) = (unsafe { elem.GetRuntimeId() }) else {
            return Vec::new();
        };
        if sa.is_null() {
            return Vec::new();
        }
        let mut out = Vec::new();
        unsafe {
            if let (Ok(lb), Ok(ub)) = (SafeArrayGetLBound(sa, 1), SafeArrayGetUBound(sa, 1))
                && ub >= lb
            {
                let count = (ub - lb + 1).min(32) as usize;
                let mut ptr: *mut std::ffi::c_void = std::ptr::null_mut();
                if SafeArrayAccessData(sa, &mut ptr).is_ok() && !ptr.is_null() {
                    let slice = std::slice::from_raw_parts(ptr as *const i32, count);
                    out.extend_from_slice(slice);
                    let _ = SafeArrayUnaccessData(sa);
                }
            }
            let _ = SafeArrayDestroy(sa);
        }
        out
    }

    fn cached_bool(
        elem: &IUIAutomationElement,
        prop: windows::Win32::UI::Accessibility::UIA_PROPERTY_ID,
    ) -> bool {
        unsafe {
            elem.GetCachedPropertyValue(prop)
                .ok()
                .and_then(|v| bool::try_from(&v).ok())
                .unwrap_or(false)
        }
    }

    impl TabTreeSource for UiaSource<'_> {
        type Handle = IUIAutomationElement;

        fn meta(&self, elem: &Self::Handle) -> Option<NodeMeta> {
            unsafe {
                let ct = elem.CachedControlType().ok()?.0;
                let role = if ct == UIA_TabItemControlTypeId.0 {
                    TabRole::TabItem
                } else if ct == UIA_ListItemControlTypeId.0 {
                    TabRole::ListItem
                } else if ct == UIA_DocumentControlTypeId.0
                    || ct == UIA_MenuBarControlTypeId.0
                    || ct == UIA_TextControlTypeId.0
                    || ct == UIA_ImageControlTypeId.0
                    || ct == UIA_EditControlTypeId.0
                    || ct == UIA_HyperlinkControlTypeId.0
                    || ct == UIA_ButtonControlTypeId.0
                    || ct == UIA_SplitButtonControlTypeId.0
                    || ct == UIA_ToolTipControlTypeId.0
                    || ct == UIA_StatusBarControlTypeId.0
                    || ct == UIA_ScrollBarControlTypeId.0
                {
                    TabRole::SkipSubtree
                } else {
                    TabRole::Container
                };
                let name = elem
                    .CachedName()
                    .map(|b| b.to_string())
                    .unwrap_or_default();
                let automation_id = elem
                    .CachedAutomationId()
                    .map(|b| b.to_string())
                    .unwrap_or_default();
                let is_selected = if matches!(role, TabRole::TabItem | TabRole::ListItem) {
                    cached_bool(elem, UIA_SelectionItemIsSelectedPropertyId)
                } else {
                    false
                };
                let has_finite_rect = elem
                    .CachedBoundingRectangle()
                    .map(|r| r.right > r.left && r.bottom > r.top)
                    .unwrap_or(false);
                // Fetch RuntimeId only on containers/tabs (keeps COM overhead minimal).
                let runtime_id = if role == TabRole::SkipSubtree {
                    Vec::new()
                } else {
                    runtime_id_of(elem)
                };
                Some(NodeMeta {
                    role,
                    name,
                    automation_id,
                    runtime_id,
                    is_selected,
                    has_finite_rect,
                })
            }
        }

        fn children(&self, elem: &Self::Handle) -> Vec<Self::Handle> {
            unsafe {
                let Ok(arr) =
                    elem.FindAllBuildCache(TreeScope_Children, self.true_cond, self.cache_req)
                else {
                    return Vec::new();
                };
                let len = arr.Length().unwrap_or(0).min(MAX_CHILDREN_PER_NODE as i32);
                let mut out = Vec::with_capacity(len.max(0) as usize);
                for i in 0..len {
                    if let Ok(ch) = arr.GetElement(i) {
                        out.push(ch);
                    }
                }
                out
            }
        }
    }

    impl TabBackend {
        pub fn new() -> Result<Self> {
            let hr = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) };
            if hr.is_err() {
                return Err(anyhow!("CoInitializeEx failed: {:?}", hr));
            }
            let com = ComGuard;
            let automation: IUIAutomation = unsafe {
                CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER)
                    .context("CoCreateInstance(CUIAutomation) failed")?
            };
            let cache_req = unsafe {
                let req = automation.CreateCacheRequest()?;
                req.SetTreeScope(TreeScope_Element)?;
                for prop in [
                    UIA_NamePropertyId,
                    UIA_ControlTypePropertyId,
                    UIA_AutomationIdPropertyId,
                    UIA_BoundingRectanglePropertyId,
                    UIA_SelectionItemIsSelectedPropertyId,
                ] {
                    let _ = req.AddProperty(prop);
                }
                req
            };
            let true_cond = unsafe { automation.CreateTrueCondition()? };
            Ok(Self {
                automation,
                cache_req,
                true_cond,
                woken_hwnds: HashSet::new(),
                _com: com,
            })
        }

        fn scan(
            &mut self,
            hwnd: isize,
            process_name: &str,
            _class_name: &str,
        ) -> Result<Vec<FoundTab<IUIAutomationElement>>> {
            let h = HWND(hwnd as *mut core::ffi::c_void);
            if h.0.is_null() || !unsafe { IsWindow(h) }.as_bool() {
                return Err(anyhow!("target_not_found:window hwnd {hwnd} is invalid"));
            }
            let mut pid: u32 = 0;
            unsafe {
                let _ = windows::Win32::UI::WindowsAndMessaging::GetWindowThreadProcessId(h, Some(&mut pid));
            }
            if self.woken_hwnds.insert((hwnd, pid)) {
                let _ = wake_chromium_accessibility(hwnd);
                if self.woken_hwnds.len() > 64 {
                    self.woken_hwnds.clear();
                    self.woken_hwnds.insert((hwnd, pid));
                }
            }
            let root = unsafe {
                self.automation
                    .ElementFromHandleBuildCache(h, &self.cache_req)
                    .or_else(|_| self.automation.ElementFromHandle(h))
                    .context("ElementFromHandle failed for browser tab scan")?
            };
            let src = UiaSource {
                cache_req: &self.cache_req,
                true_cond: &self.true_cond,
            };
            let (tabs, _stats) = walk_tab_tree(
                &src,
                &root,
                hwnd,
                process_name,
                MAX_TAB_DEPTH,
                MAX_TAB_VISITED,
                MAX_TABS,
            );
            Ok(tabs)
        }

        pub fn list(
            &mut self,
            hwnd: isize,
            process_name: &str,
            class_name: &str,
        ) -> Result<Vec<BrowserTab>> {
            let tabs = self
                .scan(hwnd, process_name, class_name)?
                .into_iter()
                .map(|t| t.tab)
                .collect();
            Ok(filter_sensitive_tabs(tabs))
        }

        fn verify_live_window(
            hwnd: isize,
            expected_pid: u32,
            cancel_flag: &AtomicBool,
            exclude_pids: &HashSet<u32>,
        ) -> Result<()> {
            let cancelled = cancel_flag.load(Ordering::Acquire);
            if cancelled {
                return validate_tab_activation_guard(true, true, Some(expected_pid), expected_pid, None);
            }
            let valid = crate::is_valid_window(hwnd);
            let live_pid = crate::hwnd_pid(hwnd);
            let blocked_reason = if valid && live_pid == Some(expected_pid) {
                let info = nikki_uia::window_info_from_hwnd(hwnd, crate::foreground_hwnd() == hwnd);
                if info.hwnd == 0 {
                    Some("unverified_window")
                } else {
                    crate::protocol::is_blocked_window(&info, live_pid, exclude_pids)
                }
            } else {
                None
            };
            validate_tab_activation_guard(cancelled, valid, live_pid, expected_pid, blocked_reason)
        }

        #[allow(clippy::too_many_arguments)]
        pub fn activate(
            &mut self,
            hwnd: isize,
            expected_pid: u32,
            process_name: &str,
            class_name: &str,
            queries: &[String],
            cancel_flag: &AtomicBool,
            exclude_pids: &HashSet<u32>,
        ) -> Result<Option<BrowserTab>> {
            Self::verify_live_window(hwnd, expected_pid, cancel_flag, exclude_pids)?;
            let tabs = self.scan(hwnd, process_name, class_name)?;
            let Some(idx) = pick_best_tab(&tabs, queries) else {
                return Ok(None);
            };
            let target = &tabs[idx];
            check_tab_activation_allowed(&target.tab.title)?;
            Self::verify_live_window(hwnd, expected_pid, cancel_flag, exclude_pids)?;
            if target.tab.is_active {
                return Ok(Some(target.tab.clone()));
            }
            let elem = &target.handle;
            unsafe {
                if let Ok(unk) = elem.GetCurrentPattern(UIA_SelectionItemPatternId)
                    && let Ok(pat) = unk.cast::<IUIAutomationSelectionItemPattern>()
                {
                    Self::verify_live_window(hwnd, expected_pid, cancel_flag, exclude_pids)?;
                    if pat.Select().is_ok() {
                        return Ok(Some(target.tab.clone()));
                    }
                }
                if let Ok(unk) = elem.GetCurrentPattern(UIA_InvokePatternId)
                    && let Ok(pat) = unk.cast::<IUIAutomationInvokePattern>()
                {
                    Self::verify_live_window(hwnd, expected_pid, cancel_flag, exclude_pids)?;
                    if pat.Invoke().is_ok() {
                        return Ok(Some(target.tab.clone()));
                    }
                }
                if let Ok(unk) = elem.GetCurrentPattern(UIA_LegacyIAccessiblePatternId)
                    && let Ok(pat) = unk.cast::<IUIAutomationLegacyIAccessiblePattern>()
                {
                    Self::verify_live_window(hwnd, expected_pid, cancel_flag, exclude_pids)?;
                    if pat.DoDefaultAction().is_ok() {
                        return Ok(Some(target.tab.clone()));
                    }
                }
            }
            Err(anyhow!(
                "Matched browser tab but none of SelectionItem/Invoke/LegacyIAccessible succeeded"
            ))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    struct MockTree {
        nodes: HashMap<usize, (NodeMeta, Vec<usize>)>,
    }

    impl MockTree {
        fn new() -> Self {
            Self {
                nodes: HashMap::new(),
            }
        }
        fn add(&mut self, id: usize, meta: NodeMeta, children: Vec<usize>) {
            self.nodes.insert(id, (meta, children));
        }
    }

    impl TabTreeSource for MockTree {
        type Handle = usize;
        fn meta(&self, node: &Self::Handle) -> Option<NodeMeta> {
            self.nodes.get(node).map(|(m, _)| m.clone())
        }
        fn children(&self, node: &Self::Handle) -> Vec<Self::Handle> {
            self.nodes.get(node).map(|(_, c)| c.clone()).unwrap_or_default()
        }
    }

    fn container(rid: i32) -> NodeMeta {
        NodeMeta {
            role: TabRole::Container,
            name: String::new(),
            automation_id: String::new(),
            runtime_id: vec![rid],
            is_selected: false,
            has_finite_rect: true,
        }
    }

    fn tab_item(rid: i32, name: &str, selected: bool, finite: bool) -> NodeMeta {
        NodeMeta {
            role: TabRole::TabItem,
            name: name.into(),
            automation_id: String::new(),
            runtime_id: vec![rid],
            is_selected: selected,
            has_finite_rect: finite,
        }
    }

    fn chain_to_tabs(depth: usize, tabs: Vec<(&str, bool)>) -> MockTree {
        let mut tree = MockTree::new();
        // Root is id=0 (depth 0); child of id=d-1 sits at depth d.
        for d in 0..(depth - 1) {
            tree.add(d, container(d as i32 + 1), vec![d + 1]);
        }
        let tab_ids: Vec<usize> = (0..tabs.len()).map(|i| 1000 + i).collect();
        tree.add(depth - 1, container(depth as i32), tab_ids.clone());
        for (i, (name, sel)) in tabs.into_iter().enumerate() {
            tree.add(1000 + i, tab_item(2000 + i as i32, name, sel, true), vec![]);
        }
        tree
    }

    #[test]
    fn discovers_chrome_depth_7_and_edge_depth_7_tabs() {
        let chrome = chain_to_tabs(7, vec![("Docs", true), ("Search", false), ("New Tab", false)]);
        let (tabs, stats) = walk_tab_tree(&chrome, &0, 100, "chrome.exe", MAX_TAB_DEPTH, MAX_TAB_VISITED, MAX_TABS);
        assert_eq!(tabs.len(), 2);
        assert_eq!(tabs[0].tab.title, "Docs");
        assert!(tabs[0].tab.is_active);
        assert_eq!(tabs[1].tab.title, "Search");
        assert!(stats.max_depth_seen <= 7);

        let edge = chain_to_tabs(7, vec![("Edge Home", false), ("Work", true)]);
        let (etabs, _) = walk_tab_tree(&edge, &0, 101, "msedge.exe", MAX_TAB_DEPTH, MAX_TAB_VISITED, MAX_TABS);
        assert_eq!(etabs.len(), 2);
        assert_eq!(etabs[1].tab.title, "Work");
    }

    #[test]
    fn discovers_opera_depth_14_tabs() {
        let opera = chain_to_tabs(14, vec![("GitHub", true), ("News", false)]);
        let (tabs, stats) = walk_tab_tree(&opera, &0, 200, "opera.exe", MAX_TAB_DEPTH, MAX_TAB_VISITED, MAX_TABS);
        assert_eq!(tabs.len(), 2);
        assert_eq!(tabs[0].tab.title, "GitHub");
        assert_eq!(stats.max_depth_seen, 13);
    }

    #[test]
    fn rejects_tabs_beyond_depth_limit() {
        let too_deep = chain_to_tabs(20, vec![("Hidden", true)]);
        let (tabs, _) = walk_tab_tree(&too_deep, &0, 300, "chrome.exe", MAX_TAB_DEPTH, MAX_TAB_VISITED, MAX_TABS);
        assert!(tabs.is_empty());
    }

    #[test]
    fn enforces_max_visited_node_limit() {
        let mut tree = MockTree::new();
        let mut kids = Vec::new();
        for i in 1..=20 {
            kids.push(i);
            tree.add(i, container(i as i32), vec![]);
        }
        kids.push(999);
        tree.add(0, container(100), kids);
        tree.add(999, tab_item(999, "Too Late", false, true), vec![]);
        let (tabs, stats) = walk_tab_tree(&tree, &0, 400, "chrome.exe", MAX_TAB_DEPTH, 5, MAX_TABS);
        assert!(tabs.is_empty());
        assert!(stats.hit_visit_cap);
        assert_eq!(stats.visited, 5);
    }

    #[test]
    fn handles_cycles_duplicates_and_malformed_nodes() {
        let mut tree = MockTree::new();
        // Cycle: 0 -> 1 -> 0 (via same runtime_id=1)
        tree.add(0, container(1), vec![1, 2, 3, 4, 5, 999]);
        tree.add(1, container(1), vec![0]); // cycle!
        tree.add(2, tab_item(20, "Same", false, true), vec![]);
        tree.add(3, tab_item(21, "Same", false, true), vec![]); // duplicate title/state/rect!
        tree.add(4, tab_item(22, "   ", false, true), vec![]); // empty/malformed name
        tree.add(
            5,
            NodeMeta {
                role: TabRole::SkipSubtree,
                name: "Document".into(),
                automation_id: String::new(),
                runtime_id: vec![23],
                is_selected: false,
                has_finite_rect: true,
            },
            vec![6],
        );
        tree.add(6, tab_item(24, "InsideDoc", false, true), vec![]); // must be skipped
        // id 999 intentionally missing from map (malformed)

        let (tabs, stats) = walk_tab_tree(&tree, &0, 500, "chrome.exe", MAX_TAB_DEPTH, MAX_TAB_VISITED, MAX_TABS);
        assert_eq!(tabs.len(), 1);
        assert_eq!(tabs[0].tab.title, "Same");
        assert!(stats.cycles_skipped >= 1);
        assert_eq!(stats.duplicates_skipped, 1);
    }

    #[test]
    fn picks_best_tab_and_prefers_finite_rect() {
        let tabs = vec![
            FoundTab {
                tab: BrowserTab { title: "Docs - Space 2".into(), is_active: false, window_hwnd: 1, process_name: "chrome.exe".into(), ..Default::default() },
                has_finite_rect: false,
                handle: 1,
            },
            FoundTab {
                tab: BrowserTab { title: "Docs".into(), is_active: false, window_hwnd: 1, process_name: "chrome.exe".into(), ..Default::default() },
                has_finite_rect: true,
                handle: 2,
            },
        ];
        assert_eq!(pick_best_tab(&tabs, &["docs".into()]), Some(1));
        assert_eq!(pick_best_tab(&tabs, &["nonexistent".into()]), None);
    }

    #[test]
    fn filters_sensitive_tabs_and_refuses_activation_guards() {
        let tabs = vec![
            BrowserTab { title: "Docs".into(), is_active: true, window_hwnd: 1, process_name: "chrome.exe".into(), ..Default::default() },
            BrowserTab { title: "New Tab - InPrivate".into(), is_active: false, window_hwnd: 1, process_name: "msedge.exe".into(), ..Default::default() },
            BrowserTab { title: "Search (Incognito)".into(), is_active: false, window_hwnd: 1, process_name: "chrome.exe".into(), ..Default::default() },
            BrowserTab { title: "1Password Vault".into(), is_active: false, window_hwnd: 1, process_name: "chrome.exe".into(), ..Default::default() },
            BrowserTab { title: "Bitwarden".into(), is_active: false, window_hwnd: 1, process_name: "firefox.exe".into(), ..Default::default() },
        ];
        let filtered = filter_sensitive_tabs(tabs);
        assert_eq!(filtered.len(), 1);
        assert_eq!(filtered[0].title, "Docs");

        assert!(check_tab_activation_allowed("Docs").is_ok());
        assert!(check_tab_activation_allowed("1Password Vault").unwrap_err().to_string().starts_with("blocked_window:"));
        assert!(check_tab_activation_allowed("Search (Incognito)").unwrap_err().to_string().starts_with("blocked_window:"));

        assert!(validate_tab_activation_guard(false, true, Some(42), 42, None).is_ok());
        assert!(validate_tab_activation_guard(true, true, Some(42), 42, None).unwrap_err().to_string().starts_with("cancelled:"));
        assert!(validate_tab_activation_guard(false, false, Some(42), 42, None).unwrap_err().to_string().starts_with("stale_target:"));
        assert!(validate_tab_activation_guard(false, true, Some(99), 42, None).unwrap_err().to_string().starts_with("stale_target:"));
        assert!(validate_tab_activation_guard(false, true, None, 42, None).unwrap_err().to_string().starts_with("stale_target:"));
        assert!(validate_tab_activation_guard(false, true, Some(42), 42, Some("blocked_private_window")).unwrap_err().to_string().starts_with("blocked_window:"));
    }
}
