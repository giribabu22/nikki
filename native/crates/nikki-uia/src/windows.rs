//! Clean-room Windows UI Automation backend backed by a dedicated
//! `COINIT_MULTITHREADED` COM worker thread.

use crate::types::{
    DEFAULT_OP_TIMEOUT_MS, GridCell, GridInfo, MAX_RICH_TEXT_CHARS, MODAL_SAFE_INVOKE_TIMEOUT_MS,
    PointHit, Rect, ScrollDirection, SetValueOps, TargetVerification, TextSelectionSnapshot,
    UiAction, UiLayer, UiNode, UiSnapshot, UiaActionResult, UiaError, WindowInfo,
    WindowPatternAction, WindowState, execute_set_value, is_default_secret_token,
    normalize_role_tag, run_with_invoke_timeout, validate_grid_coords, verify_live_target,
};
use std::collections::{HashMap, VecDeque};
use std::ffi::c_void;
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::mpsc::{self, SyncSender};
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use tokio::sync::oneshot;
use windows::Win32::Foundation::{BOOL, CloseHandle, HWND, LPARAM, POINT, RECT, RPC_E_CHANGED_MODE, WPARAM};
use windows::Win32::System::Com::{
    CLSCTX_INPROC_SERVER, COINIT_MULTITHREADED, CoCreateInstance, CoInitializeEx, CoUninitialize,
};
use windows::Win32::System::Ole::{SafeArrayAccessData, SafeArrayDestroy, SafeArrayGetLBound, SafeArrayGetUBound, SafeArrayUnaccessData};
use windows::Win32::System::Threading::{
    OpenProcess, PROCESS_NAME_WIN32, PROCESS_QUERY_LIMITED_INFORMATION, QueryFullProcessImageNameW,
};
use windows::Win32::UI::Accessibility::{
    CUIAutomation, IUIAutomation, IUIAutomationCacheRequest, IUIAutomationCondition,
    IUIAutomationElement, IUIAutomationElementArray, IUIAutomationExpandCollapsePattern,
    IUIAutomationGridItemPattern, IUIAutomationGridPattern, IUIAutomationInvokePattern,
    IUIAutomationLegacyIAccessiblePattern, IUIAutomationScrollPattern,
    IUIAutomationSelectionItemPattern, IUIAutomationTableItemPattern, IUIAutomationTextPattern,
    IUIAutomationTogglePattern, IUIAutomationTransformPattern, IUIAutomationValuePattern,
    IUIAutomationWindowPattern, ScrollAmount_LargeDecrement, ScrollAmount_LargeIncrement,
    ScrollAmount_NoAmount, TreeScope_Descendants, TreeScope_Element, UIA_AutomationIdPropertyId,
    UIA_DataGridControlTypeId, UIA_DataItemControlTypeId, UIA_HeaderControlTypeId,
    UIA_HeaderItemControlTypeId, UIA_ProgressBarControlTypeId, UIA_SpinnerControlTypeId,
    UIA_SplitButtonControlTypeId, UIA_StatusBarControlTypeId, UIA_ThumbControlTypeId,
    UIA_TitleBarControlTypeId, UIA_ToolTipControlTypeId,
    UIA_BoundingRectanglePropertyId, UIA_ButtonControlTypeId, UIA_CheckBoxControlTypeId,
    UIA_ComboBoxControlTypeId, UIA_ControlTypePropertyId, UIA_DocumentControlTypeId,
    UIA_EditControlTypeId, UIA_ExpandCollapseExpandCollapseStatePropertyId,
    UIA_ExpandCollapsePatternId, UIA_GridItemPatternId, UIA_GridPatternId,
    UIA_GroupControlTypeId, UIA_HasKeyboardFocusPropertyId,
    UIA_HelpTextPropertyId, UIA_HyperlinkControlTypeId, UIA_ImageControlTypeId,
    UIA_InvokePatternId, UIA_IsEnabledPropertyId, UIA_IsExpandCollapsePatternAvailablePropertyId,
    UIA_IsInvokePatternAvailablePropertyId, UIA_IsOffscreenPropertyId, UIA_IsPasswordPropertyId,
    UIA_IsScrollPatternAvailablePropertyId, UIA_IsSelectionItemPatternAvailablePropertyId,
    UIA_IsTogglePatternAvailablePropertyId, UIA_IsValuePatternAvailablePropertyId,
    UIA_LegacyIAccessiblePatternId, UIA_ListControlTypeId, UIA_ListItemControlTypeId,
    UIA_MenuBarControlTypeId, UIA_MenuControlTypeId, UIA_MenuItemControlTypeId,
    UIA_NamePropertyId, UIA_PaneControlTypeId, UIA_RadioButtonControlTypeId,
    UIA_RuntimeIdPropertyId, UIA_ScrollBarControlTypeId, UIA_ScrollPatternId, UIA_SelectionItemIsSelectedPropertyId,
    UIA_SelectionItemPatternId, UIA_SliderControlTypeId, UIA_TabControlTypeId,
    UIA_TabItemControlTypeId, UIA_TableControlTypeId, UIA_TableItemPatternId,
    UIA_TextControlTypeId, UIA_TextPatternId, UIA_TogglePatternId,
    UIA_ToggleToggleStatePropertyId, UIA_ToolBarControlTypeId, UIA_TransformPatternId,
    UIA_TreeControlTypeId, UIA_TreeItemControlTypeId, UIA_ValuePatternId, UIA_ValueValuePropertyId,
    UIA_WindowControlTypeId, UIA_WindowPatternId, WindowInteractionState_BlockedByModalWindow,
    WindowInteractionState_Closing, WindowInteractionState_NotResponding,
    WindowInteractionState_ReadyForUserInteraction, WindowInteractionState_Running,
    WindowVisualState_Maximized, WindowVisualState_Minimized, WindowVisualState_Normal,
};
use windows::Win32::UI::WindowsAndMessaging::{
    EnumChildWindows, EnumWindows, GA_ROOT, GetAncestor, GetClassNameW, GetForegroundWindow,
    GetWindowRect, GetWindowThreadProcessId, IsHungAppWindow, IsIconic, IsWindow, IsWindowVisible,
    IsZoomed, OBJID_CLIENT, SMTO_ABORTIFHUNG, SendMessageTimeoutW, WM_GETOBJECT, WM_GETTEXT,
    WindowFromPoint,
};
use windows_core::{AgileReference, BSTR, VARIANT};

mod reach;
mod scene;

pub use scene::{app_windows, root_owner, window_facts};

const WM_GETTEXT_TIMEOUT_MS: u32 = 30;
const WM_GETOBJECT_WAKE_TIMEOUT_MS: u32 = 40;
const WAKE_SETTLE_DELAY_MS: u64 = 30;
const WAKE_CACHE_CAPACITY: usize = 128;
const MAX_WAKE_TARGETS: usize = 4;
const MAX_WAKE_SCAN_CHILDREN: usize = 12;
const SPARSE_SNAPSHOT_THRESHOLD: usize = 3;
const COMMAND_QUEUE_BOUND: usize = 64;
const MAX_SNAPSHOT_DEPTH: usize = 24;
const MAX_SNAPSHOT_VISITED_MIN: usize = 200;
const MAX_SNAPSHOT_VISITED_MAX: usize = 2_000;
const MAX_QUERY_LIMIT: usize = 200;
const MAX_SECRET_EDIT_SCAN: i32 = 2_000;

/// Bounded LRU cache of `(hwnd, pid)` pairs that have already been sent a
/// bounded `WM_GETOBJECT` accessibility wakeup, preventing repeated wake
/// messages while ensuring recycled HWNDs from closed apps are re-woken.
struct WokenHwndCache {
    entries: VecDeque<(isize, u32)>,
    capacity: usize,
}

impl WokenHwndCache {
    fn new(capacity: usize) -> Self {
        let cap = capacity.max(1);
        Self {
            entries: VecDeque::with_capacity(cap),
            capacity: cap,
        }
    }

    fn contains(&self, hwnd: isize, pid: u32) -> bool {
        hwnd != 0 && pid != 0 && self.entries.contains(&(hwnd, pid))
    }

    /// Marks `(hwnd, pid)` as most recently woken. Returns `true` if newly
    /// inserted (or replacing a stale entry for a recycled `hwnd` with a
    /// different `pid`), or `false` if invalid (`0`) or already cached.
    fn mark_woken(&mut self, hwnd: isize, pid: u32) -> bool {
        if hwnd == 0 || pid == 0 {
            return false;
        }
        if let Some(pos) = self.entries.iter().position(|&entry| entry == (hwnd, pid)) {
            self.entries.remove(pos);
            self.entries.push_back((hwnd, pid));
            return false;
        }
        // Evict any stale entry for the same HWND owned by an earlier PID.
        self.entries.retain(|&(h, _)| h != hwnd);
        if self.entries.len() >= self.capacity {
            self.entries.pop_front();
        }
        self.entries.push_back((hwnd, pid));
        true
    }

    #[cfg(test)]
    fn len(&self) -> usize {
        self.entries.len()
    }
}

/// Returns `true` when `FindAllBuildCache` yielded zero matching descendants
/// and snapshot collection should fall back to `ControlViewWalker` DFS.
fn should_fallback_to_dfs(descendants_added: usize) -> bool {
    descendants_added == 0
}

/// Window classes known to host lazy Chromium/Electron/WebView2/Gecko
/// accessibility trees that expose their tree after `WM_GETOBJECT(OBJID_CLIENT)`.
fn is_lazy_a11y_window_class(class_name: &str) -> bool {
    matches!(
        class_name,
        "Chrome_WidgetWin_1"
            | "Chrome_WidgetWin_0"
            | "Chrome_RenderWidgetHostHWND"
            | "MozillaWindowClass"
    )
}

/// Pure-Rust wake gating predicate shared by snapshot and query paths.
fn should_attempt_a11y_wake(
    hwnd: isize,
    result_count: usize,
    sparse_threshold: usize,
    already_woken: bool,
) -> bool {
    hwnd != 0 && result_count <= sparse_threshold && !already_woken
}

/// RAII guard for COM initialization on a thread.
///
/// Only calls `CoUninitialize()` when `CoInitializeEx` returned `S_OK` or
/// `S_FALSE`; tolerates `RPC_E_CHANGED_MODE` without uninitializing an apartment
/// owned by the caller.
struct ComGuard {
    should_uninit: bool,
}

impl ComGuard {
    fn init_mta() -> Result<Self, UiaError> {
        let hr = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) };
        if hr.is_ok() {
            Ok(Self {
                should_uninit: true,
            })
        } else if hr == RPC_E_CHANGED_MODE {
            Ok(Self {
                should_uninit: false,
            })
        } else {
            Err(UiaError::Com(format!(
                "CoInitializeEx(COINIT_MULTITHREADED) failed: 0x{:08x}",
                hr.0 as u32
            )))
        }
    }
}

impl Drop for ComGuard {
    fn drop(&mut self) {
        if self.should_uninit {
            unsafe { CoUninitialize() };
        }
    }
}

/// Worker state owning all COM interfaces.
///
/// `_com: ComGuard` MUST remain the LAST field so every COM interface pointer
/// is dropped before `CoUninitialize()` runs.
struct WorkerState {
    automation: IUIAutomation,
    cache_request: IUIAutomationCacheRequest,
    onscreen_condition: IUIAutomationCondition,
    secret_cache_request: IUIAutomationCacheRequest,
    secret_condition: IUIAutomationCondition,
    elements: HashMap<String, IUIAutomationElement>,
    woken_hwnds: WokenHwndCache,
    next_id: u64,
    _com: ComGuard,
}

impl WorkerState {
    fn new() -> Result<Self, UiaError> {
        let com = ComGuard::init_mta()?;
        let automation: IUIAutomation =
            unsafe { CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER) }
                .map_err(|e| UiaError::Com(format!("CoCreateInstance(CUIAutomation) failed: {e}")))?;
        let cache_request = build_cache_request(&automation)?;
        let onscreen_condition = unsafe {
            let not_offscreen = VARIANT::from(false);
            automation.CreatePropertyCondition(UIA_IsOffscreenPropertyId, &not_offscreen)
        }
        .map_err(|e| UiaError::Com(format!("CreatePropertyCondition(IsOffscreen) failed: {e}")))?;
        let secret_cache_request = build_secret_cache_request(&automation)?;
        let secret_condition = build_secret_condition(&automation)?;
        Ok(Self {
            automation,
            cache_request,
            onscreen_condition,
            secret_cache_request,
            secret_condition,
            elements: HashMap::new(),
            woken_hwnds: WokenHwndCache::new(WAKE_CACHE_CAPACITY),
            next_id: 1,
            _com: com,
        })
    }

    /// Sends bounded `WM_GETOBJECT(OBJID_CLIENT)` with `SMTO_ABORTIFHUNG` (~40ms)
    /// to lazy Chromium/Electron/WebView2/Gecko window and child render HWNDs.
    ///
    /// Returns `true` if at least one matching target was newly woken and the
    /// caller should retry its snapshot/query after a short settle delay.
    fn try_wake_lazy_a11y(&mut self, uia_hwnd: isize, result_count: usize, threshold: usize) -> bool {
        if !is_valid_hwnd(uia_hwnd) {
            return false;
        }
        let pid = read_window_pid(to_hwnd(uia_hwnd));
        if pid == 0
            || !should_attempt_a11y_wake(
                uia_hwnd,
                result_count,
                threshold,
                self.woken_hwnds.contains(uia_hwnd, pid),
            )
        {
            return false;
        }

        let targets = collect_lazy_a11y_wake_targets(uia_hwnd);
        if targets.is_empty() {
            return false;
        }

        // Record before retry so subsequent calls never spam WM_GETOBJECT on this (HWND, PID).
        self.woken_hwnds.mark_woken(uia_hwnd, pid);

        let mut sent_any = false;
        for target in targets {
            sent_any |= send_wm_getobject_wake(target, WM_GETOBJECT_WAKE_TIMEOUT_MS);
        }
        if sent_any {
            std::thread::sleep(Duration::from_millis(WAKE_SETTLE_DELAY_MS));
        }
        sent_any
    }

    fn collect_snapshot_nodes(
        &mut self,
        root_elem: IUIAutomationElement,
        cap: usize,
        visit_cap: usize,
    ) -> Result<Vec<UiNode>, UiaError> {
        self.reset_cache();
        let mut nodes = Vec::new();

        // Fast path: single FindAllBuildCache call filtered to on-screen descendants.
        if let Some(mut root_node) = extract_cached_node(&root_elem)
            && should_keep_snapshot_node(&root_node)
        {
            root_node.id = self.store_element(root_elem.clone());
            nodes.push(root_node);
        }

        let used_findall = if nodes.len() < cap {
            match unsafe {
                root_elem.FindAllBuildCache(
                    TreeScope_Descendants,
                    &self.onscreen_condition,
                    &self.cache_request,
                )
            } {
                Ok(arr) => {
                    let len = unsafe { arr.Length() }.unwrap_or(0).max(0) as usize;
                    if len > 0 {
                        let before_descendants = nodes.len();
                        let scan_cap = len.min(visit_cap);
                        for idx in 0..scan_cap {
                            if nodes.len() >= cap {
                                break;
                            }
                            let Ok(elem) = (unsafe { arr.GetElement(idx as i32) }) else {
                                continue;
                            };
                            if let Some(mut node) = extract_cached_node(&elem)
                                && should_keep_snapshot_node(&node)
                            {
                                node.id = self.store_element(elem);
                                nodes.push(node);
                            }
                        }
                        !should_fallback_to_dfs(nodes.len().saturating_sub(before_descendants))
                    } else {
                        false
                    }
                }
                Err(_) => false,
            }
        } else {
            true
        };

        // Fallback: ControlViewWalker DFS if FindAllBuildCache errored or yielded no nodes.
        if !used_findall {
            self.reset_cache();
            nodes.clear();
            let walker = unsafe { self.automation.ControlViewWalker() }
                .map_err(|e| UiaError::Com(format!("ControlViewWalker failed: {e}")))?;
            let mut visited = 0usize;
            let mut stack: Vec<(IUIAutomationElement, usize)> = vec![(root_elem, 0)];

            while let Some((elem, depth)) = stack.pop() {
                if nodes.len() >= cap || visited >= visit_cap {
                    break;
                }
                visited += 1;

                let node_opt = extract_cached_node(&elem);
                if let Some(mut node) = node_opt {
                    let keep = should_keep_snapshot_node(&node);
                    if keep {
                        node.id = self.store_element(elem.clone());
                        nodes.push(node);
                    }
                }

                if depth >= MAX_SNAPSHOT_DEPTH || nodes.len() >= cap || visited >= visit_cap {
                    continue;
                }

                let mut children = Vec::new();
                let mut cur = unsafe {
                    walker.GetFirstChildElementBuildCache(&elem, &self.cache_request)
                }
                .ok();
                let mut sibling_count = 0usize;
                while let Some(child) = cur {
                    children.push(child.clone());
                    sibling_count += 1;
                    if sibling_count >= 128 {
                        break;
                    }
                    cur = unsafe {
                        walker.GetNextSiblingElementBuildCache(&child, &self.cache_request)
                    }
                    .ok();
                }
                for child in children.into_iter().rev() {
                    stack.push((child, depth + 1));
                }
            }
        }

        Ok(nodes)
    }

    fn collect_query_controls(
        &mut self,
        root_elem: &IUIAutomationElement,
        condition: &IUIAutomationCondition,
        role_filter: &[String],
        hint_low: Option<&str>,
        cap: usize,
    ) -> Result<Vec<UiNode>, UiaError> {
        self.reset_cache();
        let arr = unsafe {
            root_elem.FindAllBuildCache(TreeScope_Descendants, condition, &self.cache_request)
        }
        .map_err(|e| UiaError::Com(format!("FindAllBuildCache failed: {e}")))?;

        let len = unsafe { arr.Length() }.unwrap_or(0).max(0) as usize;
        let mut results = Vec::new();
        for idx in 0..len {
            if results.len() >= cap {
                break;
            }
            let Ok(elem) = (unsafe { arr.GetElement(idx as i32) }) else {
                continue;
            };
            let Some(mut node) = extract_cached_node(&elem) else {
                continue;
            };
            if node.rect.is_empty() && !node.has_focus {
                continue;
            }
            if !role_filter.is_empty() && !role_filter.iter().any(|r| r == &node.role) {
                continue;
            }
            if let Some(hint) = hint_low {
                let name_matches = !node.is_protected && node.name.to_ascii_lowercase().contains(hint);
                let aid_matches =
                    !node.is_protected && node.automation_id.to_ascii_lowercase().contains(hint);
                if !name_matches && !aid_matches {
                    continue;
                }
            }
            node.id = self.store_element(elem);
            results.push(node);
        }
        Ok(results)
    }

    fn reset_cache(&mut self) {
        self.elements.clear();
        self.next_id = 1;
    }

    fn store_element(&mut self, elem: IUIAutomationElement) -> String {
        let id = format!("e{}", self.next_id);
        self.next_id = self.next_id.saturating_add(1);
        self.elements.insert(id.clone(), elem);
        id
    }

    fn get_element(&self, element_id: &str) -> Option<IUIAutomationElement> {
        self.elements.get(element_id).cloned()
    }

    fn handle_snapshot(&mut self, hwnd_raw: isize, max_nodes: usize) -> Result<UiSnapshot, UiaError> {
        self.reset_cache();
        let fg_hwnd = unsafe { GetForegroundWindow() }.0 as isize;
        let target_hwnd = if hwnd_raw == 0 { fg_hwnd } else { hwnd_raw };
        if target_hwnd == 0 || !is_valid_hwnd(target_hwnd) {
            return Ok(UiSnapshot {
                window: WindowInfo::default(),
                open_windows: enumerate_visible_windows(),
                nodes: Vec::new(),
                captured_ms: now_epoch_ms(),
                is_sparse: true,
            });
        }

        let window = window_info_from_hwnd(target_hwnd, target_hwnd == fg_hwnd);
        let uia_hwnd = unwrap_uwp_core_window(target_hwnd, &window);
        let root_elem = unsafe {
            self.automation
                .ElementFromHandleBuildCache(to_hwnd(uia_hwnd), &self.cache_request)
        }
        .map_err(|e| UiaError::Com(format!("ElementFromHandleBuildCache failed: {e}")))?;

        let cap = max_nodes.clamp(1, 500);
        let visit_cap = (cap.saturating_mul(12)).clamp(MAX_SNAPSHOT_VISITED_MIN, MAX_SNAPSHOT_VISITED_MAX);
        let mut nodes = self.collect_snapshot_nodes(root_elem, cap, visit_cap)?;

        // Automatically wake lazy Chromium/Electron/WebView2/Gecko accessibility
        // trees once per HWND when the snapshot comes back sparse.
        if self.try_wake_lazy_a11y(uia_hwnd, nodes.len(), SPARSE_SNAPSHOT_THRESHOLD)
            && let Ok(fresh_root) = unsafe {
                self.automation
                    .ElementFromHandleBuildCache(to_hwnd(uia_hwnd), &self.cache_request)
            }
        {
            nodes = self.collect_snapshot_nodes(fresh_root, cap, visit_cap)?;
        }

        let is_sparse = nodes.len() <= SPARSE_SNAPSHOT_THRESHOLD;
        Ok(UiSnapshot {
            window,
            open_windows: enumerate_visible_windows(),
            nodes,
            captured_ms: now_epoch_ms(),
            is_sparse,
        })
    }

    fn children(&self, elem: &IUIAutomationElement) -> Vec<IUIAutomationElement> {
        let Ok(walker) = (unsafe { self.automation.ControlViewWalker() }) else {
            return Vec::new();
        };
        let mut out = Vec::new();
        let mut cur = unsafe { walker.GetFirstChildElementBuildCache(elem, &self.cache_request) }.ok();
        while let Some(child) = cur {
            cur = unsafe { walker.GetNextSiblingElementBuildCache(&child, &self.cache_request) }.ok();
            out.push(child);
            if out.len() >= MAX_PAGE_SIBLINGS {
                break;
            }
        }
        out
    }

    fn handle_read_page(&mut self, hwnd: isize, max_nodes: usize) -> Result<Option<crate::types::PageSnapshot>, UiaError> {
        self.reset_cache();
        if !is_valid_hwnd(hwnd) {
            return Ok(None);
        }
        let root = unsafe { self.automation.ElementFromHandleBuildCache(to_hwnd(hwnd), &self.cache_request) }
            .map_err(|e| UiaError::Com(format!("ElementFromHandleBuildCache failed: {e}")))?;
        let mut queue = std::collections::VecDeque::from([(root, 0usize)]);
        let mut page: Option<(IUIAutomationElement, UiNode)> = None;
        let mut visited = 0usize;
        while let Some((elem, depth)) = queue.pop_front() {
            visited += 1;
            if visited > MAX_PAGE_CHROME_VISITED {
                break;
            }
            if depth > 0 {
                let Some(node) = extract_cached_node(&elem) else { continue };
                if node.role == "doc" {
                    let area = |r: &Rect| i64::from(r.right - r.left) * i64::from(r.bottom - r.top);
                    if page.as_ref().is_none_or(|(_, best)| area(&node.rect) > area(&best.rect)) {
                        page = Some((elem, node));
                    }
                    continue;
                }
            }
            if depth < MAX_SNAPSHOT_DEPTH {
                queue.extend(self.children(&elem).into_iter().map(|c| (c, depth + 1)));
            }
        }
        let Some((document, doc)) = page else {
            return Ok(None);
        };
        let started = std::time::Instant::now();
        let mut nodes: Vec<UiNode> = Vec::new();
        let mut truncated = false;
        let mut stack: Vec<(IUIAutomationElement, usize)> = self.children(&document).into_iter().rev().map(|c| (c, 1)).collect();
        while let Some((elem, depth)) = stack.pop() {
            if nodes.len() >= max_nodes || started.elapsed() > MAX_PAGE_WALK {
                truncated = true;
                break;
            }
            let rect = unsafe { elem.CachedBoundingRectangle() }.map(win_rect_to_rect).unwrap_or_default();
            if !rect.is_empty() && !overlaps(&rect, &doc.rect) {
                continue;
            }
            let mut wrapped = false;
            if let Some(mut node) = extract_cached_node(&elem)
                && is_page_content(&node)
                && nodes.last().is_none_or(|last| last.name != node.name || node.role != "text")
            {
                wrapped = matches!(node.role.as_str(), "link" | "btn" | "opt" | "tab" | "menu") && !node.name.trim().is_empty();
                node.id = self.store_element(elem.clone());
                nodes.push(node);
            }
            if depth < MAX_PAGE_DEPTH && !wrapped {
                stack.extend(self.children(&elem).into_iter().rev().map(|c| (c, depth + 1)));
            }
        }
        Ok(Some(crate::types::PageSnapshot {
            url: doc.value.clone().unwrap_or_default(),
            title: doc.name.clone(),
            rect: doc.rect,
            nodes,
            truncated,
        }))
    }

    fn handle_query_controls(
        &mut self,
        hwnd_raw: isize,
        roles: &[String],
        name_hint: Option<&str>,
        limit: usize,
    ) -> Result<Vec<UiNode>, UiaError> {
        self.reset_cache();
        let fg_hwnd = unsafe { GetForegroundWindow() }.0 as isize;
        let target_hwnd = if hwnd_raw == 0 { fg_hwnd } else { hwnd_raw };
        if target_hwnd == 0 || !is_valid_hwnd(target_hwnd) {
            return Ok(Vec::new());
        }

        let info = window_info_from_hwnd(target_hwnd, target_hwnd == fg_hwnd);
        let uia_hwnd = unwrap_uwp_core_window(target_hwnd, &info);
        let root_elem = unsafe {
            self.automation
                .ElementFromHandle(to_hwnd(uia_hwnd))
        }
        .map_err(|e| UiaError::Com(format!("ElementFromHandle failed: {e}")))?;

        let condition = build_role_condition(&self.automation, roles)?;
        let cap = limit.clamp(1, MAX_QUERY_LIMIT);
        let hint_low = name_hint
            .map(|h| h.trim().to_ascii_lowercase())
            .filter(|h| !h.is_empty());
        let role_filter: Vec<String> = roles.iter().map(|r| normalize_role_tag(r)).collect();

        let mut results = self.collect_query_controls(
            &root_elem,
            &condition,
            &role_filter,
            hint_low.as_deref(),
            cap,
        )?;

        if self.try_wake_lazy_a11y(uia_hwnd, results.len(), 0)
            && let Ok(fresh_root) = unsafe { self.automation.ElementFromHandle(to_hwnd(uia_hwnd)) }
        {
            results = self.collect_query_controls(
                &fresh_root,
                &condition,
                &role_filter,
                hint_low.as_deref(),
                cap,
            )?;
        }
        Ok(results)
    }

    fn handle_has_secret_control(&self, hwnd_raw: isize) -> Result<bool, UiaError> {
        if hwnd_raw == 0 || !is_valid_hwnd(hwnd_raw) {
            return Err(UiaError::StaleTarget("Window handle is invalid.".to_string()));
        }
        let info = window_info_from_hwnd(hwnd_raw, false);
        let uia_hwnd = unwrap_uwp_core_window(hwnd_raw, &info);
        let root_elem = unsafe {
            self.automation.ElementFromHandle(to_hwnd(uia_hwnd))
        }
        .map_err(|e| UiaError::Com(format!("ElementFromHandle failed: {e}")))?;

        // Single combined FindAllBuildCache scan: (IsPassword == true) OR (ControlType == Edit).
        // Fails closed (Ok(true)) if count exceeds MAX_SECRET_EDIT_SCAN or on COM errors (Err).
        let matches = unsafe {
            root_elem.FindAllBuildCache(
                TreeScope_Descendants,
                &self.secret_condition,
                &self.secret_cache_request,
            )
        }
        .map_err(|e| UiaError::Com(format!("FindAllBuildCache(secret) failed: {e}")))?;
        let len = unsafe { matches.Length() }
            .map_err(|e| UiaError::Com(format!("Length(secret) failed: {e}")))?;
        if len > MAX_SECRET_EDIT_SCAN {
            return Ok(true);
        }
        for i in 0..len {
            let elem = unsafe { matches.GetElement(i) }
                .map_err(|e| UiaError::Com(format!("GetElement(secret) failed: {e}")))?;
            if unsafe { elem.CachedIsPassword() }
                .map(|b| b.as_bool())
                .unwrap_or(false)
            {
                return Ok(true);
            }
            let name = unsafe { elem.CachedName() }
                .map(|b| b.to_string())
                .unwrap_or_default();
            let auto_id = unsafe { elem.CachedAutomationId() }
                .map(|b| b.to_string())
                .unwrap_or_default();
            if is_default_secret_token(&name) || is_default_secret_token(&auto_id) {
                return Ok(true);
            }
        }
        Ok(false)
    }

    fn handle_query_focused(&mut self) -> Result<Option<UiNode>, UiaError> {
        let elem = match unsafe { self.automation.GetFocusedElementBuildCache(&self.cache_request) } {
            Ok(el) => el,
            Err(_) => return Ok(None),
        };
        let Some(mut node) = extract_cached_node(&elem) else {
            return Ok(None);
        };
        node.has_focus = true;
        node.id = self.store_element(elem);
        Ok(Some(node))
    }

    fn handle_element_from_point(&mut self, x: i32, y: i32) -> Result<Option<PointHit>, UiaError> {
        let pt = POINT { x, y };
        let child_hwnd = unsafe { WindowFromPoint(pt) };
        if child_hwnd.0.is_null() {
            return Ok(None);
        }
        let root_hwnd = unsafe { GetAncestor(child_hwnd, GA_ROOT) };
        let hwnd = if !root_hwnd.0.is_null() {
            root_hwnd.0 as isize
        } else {
            child_hwnd.0 as isize
        };
        let elem = match unsafe { self.automation.ElementFromPointBuildCache(pt, &self.cache_request) } {
            Ok(el) => el,
            Err(_) => return Ok(None),
        };
        let ct = cached_i32(&elem, UIA_ControlTypePropertyId).unwrap_or(0);
        let control_type = control_type_to_name(ct).to_string();
        let role = control_type_to_role(ct).to_string();
        let rect = unsafe { elem.CachedBoundingRectangle() }
            .map(win_rect_to_rect)
            .unwrap_or_default();
        let is_enabled = cached_bool(&elem, UIA_IsEnabledPropertyId);
        let is_pw = cached_bool(&elem, UIA_IsPasswordPropertyId);
        let raw_name = cached_string(&elem, UIA_NamePropertyId).unwrap_or_default();
        let raw_aid = cached_string(&elem, UIA_AutomationIdPropertyId).unwrap_or_default();
        let is_protected = is_pw || is_default_secret_token(&raw_name) || is_default_secret_token(&raw_aid);
        let runtime_id = read_runtime_id(&elem);
        Ok(Some(PointHit {
            hwnd,
            control_type,
            role,
            runtime_id,
            rect,
            is_enabled,
            is_protected,
        }))
    }

    fn handle_verify_target(
        &self,
        element_id: &str,
        expected_role: &str,
        expected_name: &str,
        expected_rect: Rect,
    ) -> Result<TargetVerification, UiaError> {
        let Some(elem) = self.get_element(element_id) else {
            return Ok(TargetVerification::NotCached);
        };

        let live_ct = unsafe { elem.CurrentControlType() }.map_err(|e| {
            UiaError::StaleTarget(format!("element no longer accessible: {e}"))
        })?;
        let live_role = control_type_to_role(live_ct.0).to_string();
        let live_name = unsafe { elem.CurrentName() }
            .map(|b| b.to_string())
            .unwrap_or_default();
        let live_aid = unsafe { elem.CurrentAutomationId() }
            .map(|b| b.to_string())
            .unwrap_or_default();
        let live_rect = unsafe { elem.CurrentBoundingRectangle() }
            .map(win_rect_to_rect)
            .unwrap_or_default();
        let live_enabled = unsafe { elem.CurrentIsEnabled() }
            .map(|b| b.as_bool())
            .unwrap_or(false);
        let live_offscreen = reach::out_of_view(&elem);
        let live_password = unsafe { elem.CurrentIsPassword() }
            .map(|b| b.as_bool())
            .unwrap_or(false);

        Ok(verify_live_target(
            expected_role,
            expected_name,
            expected_rect,
            &live_role,
            &live_name,
            &live_aid,
            live_rect,
            live_enabled,
            live_offscreen,
            live_password,
            is_default_secret_token,
        ))
    }

    fn handle_invoke(&self, element_id: &str) -> Result<UiaActionResult, UiaError> {
        let elem = self
            .get_element(element_id)
            .ok_or_else(|| UiaError::StaleTarget("element not cached".to_string()))?;
        let center = unsafe { elem.CurrentBoundingRectangle() }
            .ok()
            .map(win_rect_to_rect)
            .filter(|r| !r.is_empty())
            .map(|r| r.center());

        let agile = AgileReference::new(&elem)
            .map_err(|e| UiaError::Com(format!("failed to create agile reference: {e}")))?;
        let mut res = run_with_invoke_timeout(
            Duration::from_millis(MODAL_SAFE_INVOKE_TIMEOUT_MS),
            move || {
                let _com = ComGuard::init_mta()?;
                let elem = agile
                    .resolve()
                    .map_err(|e| UiaError::Com(format!("failed to resolve agile reference: {e}")))?;
                invoke_with_fallback(&elem)
            },
        )?;
        if res.center.is_none() {
            res.center = center;
        }
        Ok(res)
    }

    fn handle_set_value(&self, element_id: &str, value: &str) -> Result<UiaActionResult, UiaError> {
        let elem = self
            .get_element(element_id)
            .ok_or_else(|| UiaError::StaleTarget("element not cached".to_string()))?;

        // Defense-in-depth: refuse to write values into password/secret controls.
        let is_pw = unsafe { elem.CurrentIsPassword() }
            .map(|b| b.as_bool())
            .unwrap_or(false);
        let name = unsafe { elem.CurrentName() }
            .map(|b| b.to_string())
            .unwrap_or_default();
        let aid = unsafe { elem.CurrentAutomationId() }
            .map(|b| b.to_string())
            .unwrap_or_default();
        if is_pw || is_default_secret_token(&name) || is_default_secret_token(&aid) {
            return Err(UiaError::ProtectedField);
        }

        let ops = LiveValueOps { elem: &elem };
        let mut res = execute_set_value(&ops, value)?;
        if res.used_pattern {
            res.center = unsafe { elem.CurrentBoundingRectangle() }
                .ok()
                .map(win_rect_to_rect)
                .filter(|r| !r.is_empty())
                .map(|r| r.center());
        }
        Ok(res)
    }

    fn handle_toggle(&self, element_id: &str) -> Result<UiaActionResult, UiaError> {
        let elem = self
            .get_element(element_id)
            .ok_or_else(|| UiaError::StaleTarget("element not cached".to_string()))?;
        let Ok(pat) = (unsafe { elem.GetCurrentPatternAs::<IUIAutomationTogglePattern>(UIA_TogglePatternId) }) else {
            return Ok(unavailable_result("TogglePattern is unavailable on this element."));
        };
        unsafe { pat.Toggle() }
            .map_err(|e| UiaError::Com(format!("TogglePattern::Toggle failed: {e}")))?;
        Ok(UiaActionResult {
            used_pattern: true,
            message: "Toggled element via TogglePattern.".to_string(),
            center: live_center(&elem),
        })
    }

    fn handle_select(&self, element_id: &str) -> Result<UiaActionResult, UiaError> {
        let elem = self
            .get_element(element_id)
            .ok_or_else(|| UiaError::StaleTarget("element not cached".to_string()))?;
        let Ok(pat) = (unsafe {
            elem.GetCurrentPatternAs::<IUIAutomationSelectionItemPattern>(UIA_SelectionItemPatternId)
        }) else {
            return Ok(unavailable_result(
                "SelectionItemPattern is unavailable on this element.",
            ));
        };
        unsafe { pat.Select() }
            .map_err(|e| UiaError::Com(format!("SelectionItemPattern::Select failed: {e}")))?;
        Ok(UiaActionResult {
            used_pattern: true,
            message: "Selected element via SelectionItemPattern.".to_string(),
            center: live_center(&elem),
        })
    }

    fn handle_expand(&self, element_id: &str, expand: bool) -> Result<UiaActionResult, UiaError> {
        let elem = self
            .get_element(element_id)
            .ok_or_else(|| UiaError::StaleTarget("element not cached".to_string()))?;
        let Ok(pat) = (unsafe {
            elem.GetCurrentPatternAs::<IUIAutomationExpandCollapsePattern>(
                UIA_ExpandCollapsePatternId,
            )
        }) else {
            return Ok(unavailable_result(
                "ExpandCollapsePattern is unavailable on this element.",
            ));
        };
        if expand {
            unsafe { pat.Expand() }
                .map_err(|e| UiaError::Com(format!("ExpandCollapsePattern::Expand failed: {e}")))?;
        } else {
            unsafe { pat.Collapse() }.map_err(|e| {
                UiaError::Com(format!("ExpandCollapsePattern::Collapse failed: {e}"))
            })?;
        }
        Ok(UiaActionResult {
            used_pattern: true,
            message: if expand {
                "Expanded element via ExpandCollapsePattern.".to_string()
            } else {
                "Collapsed element via ExpandCollapsePattern.".to_string()
            },
            center: live_center(&elem),
        })
    }

    fn handle_focus(&self, element_id: &str) -> Result<UiaActionResult, UiaError> {
        let elem = self
            .get_element(element_id)
            .ok_or_else(|| UiaError::StaleTarget("element not cached".to_string()))?;
        match unsafe { elem.SetFocus() } {
            Ok(()) => Ok(UiaActionResult {
                used_pattern: true,
                message: "Focused element via SetFocus.".to_string(),
                center: live_center(&elem),
            }),
            Err(e) => Ok(unavailable_result(&format!("SetFocus failed: {e}"))),
        }
    }

    fn handle_scroll(
        &self,
        element_id: &str,
        direction: ScrollDirection,
    ) -> Result<UiaActionResult, UiaError> {
        let elem = self
            .get_element(element_id)
            .ok_or_else(|| UiaError::StaleTarget("element not cached".to_string()))?;
        let Ok(pat) = (unsafe { elem.GetCurrentPatternAs::<IUIAutomationScrollPattern>(UIA_ScrollPatternId) }) else {
            return Ok(unavailable_result("ScrollPattern is unavailable on this element."));
        };
        let (horiz, vert) = match direction {
            ScrollDirection::Up => (ScrollAmount_NoAmount, ScrollAmount_LargeDecrement),
            ScrollDirection::Down => (ScrollAmount_NoAmount, ScrollAmount_LargeIncrement),
            ScrollDirection::Left => (ScrollAmount_LargeDecrement, ScrollAmount_NoAmount),
            ScrollDirection::Right => (ScrollAmount_LargeIncrement, ScrollAmount_NoAmount),
        };
        unsafe { pat.Scroll(horiz, vert) }
            .map_err(|e| UiaError::Com(format!("ScrollPattern::Scroll failed: {e}")))?;
        Ok(UiaActionResult {
            used_pattern: true,
            message: format!("Scrolled element {direction} via ScrollPattern."),
            center: live_center(&elem),
        })
    }

    fn handle_grid_info(&self, element_id: &str) -> Result<GridInfo, UiaError> {
        let elem = self
            .get_element(element_id)
            .ok_or_else(|| UiaError::StaleTarget("element not cached".to_string()))?;
        let pat = unsafe {
            elem.GetCurrentPatternAs::<IUIAutomationGridPattern>(UIA_GridPatternId)
        }
        .map_err(|_| UiaError::PatternUnavailable("GridPattern is unavailable on this element.".into()))?;
        let row_count = unsafe { pat.CurrentRowCount() }
            .map_err(|e| UiaError::Com(format!("GridPattern::CurrentRowCount failed: {e}")))?
            .max(0);
        let column_count = unsafe { pat.CurrentColumnCount() }
            .map_err(|e| UiaError::Com(format!("GridPattern::CurrentColumnCount failed: {e}")))?
            .max(0);
        Ok(GridInfo { row_count, column_count })
    }

    fn handle_grid_cell(
        &self,
        element_id: &str,
        row: i32,
        column: i32,
    ) -> Result<GridCell, UiaError> {
        let elem = self
            .get_element(element_id)
            .ok_or_else(|| UiaError::StaleTarget("element not cached".to_string()))?;
        let container_protected = element_is_protected(&elem);
        let pat = unsafe {
            elem.GetCurrentPatternAs::<IUIAutomationGridPattern>(UIA_GridPatternId)
        }
        .map_err(|_| UiaError::PatternUnavailable("GridPattern is unavailable on this element.".into()))?;
        let row_count = unsafe { pat.CurrentRowCount() }
            .map_err(|e| UiaError::Com(format!("GridPattern::CurrentRowCount failed: {e}")))?
            .max(0);
        let column_count = unsafe { pat.CurrentColumnCount() }
            .map_err(|e| UiaError::Com(format!("GridPattern::CurrentColumnCount failed: {e}")))?
            .max(0);
        validate_grid_coords(row, column, row_count, column_count)?;
        let item = unsafe { pat.GetItem(row, column) }
            .map_err(|e| UiaError::Com(format!("GridPattern::GetItem failed: {e}")))?;

        let is_protected = container_protected || element_is_protected(&item);
        let (row_span, column_span) = unsafe {
            item.GetCurrentPatternAs::<IUIAutomationGridItemPattern>(UIA_GridItemPatternId)
        }
        .map(|gp| {
            let rs = unsafe { gp.CurrentRowSpan() }.unwrap_or(1).max(1);
            let cs = unsafe { gp.CurrentColumnSpan() }.unwrap_or(1).max(1);
            (rs, cs)
        })
        .unwrap_or((1, 1));

        let (row_headers, column_headers) = if is_protected {
            (Vec::new(), Vec::new())
        } else {
            unsafe {
                item.GetCurrentPatternAs::<IUIAutomationTableItemPattern>(UIA_TableItemPatternId)
            }
            .map(|tp| {
                let rh = unsafe { tp.GetCurrentRowHeaderItems() }
                    .ok()
                    .map(|arr| read_header_names(&arr))
                    .unwrap_or_default();
                let ch = unsafe { tp.GetCurrentColumnHeaderItems() }
                    .ok()
                    .map(|arr| read_header_names(&arr))
                    .unwrap_or_default();
                (rh, ch)
            })
            .unwrap_or_default()
        };

        let text = if is_protected {
            None
        } else {
            let val_text = unsafe {
                item.GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId)
            }
            .ok()
            .and_then(|vp| unsafe { vp.CurrentValue() }.ok())
            .map(|b| b.to_string())
            .filter(|s| !s.is_empty());
            let name_text = unsafe { item.CurrentName() }
                .ok()
                .map(|b| b.to_string())
                .filter(|s| !s.is_empty());
            let raw = val_text.or(name_text);
            raw.map(|s| s.chars().take(MAX_RICH_TEXT_CHARS).collect::<String>())
        };

        Ok(GridCell {
            row,
            column,
            text,
            row_span,
            column_span,
            row_headers,
            column_headers,
            is_protected,
        })
    }

    fn handle_window_state(&self, element_id: &str) -> Result<WindowState, UiaError> {
        let elem = self
            .get_element(element_id)
            .ok_or_else(|| UiaError::StaleTarget("element not cached".to_string()))?;
        let pat = unsafe {
            elem.GetCurrentPatternAs::<IUIAutomationWindowPattern>(UIA_WindowPatternId)
        }
        .map_err(|_| UiaError::PatternUnavailable("WindowPattern is unavailable on this element.".into()))?;
        let can_maximize = unsafe { pat.CurrentCanMaximize() }.map(|b| b.as_bool()).unwrap_or(false);
        let can_minimize = unsafe { pat.CurrentCanMinimize() }.map(|b| b.as_bool()).unwrap_or(false);
        let is_modal = unsafe { pat.CurrentIsModal() }.map(|b| b.as_bool()).unwrap_or(false);
        let is_topmost = unsafe { pat.CurrentIsTopmost() }.map(|b| b.as_bool()).unwrap_or(false);
        let visual_state = match unsafe { pat.CurrentWindowVisualState() } {
            Ok(s) if s == WindowVisualState_Normal => "normal",
            Ok(s) if s == WindowVisualState_Maximized => "maximized",
            Ok(s) if s == WindowVisualState_Minimized => "minimized",
            _ => "unknown",
        }
        .to_string();
        let interaction_state = match unsafe { pat.CurrentWindowInteractionState() } {
            Ok(s) if s == WindowInteractionState_Running => "running",
            Ok(s) if s == WindowInteractionState_Closing => "closing",
            Ok(s) if s == WindowInteractionState_ReadyForUserInteraction => "ready",
            Ok(s) if s == WindowInteractionState_BlockedByModalWindow => "blocked_by_modal",
            Ok(s) if s == WindowInteractionState_NotResponding => "not_responding",
            _ => "unknown",
        }
        .to_string();
        Ok(WindowState {
            can_maximize,
            can_minimize,
            is_modal,
            is_topmost,
            visual_state,
            interaction_state,
        })
    }

    fn handle_window_action(
        &self,
        element_id: &str,
        action: WindowPatternAction,
    ) -> Result<UiaActionResult, UiaError> {
        let elem = self
            .get_element(element_id)
            .ok_or_else(|| UiaError::StaleTarget("element not cached".to_string()))?;
        match action {
            WindowPatternAction::Close => {
                let pat = unsafe {
                    elem.GetCurrentPatternAs::<IUIAutomationWindowPattern>(UIA_WindowPatternId)
                }
                .map_err(|_| {
                    UiaError::PatternUnavailable("WindowPattern is unavailable on this element.".into())
                })?;
                unsafe { pat.Close() }
                    .map_err(|e| UiaError::Com(format!("WindowPattern::Close failed: {e}")))?;
                Ok(UiaActionResult {
                    used_pattern: true,
                    message: "Closed window via UIA WindowPattern.".into(),
                    center: None,
                })
            }
            WindowPatternAction::Minimize | WindowPatternAction::Maximize | WindowPatternAction::Restore => {
                let pat = unsafe {
                    elem.GetCurrentPatternAs::<IUIAutomationWindowPattern>(UIA_WindowPatternId)
                }
                .map_err(|_| {
                    UiaError::PatternUnavailable("WindowPattern is unavailable on this element.".into())
                })?;
                let (state, label) = match action {
                    WindowPatternAction::Minimize => (WindowVisualState_Minimized, "minimized"),
                    WindowPatternAction::Maximize => (WindowVisualState_Maximized, "maximized"),
                    WindowPatternAction::Restore => (WindowVisualState_Normal, "restored"),
                    _ => unreachable!(),
                };
                unsafe { pat.SetWindowVisualState(state) }.map_err(|e| {
                    UiaError::Com(format!("WindowPattern::SetWindowVisualState failed: {e}"))
                })?;
                Ok(UiaActionResult {
                    used_pattern: true,
                    message: format!("Window {label} via UIA WindowPattern."),
                    center: live_center(&elem),
                })
            }
            WindowPatternAction::Move { x, y } => {
                let pat = unsafe {
                    elem.GetCurrentPatternAs::<IUIAutomationTransformPattern>(UIA_TransformPatternId)
                }
                .map_err(|_| {
                    UiaError::PatternUnavailable("TransformPattern is unavailable on this element.".into())
                })?;
                unsafe { pat.Move(f64::from(x), f64::from(y)) }
                    .map_err(|e| UiaError::Com(format!("TransformPattern::Move failed: {e}")))?;
                Ok(UiaActionResult {
                    used_pattern: true,
                    message: format!("Moved window to ({x}, {y}) via UIA TransformPattern."),
                    center: live_center(&elem),
                })
            }
            WindowPatternAction::Resize { width, height } => {
                if width <= 0 || height <= 0 || width > 16_384 || height > 16_384 {
                    return Err(UiaError::InvalidArg("resize width/height must be in 1..=16384".into()));
                }
                let pat = unsafe {
                    elem.GetCurrentPatternAs::<IUIAutomationTransformPattern>(UIA_TransformPatternId)
                }
                .map_err(|_| {
                    UiaError::PatternUnavailable("TransformPattern is unavailable on this element.".into())
                })?;
                unsafe { pat.Resize(f64::from(width), f64::from(height)) }
                    .map_err(|e| UiaError::Com(format!("TransformPattern::Resize failed: {e}")))?;
                Ok(UiaActionResult {
                    used_pattern: true,
                    message: format!("Resized window to {width}x{height} via UIA TransformPattern."),
                    center: live_center(&elem),
                })
            }
        }
    }

    fn handle_read_text_selection(
        &self,
        element_id: &str,
        max_chars: usize,
    ) -> Result<TextSelectionSnapshot, UiaError> {
        let elem = self
            .get_element(element_id)
            .ok_or_else(|| UiaError::StaleTarget("element not cached".to_string()))?;
        if element_is_protected(&elem) {
            return Ok(TextSelectionSnapshot {
                is_protected: true,
                ..Default::default()
            });
        }
        let pat = unsafe {
            elem.GetCurrentPatternAs::<IUIAutomationTextPattern>(UIA_TextPatternId)
        }
        .map_err(|_| UiaError::PatternUnavailable("TextPattern is unavailable on this element.".into()))?;
        let ranges = unsafe { pat.GetSelection() }
            .map_err(|e| UiaError::Com(format!("TextPattern::GetSelection failed: {e}")))?;
        let len = unsafe { ranges.Length() }.unwrap_or(0).min(8);
        let cap = max_chars.clamp(1, MAX_RICH_TEXT_CHARS);
        let mut out = String::new();
        let mut truncated = false;
        for i in 0..len {
            let remaining = cap.saturating_sub(out.chars().count());
            if remaining == 0 {
                truncated = true;
                break;
            }
            let Ok(range) = (unsafe { ranges.GetElement(i) }) else {
                continue;
            };
            let ask = (remaining.saturating_add(1)).min(i32::MAX as usize) as i32;
            let Ok(chunk) = (unsafe { range.GetText(ask) }) else {
                continue;
            };
            let s = chunk.to_string();
            if s.is_empty() {
                continue;
            }
            if !out.is_empty() {
                out.push('\n');
            }
            let chars: Vec<char> = s.chars().collect();
            if chars.len() > remaining {
                out.extend(&chars[..remaining]);
                truncated = true;
                break;
            }
            out.extend(chars);
        }
        Ok(TextSelectionSnapshot {
            text: out,
            start_offset: None,
            end_offset: None,
            is_protected: false,
            truncated,
        })
    }
}

fn element_is_protected(elem: &IUIAutomationElement) -> bool {
    let is_pwd = unsafe { elem.CurrentIsPassword() }.map(|b| b.as_bool()).unwrap_or(false);
    if is_pwd {
        return true;
    }
    let name = unsafe { elem.CurrentName() }.map(|b| b.to_string()).unwrap_or_default();
    let auto_id = unsafe { elem.CurrentAutomationId() }.map(|b| b.to_string()).unwrap_or_default();
    is_default_secret_token(&name) || is_default_secret_token(&auto_id)
}

fn read_header_names(arr: &IUIAutomationElementArray) -> Vec<String> {
    let len = unsafe { arr.Length() }.unwrap_or(0).min(8);
    let mut out = Vec::new();
    for i in 0..len {
        let Ok(elem) = (unsafe { arr.GetElement(i) }) else {
            continue;
        };
        if element_is_protected(&elem) {
            continue;
        }
        let name = unsafe { elem.CurrentName() }.map(|b| b.to_string()).unwrap_or_default();
        let trimmed = name.trim();
        if !trimmed.is_empty() {
            out.push(trimmed.chars().take(120).collect());
        }
    }
    out
}

struct LiveValueOps<'a> {
    elem: &'a IUIAutomationElement,
}

impl SetValueOps for LiveValueOps<'_> {
    type Pattern = IUIAutomationValuePattern;

    fn try_get_value_pattern(&self) -> Result<Option<Self::Pattern>, UiaError> {
        Ok(unsafe {
            self.elem
                .GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId)
        }
        .ok())
    }

    fn set_focus(&self) -> Result<(), UiaError> {
        unsafe { self.elem.SetFocus() }
            .map_err(|e| UiaError::Com(format!("SetFocus failed: {e}")))
    }

    fn set_pattern_value(&self, pattern: &Self::Pattern, value: &str) -> Result<(), UiaError> {
        let bstr = BSTR::from(value);
        unsafe { pattern.SetValue(&bstr) }
            .map_err(|e| UiaError::Com(format!("ValuePattern::SetValue failed: {e}")))
    }
}

fn unavailable_result(message: &str) -> UiaActionResult {
    UiaActionResult {
        used_pattern: false,
        message: message.to_string(),
        center: None,
    }
}

fn live_center(elem: &IUIAutomationElement) -> Option<(i32, i32)> {
    unsafe { elem.CurrentBoundingRectangle() }
        .ok()
        .map(win_rect_to_rect)
        .filter(|r| !r.is_empty())
        .map(|r| r.center())
}

fn invoke_with_fallback(elem: &IUIAutomationElement) -> Result<UiaActionResult, UiaError> {
    if let Ok(pat) = unsafe { elem.GetCurrentPatternAs::<IUIAutomationInvokePattern>(UIA_InvokePatternId) } {
        unsafe { pat.Invoke() }
            .map_err(|e| UiaError::Com(format!("InvokePattern::Invoke failed: {e}")))?;
        return Ok(UiaActionResult {
            used_pattern: true,
            message: "Invoked element via InvokePattern.".to_string(),
            center: live_center(elem),
        });
    }
    if let Ok(pat) = unsafe {
        elem.GetCurrentPatternAs::<IUIAutomationSelectionItemPattern>(UIA_SelectionItemPatternId)
    } {
        unsafe { pat.Select() }
            .map_err(|e| UiaError::Com(format!("SelectionItemPattern::Select failed: {e}")))?;
        return Ok(UiaActionResult {
            used_pattern: true,
            message: "Invoked element via SelectionItemPattern fallback.".to_string(),
            center: live_center(elem),
        });
    }
    if let Ok(pat) = unsafe { elem.GetCurrentPatternAs::<IUIAutomationTogglePattern>(UIA_TogglePatternId) } {
        unsafe { pat.Toggle() }
            .map_err(|e| UiaError::Com(format!("TogglePattern::Toggle failed: {e}")))?;
        return Ok(UiaActionResult {
            used_pattern: true,
            message: "Invoked element via TogglePattern fallback.".to_string(),
            center: live_center(elem),
        });
    }
    if let Ok(pat) = unsafe {
        elem.GetCurrentPatternAs::<IUIAutomationLegacyIAccessiblePattern>(
            UIA_LegacyIAccessiblePatternId,
        )
    } {
        unsafe { pat.DoDefaultAction() }.map_err(|e| {
            UiaError::Com(format!("LegacyIAccessiblePattern::DoDefaultAction failed: {e}"))
        })?;
        return Ok(UiaActionResult {
            used_pattern: true,
            message: "Invoked element via LegacyIAccessible default action.".to_string(),
            center: live_center(elem),
        });
    }

    Ok(unavailable_result(
        "No invoke-compatible UIA pattern is available on this element.",
    ))
}

fn build_cache_request(automation: &IUIAutomation) -> Result<IUIAutomationCacheRequest, UiaError> {
    let req = unsafe { automation.CreateCacheRequest() }
        .map_err(|e| UiaError::Com(format!("CreateCacheRequest failed: {e}")))?;
    unsafe {
        req.SetTreeScope(TreeScope_Element)
            .map_err(|e| UiaError::Com(format!("SetTreeScope failed: {e}")))?;
        for prop_id in [
            UIA_NamePropertyId,
            UIA_ControlTypePropertyId,
            UIA_AutomationIdPropertyId,
            UIA_RuntimeIdPropertyId,
            UIA_BoundingRectanglePropertyId,
            UIA_IsEnabledPropertyId,
            UIA_IsOffscreenPropertyId,
            UIA_IsPasswordPropertyId,
            UIA_HelpTextPropertyId,
            UIA_HasKeyboardFocusPropertyId,
            UIA_ValueValuePropertyId,
            UIA_ToggleToggleStatePropertyId,
            UIA_SelectionItemIsSelectedPropertyId,
            UIA_ExpandCollapseExpandCollapseStatePropertyId,
            UIA_IsInvokePatternAvailablePropertyId,
            UIA_IsValuePatternAvailablePropertyId,
            UIA_IsTogglePatternAvailablePropertyId,
            UIA_IsSelectionItemPatternAvailablePropertyId,
            UIA_IsExpandCollapsePatternAvailablePropertyId,
            UIA_IsScrollPatternAvailablePropertyId,
        ] {
            req.AddProperty(prop_id)
                .map_err(|e| UiaError::Com(format!("AddProperty({:?}) failed: {e}", prop_id.0)))?;
        }
    }
    Ok(req)
}

fn build_secret_cache_request(
    automation: &IUIAutomation,
) -> Result<IUIAutomationCacheRequest, UiaError> {
    let req = unsafe { automation.CreateCacheRequest() }
        .map_err(|e| UiaError::Com(format!("CreateCacheRequest(secret) failed: {e}")))?;
    unsafe {
        req.SetTreeScope(TreeScope_Element)
            .map_err(|e| UiaError::Com(format!("SetTreeScope(secret) failed: {e}")))?;
        for prop_id in [
            UIA_NamePropertyId,
            UIA_AutomationIdPropertyId,
            UIA_IsPasswordPropertyId,
        ] {
            req.AddProperty(prop_id).map_err(|e| {
                UiaError::Com(format!("AddProperty(secret {:?}) failed: {e}", prop_id.0))
            })?;
        }
    }
    Ok(req)
}

fn build_secret_condition(automation: &IUIAutomation) -> Result<IUIAutomationCondition, UiaError> {
    unsafe {
        let pwd_var = VARIANT::from(true);
        let pwd_cond = automation
            .CreatePropertyCondition(UIA_IsPasswordPropertyId, &pwd_var)
            .map_err(|e| UiaError::Com(format!("CreatePropertyCondition(IsPassword) failed: {e}")))?;
        let edit_var = VARIANT::from(UIA_EditControlTypeId.0);
        let edit_cond = automation
            .CreatePropertyCondition(UIA_ControlTypePropertyId, &edit_var)
            .map_err(|e| UiaError::Com(format!("CreatePropertyCondition(Edit) failed: {e}")))?;
        automation
            .CreateOrCondition(&pwd_cond, &edit_cond)
            .map_err(|e| UiaError::Com(format!("CreateOrCondition(secret) failed: {e}")))
    }
}

fn build_role_condition(
    automation: &IUIAutomation,
    roles: &[String],
) -> Result<IUIAutomationCondition, UiaError> {
    let mut type_ids = Vec::new();
    for role in roles {
        let norm = normalize_role_tag(role);
        for ct in role_to_control_types(&norm) {
            if !type_ids.contains(ct) {
                type_ids.push(*ct);
            }
        }
    }
    if type_ids.is_empty() {
        return unsafe { automation.CreateTrueCondition() }
            .map_err(|e| UiaError::Com(format!("CreateTrueCondition failed: {e}")));
    }

    let mut cond: Option<IUIAutomationCondition> = None;
    for ct in type_ids {
        let var = VARIANT::from(ct);
        let next = unsafe { automation.CreatePropertyCondition(UIA_ControlTypePropertyId, &var) }
            .map_err(|e| UiaError::Com(format!("CreatePropertyCondition failed: {e}")))?;
        cond = Some(match cond {
            None => next,
            Some(prev) => unsafe { automation.CreateOrCondition(&prev, &next) }
                .map_err(|e| UiaError::Com(format!("CreateOrCondition failed: {e}")))?,
        });
    }
    Ok(cond.expect("type_ids checked non-empty"))
}

fn role_to_control_types(role: &str) -> &'static [i32] {
    match role {
        "btn" => &[UIA_ButtonControlTypeId.0, UIA_SplitButtonControlTypeId.0],
        "edit" => &[UIA_EditControlTypeId.0],
        "combo" => &[UIA_ComboBoxControlTypeId.0],
        "link" => &[UIA_HyperlinkControlTypeId.0],
        "chk" => &[UIA_CheckBoxControlTypeId.0],
        "rad" => &[UIA_RadioButtonControlTypeId.0],
        "tab" => &[UIA_TabItemControlTypeId.0],
        "menu" => &[UIA_MenuItemControlTypeId.0, UIA_MenuControlTypeId.0],
        "item" => &[UIA_ListItemControlTypeId.0, UIA_TreeItemControlTypeId.0, UIA_DataItemControlTypeId.0],
        "spin" => &[UIA_SpinnerControlTypeId.0],
        "doc" => &[UIA_DocumentControlTypeId.0],
        "text" => &[UIA_TextControlTypeId.0],
        "group" => &[UIA_GroupControlTypeId.0],
        "slider" => &[UIA_SliderControlTypeId.0],
        _ => &[],
    }
}

fn control_type_to_name(ct: i32) -> &'static str {
    if ct == UIA_ButtonControlTypeId.0 {
        "Button"
    } else if ct == UIA_EditControlTypeId.0 {
        "Edit"
    } else if ct == UIA_ComboBoxControlTypeId.0 {
        "ComboBox"
    } else if ct == UIA_HyperlinkControlTypeId.0 {
        "Hyperlink"
    } else if ct == UIA_CheckBoxControlTypeId.0 {
        "CheckBox"
    } else if ct == UIA_RadioButtonControlTypeId.0 {
        "RadioButton"
    } else if ct == UIA_TabItemControlTypeId.0 {
        "TabItem"
    } else if ct == UIA_TabControlTypeId.0 {
        "Tab"
    } else if ct == UIA_MenuItemControlTypeId.0 {
        "MenuItem"
    } else if ct == UIA_MenuControlTypeId.0 {
        "Menu"
    } else if ct == UIA_MenuBarControlTypeId.0 {
        "MenuBar"
    } else if ct == UIA_ListItemControlTypeId.0 {
        "ListItem"
    } else if ct == UIA_TreeItemControlTypeId.0 {
        "TreeItem"
    } else if ct == UIA_DocumentControlTypeId.0 {
        "Document"
    } else if ct == UIA_TextControlTypeId.0 {
        "Text"
    } else if ct == UIA_GroupControlTypeId.0 {
        "Group"
    } else if ct == UIA_SliderControlTypeId.0 {
        "Slider"
    } else if ct == UIA_WindowControlTypeId.0 {
        "Window"
    } else if ct == UIA_PaneControlTypeId.0 {
        "Pane"
    } else if ct == UIA_ToolBarControlTypeId.0 {
        "ToolBar"
    } else if ct == UIA_ListControlTypeId.0 {
        "List"
    } else if ct == UIA_TreeControlTypeId.0 {
        "Tree"
    } else if ct == UIA_TableControlTypeId.0 {
        "Table"
    } else if ct == UIA_ImageControlTypeId.0 {
        "Image"
    } else if ct == UIA_ScrollBarControlTypeId.0 {
        "ScrollBar"
    } else {
        "Custom"
    }
}

fn control_type_to_role(ct: i32) -> &'static str {
    if ct == UIA_ButtonControlTypeId.0 || ct == UIA_SplitButtonControlTypeId.0 {
        "btn"
    } else if ct == UIA_EditControlTypeId.0 {
        "edit"
    } else if ct == UIA_ComboBoxControlTypeId.0 {
        "combo"
    } else if ct == UIA_HyperlinkControlTypeId.0 {
        "link"
    } else if ct == UIA_CheckBoxControlTypeId.0 {
        "chk"
    } else if ct == UIA_RadioButtonControlTypeId.0 {
        "rad"
    } else if ct == UIA_TabItemControlTypeId.0 {
        "tab"
    } else if ct == UIA_TabControlTypeId.0 {
        "tabgroup"
    } else if ct == UIA_MenuItemControlTypeId.0 || ct == UIA_MenuControlTypeId.0 {
        "menu"
    } else if ct == UIA_MenuBarControlTypeId.0 {
        "menubar"
    } else if ct == UIA_ListItemControlTypeId.0 || ct == UIA_TreeItemControlTypeId.0 || ct == UIA_DataItemControlTypeId.0 {
        "item"
    } else if ct == UIA_DocumentControlTypeId.0 {
        "doc"
    } else if ct == UIA_TextControlTypeId.0 {
        "text"
    } else if ct == UIA_GroupControlTypeId.0 {
        "group"
    } else if ct == UIA_SliderControlTypeId.0 {
        "slider"
    } else if ct == UIA_WindowControlTypeId.0 {
        "win"
    } else if ct == UIA_PaneControlTypeId.0 {
        "pane"
    } else if ct == UIA_ToolBarControlTypeId.0 {
        "toolbar"
    } else if ct == UIA_ListControlTypeId.0 {
        "list"
    } else if ct == UIA_TreeControlTypeId.0 {
        "tree"
    } else if ct == UIA_TableControlTypeId.0 || ct == UIA_DataGridControlTypeId.0 {
        "table"
    } else if ct == UIA_ImageControlTypeId.0 {
        "img"
    } else if ct == UIA_ScrollBarControlTypeId.0 {
        "scrollbar"
    } else if ct == UIA_SpinnerControlTypeId.0 {
        "spin"
    } else if ct == UIA_ProgressBarControlTypeId.0 {
        "progress"
    } else if ct == UIA_HeaderControlTypeId.0 || ct == UIA_HeaderItemControlTypeId.0 {
        "header"
    } else if ct == UIA_StatusBarControlTypeId.0 {
        "status"
    } else if ct == UIA_TitleBarControlTypeId.0 {
        "titlebar"
    } else if ct == UIA_ToolTipControlTypeId.0 {
        "tooltip"
    } else if ct == UIA_ThumbControlTypeId.0 {
        "thumb"
    } else {
        "ctrl"
    }
}

fn cached_bool(elem: &IUIAutomationElement, prop_id: windows::Win32::UI::Accessibility::UIA_PROPERTY_ID) -> bool {
    let Ok(var) = (unsafe { elem.GetCachedPropertyValue(prop_id) }) else {
        return false;
    };
    bool::try_from(&var).unwrap_or(false)
}

fn cached_i32(elem: &IUIAutomationElement, prop_id: windows::Win32::UI::Accessibility::UIA_PROPERTY_ID) -> Option<i32> {
    let Ok(var) = (unsafe { elem.GetCachedPropertyValue(prop_id) }) else {
        return None;
    };
    i32::try_from(&var).ok()
}

fn cached_string(elem: &IUIAutomationElement, prop_id: windows::Win32::UI::Accessibility::UIA_PROPERTY_ID) -> Option<String> {
    let Ok(var) = (unsafe { elem.GetCachedPropertyValue(prop_id) }) else {
        return None;
    };
    BSTR::try_from(&var)
        .ok()
        .filter(|b| !b.is_empty())
        .map(|b| b.to_string())
}

fn read_safearray_i32(sa: *mut windows::Win32::System::Com::SAFEARRAY) -> Vec<i32> {
    if sa.is_null() {
        return Vec::new();
    }
    let mut out = Vec::new();
    unsafe {
        if let (Ok(lb), Ok(ub)) = (SafeArrayGetLBound(sa, 1), SafeArrayGetUBound(sa, 1))
            && ub >= lb
        {
            let count = (ub - lb + 1).min(64) as usize;
            let mut ptr: *mut c_void = std::ptr::null_mut();
            if SafeArrayAccessData(sa, &mut ptr).is_ok() && !ptr.is_null() {
                let slice = std::slice::from_raw_parts(ptr as *const i32, count);
                out.extend_from_slice(slice);
                let _ = SafeArrayUnaccessData(sa);
            }
        }
    }
    out
}

fn read_runtime_id(elem: &IUIAutomationElement) -> Vec<i32> {
    if let Ok(var) = unsafe { elem.GetCachedPropertyValue(UIA_RuntimeIdPropertyId) } {
        let sa = unsafe {
            let inner = &var.as_raw().Anonymous.Anonymous;
            if inner.vt == (windows::Win32::System::Variant::VT_ARRAY.0 | windows::Win32::System::Variant::VT_I4.0) {
                inner.Anonymous.parray as *mut windows::Win32::System::Com::SAFEARRAY
            } else {
                std::ptr::null_mut()
            }
        };
        if !sa.is_null() {
            let cached = read_safearray_i32(sa);
            if !cached.is_empty() {
                return cached;
            }
        }
    }
    let Ok(sa) = (unsafe { elem.GetRuntimeId() }) else {
        return Vec::new();
    };
    if sa.is_null() {
        return Vec::new();
    }
    let out = read_safearray_i32(sa);
    unsafe {
        let _ = SafeArrayDestroy(sa);
    }
    out
}

fn extract_cached_node(elem: &IUIAutomationElement) -> Option<UiNode> {
    if unsafe { elem.CachedIsOffscreen() }
        .map(|b| b.as_bool())
        .unwrap_or(false)
    {
        return None;
    }
    read_cached_node(elem)
}

fn read_cached_node(elem: &IUIAutomationElement) -> Option<UiNode> {
    let ct = unsafe { elem.CachedControlType() }.ok()?.0;
    let role = control_type_to_role(ct).to_string();
    let name = unsafe { elem.CachedName() }
        .map(|b| b.to_string())
        .unwrap_or_default();
    let automation_id = unsafe { elem.CachedAutomationId() }
        .map(|b| b.to_string())
        .unwrap_or_default();
    let rect = unsafe { elem.CachedBoundingRectangle() }
        .map(win_rect_to_rect)
        .unwrap_or_default();
    let is_enabled = unsafe { elem.CachedIsEnabled() }
        .map(|b| b.as_bool())
        .unwrap_or(true);
    let has_focus = cached_bool(elem, UIA_HasKeyboardFocusPropertyId);
    let is_password = unsafe { elem.CachedIsPassword() }
        .map(|b| b.as_bool())
        .unwrap_or(false);
    let is_protected =
        is_password || is_default_secret_token(&name) || is_default_secret_token(&automation_id);

    let mut actions = Vec::new();
    if cached_bool(elem, UIA_IsInvokePatternAvailablePropertyId) {
        actions.push(UiAction::Invoke);
    }
    if cached_bool(elem, UIA_IsValuePatternAvailablePropertyId) {
        actions.push(UiAction::Value);
    }
    if cached_bool(elem, UIA_IsTogglePatternAvailablePropertyId) {
        actions.push(UiAction::Toggle);
    }
    if cached_bool(elem, UIA_IsSelectionItemPatternAvailablePropertyId) {
        actions.push(UiAction::Select);
    }
    if cached_bool(elem, UIA_IsExpandCollapsePatternAvailablePropertyId) {
        actions.push(UiAction::Expand);
    }
    if cached_bool(elem, UIA_IsScrollPatternAvailablePropertyId) {
        actions.push(UiAction::Scroll);
    }

    let value = if is_protected {
        None
    } else {
        cached_string(elem, UIA_ValueValuePropertyId).filter(|s| !s.is_empty())
    };

    let state = derive_node_state(elem);
    let layer = if ct == UIA_MenuControlTypeId.0 || ct == UIA_MenuItemControlTypeId.0 {
        Some(UiLayer::Menu)
    } else if ct == UIA_WindowControlTypeId.0 {
        Some(UiLayer::Dialog)
    } else {
        None
    };

    Some(UiNode {
        id: String::new(),
        role,
        name,
        automation_id,
        value,
        state,
        rect,
        actions,
        has_focus,
        is_enabled,
        layer,
        is_protected,
        runtime_id: read_runtime_id(elem),
    })
}

fn derive_node_state(elem: &IUIAutomationElement) -> Option<String> {
    // UIA may return default property values for unsupported patterns. An
    // unsupported ToggleState=0 must not hide a radio/tab selection state.
    state_from_patterns(
        cached_bool(elem, UIA_IsTogglePatternAvailablePropertyId),
        cached_i32(elem, UIA_ToggleToggleStatePropertyId),
        cached_bool(elem, UIA_IsSelectionItemPatternAvailablePropertyId),
        cached_bool(elem, UIA_SelectionItemIsSelectedPropertyId),
        cached_bool(elem, UIA_IsExpandCollapsePatternAvailablePropertyId),
        cached_i32(elem, UIA_ExpandCollapseExpandCollapseStatePropertyId),
    )
}

fn state_from_patterns(
    toggle: bool, toggle_state: Option<i32>,
    selection: bool, selected: bool,
    expand: bool, expand_state: Option<i32>,
) -> Option<String> {
    if let Some(toggle_state) = toggle_state.filter(|_| toggle) {
        return match toggle_state {
            0 => Some("off".to_string()),
            1 => Some("on".to_string()),
            2 => Some("indeterminate".to_string()),
            _ => None,
        };
    }
    if selection && selected {
        return Some("selected".to_string());
    }
    if let Some(ec) = expand_state.filter(|_| expand) {
        return match ec {
            0 => Some("collapsed".to_string()),
            1 => Some("expanded".to_string()),
            2 => Some("partial".to_string()),
            _ => None,
        };
    }
    None
}

const MAX_PAGE_DEPTH: usize = 60;
const MAX_PAGE_SIBLINGS: usize = 400;
const MAX_PAGE_CHROME_VISITED: usize = 600;
const MAX_PAGE_WALK: std::time::Duration = std::time::Duration::from_millis(3_000);

fn overlaps(a: &Rect, b: &Rect) -> bool {
    a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom
}

fn is_page_content(node: &UiNode) -> bool {
    if node.rect.is_empty() {
        return false;
    }
    let interactive = matches!(node.role.as_str(), "btn" | "edit" | "combo" | "link" | "chk" | "rad" | "tab" | "menu" | "slider" | "opt");
    let container = matches!(node.role.as_str(), "group" | "pane" | "doc" | "list")
        || (node.role == "item" && !node.actions.contains(&UiAction::Select));
    interactive || node.is_protected || (!container && !node.name.trim().is_empty())
}

fn should_keep_snapshot_node(node: &UiNode) -> bool {
    if node.rect.is_empty() && !node.has_focus {
        return false;
    }
    if node.has_focus || !node.actions.is_empty() || node.is_protected {
        return true;
    }
    if matches!(
        node.role.as_str(),
        "btn" | "edit" | "combo" | "link" | "chk" | "rad" | "tab" | "menu" | "item" | "doc"
            | "slider"
    ) {
        return true;
    }
    !node.name.trim().is_empty()
}

fn to_hwnd(raw: isize) -> HWND {
    HWND(raw as *mut c_void)
}

fn is_valid_hwnd(raw: isize) -> bool {
    raw != 0 && unsafe { IsWindow(to_hwnd(raw)) }.as_bool()
}

fn win_rect_to_rect(r: RECT) -> Rect {
    Rect {
        left: r.left,
        top: r.top,
        right: r.right,
        bottom: r.bottom,
    }
}

fn now_epoch_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

fn send_wm_getobject_wake(hwnd: isize, timeout_ms: u32) -> bool {
    if !is_valid_hwnd(hwnd) {
        return false;
    }
    let mut result: usize = 0;
    let sent = unsafe {
        SendMessageTimeoutW(
            to_hwnd(hwnd),
            WM_GETOBJECT,
            WPARAM(0),
            LPARAM(OBJID_CLIENT.0 as isize),
            SMTO_ABORTIFHUNG,
            timeout_ms,
            Some(&mut result),
        )
    };
    sent.0 != 0
}

struct WakeTargetCtx {
    render_targets: Vec<isize>,
    other_targets: Vec<isize>,
    seen: usize,
    max_scan: usize,
}

unsafe extern "system" fn collect_wake_targets_cb(hwnd: HWND, lparam: LPARAM) -> BOOL {
    let ctx = unsafe { &mut *(lparam.0 as *mut WakeTargetCtx) };
    if ctx.seen >= ctx.max_scan {
        return BOOL(0);
    }
    let raw = hwnd.0 as isize;
    if raw == 0 {
        return BOOL(1);
    }
    let class_name = read_window_class(hwnd);
    if class_name == "Chrome_RenderWidgetHostHWND" {
        if !ctx.render_targets.contains(&raw) {
            ctx.render_targets.push(raw);
            ctx.seen += 1;
        }
    } else if is_lazy_a11y_window_class(&class_name) && !ctx.other_targets.contains(&raw) {
        ctx.other_targets.push(raw);
        ctx.seen += 1;
    }
    if ctx.seen >= ctx.max_scan {
        BOOL(0)
    } else {
        BOOL(1)
    }
}

/// Collects up to `MAX_WAKE_TARGETS` Chromium/Electron/WebView2/Gecko HWNDs
/// rooted at `root_hwnd`, prioritizing `Chrome_RenderWidgetHostHWND` children.
fn collect_lazy_a11y_wake_targets(root_hwnd: isize) -> Vec<isize> {
    if !is_valid_hwnd(root_hwnd) {
        return Vec::new();
    }
    let mut targets = Vec::new();
    let root_class = read_window_class(to_hwnd(root_hwnd));
    if is_lazy_a11y_window_class(&root_class) {
        targets.push(root_hwnd);
    }

    let mut ctx = WakeTargetCtx {
        render_targets: Vec::new(),
        other_targets: Vec::new(),
        seen: 0,
        max_scan: MAX_WAKE_SCAN_CHILDREN,
    };
    let _ = unsafe {
        EnumChildWindows(
            to_hwnd(root_hwnd),
            Some(collect_wake_targets_cb),
            LPARAM(&mut ctx as *mut _ as isize),
        )
    };

    for child in ctx.render_targets.into_iter().chain(ctx.other_targets) {
        if targets.len() >= MAX_WAKE_TARGETS {
            break;
        }
        if !targets.contains(&child) {
            targets.push(child);
        }
    }
    targets
}

fn read_window_title_timeout(hwnd: HWND) -> String {
    let mut buf = [0u16; 512];
    let mut result: usize = 0;
    let ok = unsafe {
        SendMessageTimeoutW(
            hwnd,
            WM_GETTEXT,
            WPARAM(buf.len()),
            LPARAM(buf.as_mut_ptr() as isize),
            SMTO_ABORTIFHUNG,
            WM_GETTEXT_TIMEOUT_MS,
            Some(&mut result),
        )
    };
    if ok.0 == 0 || result == 0 {
        return String::new();
    }
    let len = result.min(buf.len().saturating_sub(1));
    String::from_utf16_lossy(&buf[..len])
}

fn read_window_class(hwnd: HWND) -> String {
    let mut buf = [0u16; 256];
    let len = unsafe { GetClassNameW(hwnd, &mut buf) };
    if len <= 0 {
        return String::new();
    }
    String::from_utf16_lossy(&buf[..len as usize])
}

fn read_window_pid(hwnd: HWND) -> u32 {
    let mut pid: u32 = 0;
    unsafe { GetWindowThreadProcessId(hwnd, Some(&mut pid)) };
    pid
}

fn read_process_basename(hwnd: HWND) -> String {
    let pid = read_window_pid(hwnd);
    if pid == 0 {
        return String::new();
    }
    let Ok(handle) = (unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) }) else {
        return String::new();
    };
    let mut buf = [0u16; 512];
    let mut len = buf.len() as u32;
    let ok = unsafe {
        QueryFullProcessImageNameW(
            handle,
            PROCESS_NAME_WIN32,
            windows_core::PWSTR(buf.as_mut_ptr()),
            &mut len,
        )
    };
    unsafe {
        let _ = CloseHandle(handle);
    }
    if ok.is_err() || len == 0 {
        return String::new();
    }
    let full = String::from_utf16_lossy(&buf[..len as usize]);
    full.rsplit(['\\', '/']).next().unwrap_or("").to_string()
}

/// Non-blocking HWND -> `WindowInfo` lookup using `SendMessageTimeoutW` (30 ms,
/// `SMTO_ABORTIFHUNG`) and `QueryFullProcessImageNameW`.
pub fn window_info_from_hwnd(hwnd: isize, is_foreground: bool) -> WindowInfo {
    if !is_valid_hwnd(hwnd) {
        return WindowInfo::default();
    }
    let h = to_hwnd(hwnd);
    let mut raw_rect = RECT::default();
    let rect = if unsafe { GetWindowRect(h, &mut raw_rect) }.is_ok() {
        win_rect_to_rect(raw_rect)
    } else {
        Rect::default()
    };
    WindowInfo {
        hwnd,
        title: read_window_title_timeout(h),
        process_name: read_process_basename(h),
        class_name: read_window_class(h),
        rect,
        is_minimized: unsafe { IsIconic(h) }.as_bool(),
        is_maximized: unsafe { IsZoomed(h) }.as_bool(),
        is_foreground,
        is_hung: unsafe { IsHungAppWindow(h) }.as_bool(),
    }
}

fn is_hidden_store_app(hwnd: HWND, class_name: &str) -> bool {
    use windows::Win32::Graphics::Dwm::{DwmGetWindowAttribute, DWMWA_CLOAKED};

    if !matches!(class_name, "ApplicationFrameWindow" | "Windows.UI.Core.CoreWindow") {
        return false;
    }
    let mut cloaked = 0u32;
    let read = unsafe {
        DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, (&mut cloaked as *mut u32).cast(), std::mem::size_of::<u32>() as u32)
    };
    read.is_ok() && cloaked != 0
}

struct EnumWindowsCtx {
    fg_hwnd: isize,
    out: Vec<WindowInfo>,
}

unsafe extern "system" fn enum_windows_cb(hwnd: HWND, lparam: LPARAM) -> BOOL {
    let ctx = unsafe { &mut *(lparam.0 as *mut EnumWindowsCtx) };
    if !unsafe { IsWindowVisible(hwnd) }.as_bool() {
        return BOOL(1);
    }
    let info = window_info_from_hwnd(hwnd.0 as isize, hwnd.0 as isize == ctx.fg_hwnd);
    if info.hwnd == 0 {
        return BOOL(1);
    }
    if !info.is_minimized && info.rect.is_empty() {
        return BOOL(1);
    }
    if is_hidden_store_app(hwnd, &info.class_name) {
        return BOOL(1);
    }
    ctx.out.push(info);
    BOOL(1)
}

/// Enumerates visible top-level windows with non-blocking metadata reads.
pub fn enumerate_visible_windows() -> Vec<WindowInfo> {
    let fg_hwnd = unsafe { GetForegroundWindow() }.0 as isize;
    let mut ctx = EnumWindowsCtx {
        fg_hwnd,
        out: Vec::new(),
    };
    let _ = unsafe { EnumWindows(Some(enum_windows_cb), LPARAM(&mut ctx as *mut _ as isize)) };
    ctx.out
}

struct CoreWindowSearchCtx {
    found: isize,
}

unsafe extern "system" fn find_core_window_cb(hwnd: HWND, lparam: LPARAM) -> BOOL {
    let ctx = unsafe { &mut *(lparam.0 as *mut CoreWindowSearchCtx) };
    let class_name = read_window_class(hwnd);
    if class_name == "Windows.UI.Core.CoreWindow" {
        ctx.found = hwnd.0 as isize;
        return BOOL(0);
    }
    BOOL(1)
}

/// Unwraps UWP `ApplicationFrameWindow` hosts to their hosted
/// `Windows.UI.Core.CoreWindow` child HWND so UIA sees app controls rather than
/// only the outer frame chrome.
pub(crate) fn unwrap_uwp_core_window(hwnd: isize, info: &WindowInfo) -> isize {
    let is_uwp_frame = info.class_name == "ApplicationFrameWindow"
        || info
            .process_name
            .to_ascii_lowercase()
            .starts_with("applicationframehost");
    if !is_uwp_frame || !is_valid_hwnd(hwnd) {
        return hwnd;
    }
    let mut ctx = CoreWindowSearchCtx { found: 0 };
    let _ = unsafe {
        EnumChildWindows(
            to_hwnd(hwnd),
            Some(find_core_window_cb),
            LPARAM(&mut ctx as *mut _ as isize),
        )
    };
    if ctx.found != 0 { ctx.found } else { hwnd }
}

enum UiaCommand {
    Scene(scene::SceneCommand),
    ForegroundWindowInfo {
        reply: oneshot::Sender<Result<WindowInfo, UiaError>>,
    },
    ListWindows {
        reply: oneshot::Sender<Result<Vec<WindowInfo>, UiaError>>,
    },
    Snapshot {
        hwnd: isize,
        max_nodes: usize,
        reply: oneshot::Sender<Result<UiSnapshot, UiaError>>,
    },
    QueryControls {
        hwnd: isize,
        roles: Vec<String>,
        name_hint: Option<String>,
        limit: usize,
        reply: oneshot::Sender<Result<Vec<UiNode>, UiaError>>,
    },
    QueryFocused {
        reply: oneshot::Sender<Result<Option<UiNode>, UiaError>>,
    },
    ElementFromPoint {
        x: i32,
        y: i32,
        reply: oneshot::Sender<Result<Option<PointHit>, UiaError>>,
    },
    HasSecretControl {
        hwnd: isize,
        reply: oneshot::Sender<Result<bool, UiaError>>,
    },
    ReadPage {
        hwnd: isize,
        max_nodes: usize,
        reply: oneshot::Sender<Result<Option<crate::types::PageSnapshot>, UiaError>>,
    },
    VerifyTarget {
        element_id: String,
        expected_role: String,
        expected_name: String,
        expected_rect: Rect,
        reply: oneshot::Sender<Result<TargetVerification, UiaError>>,
    },
    Invoke {
        element_id: String,
        reply: oneshot::Sender<Result<UiaActionResult, UiaError>>,
    },
    SetValue {
        element_id: String,
        value: String,
        reply: oneshot::Sender<Result<UiaActionResult, UiaError>>,
    },
    Toggle {
        element_id: String,
        reply: oneshot::Sender<Result<UiaActionResult, UiaError>>,
    },
    Select {
        element_id: String,
        reply: oneshot::Sender<Result<UiaActionResult, UiaError>>,
    },
    Expand {
        element_id: String,
        expand: bool,
        reply: oneshot::Sender<Result<UiaActionResult, UiaError>>,
    },
    Focus {
        element_id: String,
        reply: oneshot::Sender<Result<UiaActionResult, UiaError>>,
    },
    Scroll {
        element_id: String,
        direction: ScrollDirection,
        reply: oneshot::Sender<Result<UiaActionResult, UiaError>>,
    },
    GridInfo {
        element_id: String,
        reply: oneshot::Sender<Result<GridInfo, UiaError>>,
    },
    GridCell {
        element_id: String,
        row: i32,
        column: i32,
        reply: oneshot::Sender<Result<GridCell, UiaError>>,
    },
    WindowState {
        element_id: String,
        reply: oneshot::Sender<Result<WindowState, UiaError>>,
    },
    WindowAction {
        element_id: String,
        action: WindowPatternAction,
        reply: oneshot::Sender<Result<UiaActionResult, UiaError>>,
    },
    ReadTextSelection {
        element_id: String,
        max_chars: usize,
        reply: oneshot::Sender<Result<TextSelectionSnapshot, UiaError>>,
    },
}

fn dispatch_command(state: &mut WorkerState, cmd: UiaCommand) {
    match cmd {
        UiaCommand::Scene(cmd) => scene::dispatch(state, cmd),
        UiaCommand::ForegroundWindowInfo { reply } => {
            let fg = unsafe { GetForegroundWindow() }.0 as isize;
            let _ = reply.send(Ok(window_info_from_hwnd(fg, true)));
        }
        UiaCommand::ListWindows { reply } => {
            let _ = reply.send(Ok(enumerate_visible_windows()));
        }
        UiaCommand::Snapshot {
            hwnd,
            max_nodes,
            reply,
        } => {
            let _ = reply.send(state.handle_snapshot(hwnd, max_nodes));
        }
        UiaCommand::ReadPage { hwnd, max_nodes, reply } => {
            let _ = reply.send(state.handle_read_page(hwnd, max_nodes));
        }
        UiaCommand::QueryControls {
            hwnd,
            roles,
            name_hint,
            limit,
            reply,
        } => {
            let _ = reply.send(state.handle_query_controls(
                hwnd,
                &roles,
                name_hint.as_deref(),
                limit,
            ));
        }
        UiaCommand::QueryFocused { reply } => {
            let _ = reply.send(state.handle_query_focused());
        }
        UiaCommand::ElementFromPoint { x, y, reply } => {
            let _ = reply.send(state.handle_element_from_point(x, y));
        }
        UiaCommand::HasSecretControl { hwnd, reply } => {
            let _ = reply.send(state.handle_has_secret_control(hwnd));
        }
        UiaCommand::VerifyTarget {
            element_id,
            expected_role,
            expected_name,
            expected_rect,
            reply,
        } => {
            let _ = reply.send(state.handle_verify_target(
                &element_id,
                &expected_role,
                &expected_name,
                expected_rect,
            ));
        }
        UiaCommand::Invoke { element_id, reply } => {
            let _ = reply.send(state.handle_invoke(&element_id));
        }
        UiaCommand::SetValue {
            element_id,
            value,
            reply,
        } => {
            let _ = reply.send(state.handle_set_value(&element_id, &value));
        }
        UiaCommand::Toggle { element_id, reply } => {
            let _ = reply.send(state.handle_toggle(&element_id));
        }
        UiaCommand::Select { element_id, reply } => {
            let _ = reply.send(state.handle_select(&element_id));
        }
        UiaCommand::Expand {
            element_id,
            expand,
            reply,
        } => {
            let _ = reply.send(state.handle_expand(&element_id, expand));
        }
        UiaCommand::Focus { element_id, reply } => {
            let _ = reply.send(state.handle_focus(&element_id));
        }
        UiaCommand::Scroll {
            element_id,
            direction,
            reply,
        } => {
            let _ = reply.send(state.handle_scroll(&element_id, direction));
        }
        UiaCommand::GridInfo { element_id, reply } => {
            let _ = reply.send(state.handle_grid_info(&element_id));
        }
        UiaCommand::GridCell {
            element_id,
            row,
            column,
            reply,
        } => {
            let _ = reply.send(state.handle_grid_cell(&element_id, row, column));
        }
        UiaCommand::WindowState { element_id, reply } => {
            let _ = reply.send(state.handle_window_state(&element_id));
        }
        UiaCommand::WindowAction {
            element_id,
            action,
            reply,
        } => {
            let _ = reply.send(state.handle_window_action(&element_id, action));
        }
        UiaCommand::ReadTextSelection {
            element_id,
            max_chars,
            reply,
        } => {
            let _ = reply.send(state.handle_read_text_selection(&element_id, max_chars));
        }
    }
}

/// Thread-safe handle to the dedicated Windows UI Automation COM worker thread.
#[derive(Clone, Debug)]
pub struct UiaEngine {
    worker: Arc<std::sync::Mutex<Worker>>,
    alive: Arc<AtomicUsize>,
}

#[derive(Debug)]
struct Worker {
    tx: SyncSender<UiaCommand>,
    turn: u64,
}

struct Alive(Arc<AtomicUsize>);

impl Drop for Alive {
    fn drop(&mut self) {
        self.0.fetch_sub(1, Ordering::AcqRel);
    }
}

const MAX_WORKERS: usize = 6;

impl UiaEngine {
    /// Spawns a dedicated `COINIT_MULTITHREADED` COM worker thread and waits
    /// for `CUIAutomation` initialization to finish.
    pub fn start() -> Result<Self, UiaError> {
        let alive = Arc::new(AtomicUsize::new(0));
        let tx = Self::start_worker(alive.clone())?;
        Ok(Self { worker: Arc::new(std::sync::Mutex::new(Worker { tx, turn: 0 })), alive })
    }

    fn worker(&self) -> (SyncSender<UiaCommand>, u64) {
        let worker = self.worker.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        (worker.tx.clone(), worker.turn)
    }

    fn replace_worker(&self, turn: u64) {
        let mut worker = self.worker.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        if worker.turn != turn || self.alive.load(Ordering::Acquire) >= MAX_WORKERS {
            return;
        }
        if let Ok(tx) = Self::start_worker(self.alive.clone()) {
            *worker = Worker { tx, turn: turn + 1 };
        }
    }

    fn start_worker(alive: Arc<AtomicUsize>) -> Result<SyncSender<UiaCommand>, UiaError> {
        let (tx, rx) = mpsc::sync_channel::<UiaCommand>(COMMAND_QUEUE_BOUND);
        let (init_tx, init_rx) = mpsc::channel::<Result<(), UiaError>>();

        std::thread::Builder::new()
            .name("nikki-uia-worker".to_string())
            .spawn(move || {
                let mut state = match WorkerState::new() {
                    Ok(s) => s,
                    Err(err) => {
                        let _ = init_tx.send(Err(err));
                        return;
                    }
                };
                alive.fetch_add(1, Ordering::AcqRel);
                let _alive = Alive(alive);
                let _ = init_tx.send(Ok(()));
                while let Ok(cmd) = rx.recv() {
                    dispatch_command(&mut state, cmd);
                }
            })
            .map_err(|e| UiaError::Com(format!("failed to spawn UIA worker thread: {e}")))?;

        match init_rx.recv_timeout(Duration::from_millis(DEFAULT_OP_TIMEOUT_MS)) {
            Ok(Ok(())) => Ok(tx),
            Ok(Err(err)) => Err(err),
            Err(mpsc::RecvTimeoutError::Timeout) => Err(UiaError::Timeout(DEFAULT_OP_TIMEOUT_MS)),
            Err(mpsc::RecvTimeoutError::Disconnected) => Err(UiaError::Disconnected),
        }
    }

    async fn call<T>(
        &self,
        build: impl FnOnce(oneshot::Sender<Result<T, UiaError>>) -> UiaCommand,
    ) -> Result<T, UiaError> {
        self.run(build, DEFAULT_OP_TIMEOUT_MS).await
    }

    async fn run<T>(
        &self,
        build: impl FnOnce(oneshot::Sender<Result<T, UiaError>>) -> UiaCommand,
        wait_ms: u64,
    ) -> Result<T, UiaError> {
        let (reply_tx, reply_rx) = oneshot::channel();
        let (tx, turn) = self.worker();
        if let Err(err) = tx.try_send(build(reply_tx)) {
            self.replace_worker(turn);
            return Err(match err {
                mpsc::TrySendError::Full(_) => UiaError::Timeout(wait_ms),
                mpsc::TrySendError::Disconnected(_) => UiaError::Disconnected,
            });
        }
        match tokio::time::timeout(Duration::from_millis(wait_ms), reply_rx).await {
            Ok(Ok(res)) => res,
            Ok(Err(_)) => {
                self.replace_worker(turn);
                Err(UiaError::Disconnected)
            }
            Err(_) => {
                self.replace_worker(turn);
                Err(UiaError::Timeout(wait_ms))
            }
        }
    }

    pub async fn foreground_window_info(&self) -> Result<WindowInfo, UiaError> {
        self.call(|reply| UiaCommand::ForegroundWindowInfo { reply })
            .await
    }

    pub async fn list_windows(&self) -> Result<Vec<WindowInfo>, UiaError> {
        self.call(|reply| UiaCommand::ListWindows { reply }).await
    }

    pub async fn snapshot_foreground(&self, max_nodes: usize) -> Result<UiSnapshot, UiaError> {
        self.call(|reply| UiaCommand::Snapshot {
            hwnd: 0,
            max_nodes,
            reply,
        })
        .await
    }

    pub async fn snapshot_window(
        &self,
        hwnd: isize,
        max_nodes: usize,
    ) -> Result<UiSnapshot, UiaError> {
        self.call(|reply| UiaCommand::Snapshot {
            hwnd,
            max_nodes,
            reply,
        })
        .await
    }

    pub async fn query_controls(
        &self,
        hwnd: isize,
        roles: Vec<String>,
        name_hint: Option<String>,
        limit: usize,
    ) -> Result<Vec<UiNode>, UiaError> {
        self.call(|reply| UiaCommand::QueryControls {
            hwnd,
            roles,
            name_hint,
            limit,
            reply,
        })
        .await
    }

    pub async fn read_page(&self, hwnd: isize, max_nodes: usize) -> Result<Option<crate::types::PageSnapshot>, UiaError> {
        self.call(|reply| UiaCommand::ReadPage { hwnd, max_nodes, reply }).await
    }

    pub async fn query_focused(&self) -> Result<Option<UiNode>, UiaError> {
        self.call(|reply| UiaCommand::QueryFocused { reply }).await
    }

    pub async fn element_from_point(&self, x: i32, y: i32) -> Result<Option<PointHit>, UiaError> {
        self.call(|reply| UiaCommand::ElementFromPoint { x, y, reply })
            .await
    }

    pub async fn has_secret_control(&self, hwnd: isize) -> Result<bool, UiaError> {
        self.call(|reply| UiaCommand::HasSecretControl { hwnd, reply })
            .await
    }

    pub async fn verify_target(
        &self,
        element_id: &str,
        expected_role: &str,
        expected_name: &str,
        expected_rect: Rect,
    ) -> Result<TargetVerification, UiaError> {
        let element_id = element_id.to_string();
        let expected_role = expected_role.to_string();
        let expected_name = expected_name.to_string();
        self.call(|reply| UiaCommand::VerifyTarget {
            element_id,
            expected_role,
            expected_name,
            expected_rect,
            reply,
        })
        .await
    }

    pub async fn invoke(&self, element_id: &str) -> Result<UiaActionResult, UiaError> {
        let element_id = element_id.to_string();
        self.call(|reply| UiaCommand::Invoke { element_id, reply })
            .await
    }

    pub async fn set_value(
        &self,
        element_id: &str,
        value: &str,
    ) -> Result<UiaActionResult, UiaError> {
        let element_id = element_id.to_string();
        let value = value.to_string();
        self.call(|reply| UiaCommand::SetValue {
            element_id,
            value,
            reply,
        })
        .await
    }

    pub async fn toggle(&self, element_id: &str) -> Result<UiaActionResult, UiaError> {
        let element_id = element_id.to_string();
        self.call(|reply| UiaCommand::Toggle { element_id, reply })
            .await
    }

    pub async fn select(&self, element_id: &str) -> Result<UiaActionResult, UiaError> {
        let element_id = element_id.to_string();
        self.call(|reply| UiaCommand::Select { element_id, reply })
            .await
    }

    pub async fn expand(
        &self,
        element_id: &str,
        expand: bool,
    ) -> Result<UiaActionResult, UiaError> {
        let element_id = element_id.to_string();
        self.call(|reply| UiaCommand::Expand {
            element_id,
            expand,
            reply,
        })
        .await
    }

    pub async fn focus(&self, element_id: &str) -> Result<UiaActionResult, UiaError> {
        let element_id = element_id.to_string();
        self.call(|reply| UiaCommand::Focus { element_id, reply })
            .await
    }

    pub async fn scroll(
        &self,
        element_id: &str,
        direction: ScrollDirection,
    ) -> Result<UiaActionResult, UiaError> {
        let element_id = element_id.to_string();
        self.call(|reply| UiaCommand::Scroll {
            element_id,
            direction,
            reply,
        })
        .await
    }

    pub async fn grid_info(&self, element_id: &str) -> Result<GridInfo, UiaError> {
        let element_id = element_id.to_string();
        self.call(|reply| UiaCommand::GridInfo { element_id, reply })
            .await
    }

    pub async fn grid_cell(
        &self,
        element_id: &str,
        row: i32,
        column: i32,
    ) -> Result<GridCell, UiaError> {
        let element_id = element_id.to_string();
        self.call(|reply| UiaCommand::GridCell {
            element_id,
            row,
            column,
            reply,
        })
        .await
    }

    pub async fn window_state(&self, element_id: &str) -> Result<WindowState, UiaError> {
        let element_id = element_id.to_string();
        self.call(|reply| UiaCommand::WindowState { element_id, reply })
            .await
    }

    pub async fn window_action(
        &self,
        element_id: &str,
        action: WindowPatternAction,
    ) -> Result<UiaActionResult, UiaError> {
        let element_id = element_id.to_string();
        self.call(|reply| UiaCommand::WindowAction {
            element_id,
            action,
            reply,
        })
        .await
    }

    pub async fn read_text_selection(
        &self,
        element_id: &str,
        max_chars: usize,
    ) -> Result<TextSelectionSnapshot, UiaError> {
        let element_id = element_id.to_string();
        self.call(|reply| UiaCommand::ReadTextSelection {
            element_id,
            max_chars,
            reply,
        })
        .await
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unsupported_pattern_defaults_do_not_mask_real_state() {
        assert_eq!(state_from_patterns(false, Some(0), true, true, false, Some(0)).as_deref(), Some("selected"));
        assert_eq!(state_from_patterns(false, Some(0), false, false, true, Some(1)).as_deref(), Some("expanded"));
        assert_eq!(state_from_patterns(false, Some(0), false, false, false, Some(0)), None);
        assert_eq!(state_from_patterns(true, Some(1), false, false, false, None).as_deref(), Some("on"));
        assert_eq!(state_from_patterns(true, Some(0), false, false, false, None).as_deref(), Some("off"));
        assert_eq!(state_from_patterns(true, Some(2), false, false, false, None).as_deref(), Some("indeterminate"));
    }

    #[test]
    fn lazy_a11y_window_class_matches_chromium_electron_webview2_and_gecko() {
        for cls in [
            "Chrome_WidgetWin_1",
            "Chrome_WidgetWin_0",
            "Chrome_RenderWidgetHostHWND",
            "MozillaWindowClass",
        ] {
            assert!(is_lazy_a11y_window_class(cls), "expected lazy a11y class {cls}");
        }
        for cls in [
            "",
            "Notepad",
            "CabinetWClass",
            "ApplicationFrameWindow",
            "#32770",
            "Edit",
        ] {
            assert!(
                !is_lazy_a11y_window_class(cls),
                "unexpected lazy a11y class {cls:?}"
            );
        }
    }

    #[test]
    fn wake_gating_respects_hwnd_sparsity_and_cache() {
        assert!(!should_attempt_a11y_wake(0, 0, SPARSE_SNAPSHOT_THRESHOLD, false));
        assert!(should_attempt_a11y_wake(42, 0, SPARSE_SNAPSHOT_THRESHOLD, false));
        assert!(should_attempt_a11y_wake(42, 3, SPARSE_SNAPSHOT_THRESHOLD, false));
        assert!(!should_attempt_a11y_wake(42, 4, SPARSE_SNAPSHOT_THRESHOLD, false));
        assert!(!should_attempt_a11y_wake(42, 0, SPARSE_SNAPSHOT_THRESHOLD, true));
        assert!(should_attempt_a11y_wake(99, 0, 0, false));
        assert!(!should_attempt_a11y_wake(99, 1, 0, false));
    }

    #[test]
    fn woken_hwnd_cache_is_bounded_lru() {
        let mut cache = WokenHwndCache::new(3);
        assert!(!cache.mark_woken(0, 100));
        assert!(!cache.mark_woken(10, 0));
        assert_eq!(cache.len(), 0);

        assert!(cache.mark_woken(10, 100));
        assert!(cache.mark_woken(20, 200));
        assert!(cache.mark_woken(30, 300));
        assert_eq!(cache.len(), 3);

        // Re-marking (10, 100) refreshes it to MRU and reports false (already woken).
        assert!(!cache.mark_woken(10, 100));
        assert_eq!(cache.len(), 3);

        // Inserting (40, 400) must evict LRU entry (20, 200), keeping 30, 10, 40.
        assert!(cache.mark_woken(40, 400));
        assert_eq!(cache.len(), 3);
        assert!(!cache.contains(20, 200));
        assert!(cache.contains(10, 100));
        assert!(cache.contains(30, 300));
        assert!(cache.contains(40, 400));
    }

    #[test]
    fn woken_hwnd_cache_invalidates_on_pid_change() {
        let mut cache = WokenHwndCache::new(3);
        assert!(cache.mark_woken(42, 1001));
        assert!(cache.contains(42, 1001));
        assert!(!cache.contains(42, 2002));

        // Recycled HWND owned by a new PID must return true and replace old entry.
        assert!(cache.mark_woken(42, 2002));
        assert_eq!(cache.len(), 1);
        assert!(!cache.contains(42, 1001));
        assert!(cache.contains(42, 2002));
        assert!(!cache.mark_woken(42, 2002));
    }

    #[test]
    fn snapshot_dfs_fallback_triggers_when_no_descendants_added() {
        assert!(should_fallback_to_dfs(0));
        assert!(!should_fallback_to_dfs(1));
        assert!(!should_fallback_to_dfs(5));
    }
}
