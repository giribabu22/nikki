use super::reach::out_of_view;
use super::*;
use crate::locate::{Located, MatchKind, Purpose, Wanted, clean_label, is_control, label_of, locate};
use crate::look::{LookNode, LookSurface, MAX_LOOK_NODES, TopWindow, UiLook, WindowFacts, belongs_with};
use crate::scene_types::{AppWindows, MatchStatus, Press, Pressed, SceneNode, UiLive, UiMatch, UiScene};
use std::collections::HashSet;
use std::hash::{DefaultHasher, Hash, Hasher};
use std::time::Instant;
use windows::Win32::Graphics::Dwm::{DWMWA_CLOAKED, DwmGetWindowAttribute};
use windows::Win32::UI::Accessibility::{
    IUIAutomationRangeValuePattern, IUIAutomationScrollItemPattern, IUIAutomationSelectionPattern,
    IUIAutomationTextPattern, UIA_E_ELEMENTNOTAVAILABLE, UIA_E_ELEMENTNOTENABLED, UIA_E_INVALIDOPERATION,
    UIA_E_NOTSUPPORTED, UIA_RangeValuePatternId, UIA_ScrollItemPatternId, UIA_SelectionPatternId,
    UIA_TextPatternId,
};
use windows::Win32::UI::WindowsAndMessaging::{
    GW_OWNER, GWL_STYLE, GetLastActivePopup, GetWindow, GetWindowLongPtrW, GetWindowTextW, WS_CAPTION, WS_DISABLED,
};

const MAX_WALK_NODES: usize = 3_000;
const MAX_CACHED_ELEMENTS: usize = 6_000;
const MAX_PARENTS: usize = 14;
const MAX_OWNERS: usize = 16;
const MAX_TEXT_CHARS: i32 = 40_000;
const SCENE_TIMEOUT_MS: u64 = 6_000;
const PRESS_WAIT_MS: u64 = 450;
const VALUE_WAIT_MS: u64 = 1_800;
const EDIT_MULTILINE: isize = 0x0004;

pub(super) type Walked = Vec<(IUIAutomationElement, UiNode)>;

pub(super) enum SceneCommand {
    Scene { hwnds: Vec<isize>, cap: usize, reply: oneshot::Sender<Result<UiScene, UiaError>> },
    Look { hwnds: Vec<isize>, light: bool, reply: oneshot::Sender<Result<UiLook, UiaError>> },
    Locate {
        hwnds: Vec<isize>,
        text: String,
        role: Option<String>,
        purpose: Purpose,
        reveal: bool,
        reply: oneshot::Sender<Result<UiMatch, UiaError>>,
    },
    Live { element_id: String, with_text: bool, reply: oneshot::Sender<Result<Option<UiLive>, UiaError>> },
    ClickPoint { element_id: String, reply: oneshot::Sender<Result<Option<(i32, i32)>, UiaError>> },
    Press { element_id: String, press: Press, reply: oneshot::Sender<Result<Pressed, UiaError>> },
    HoldsFocus { element_id: String, reply: oneshot::Sender<Result<bool, UiaError>> },
}

pub(super) fn dispatch(state: &mut WorkerState, cmd: SceneCommand) {
    match cmd {
        SceneCommand::Scene { hwnds, cap, reply } => {
            let _ = reply.send(state.handle_scene(&hwnds, cap));
        }
        SceneCommand::Look { hwnds, light, reply } => {
            let _ = reply.send(Ok(state.handle_look(&hwnds, light)));
        }
        SceneCommand::Locate { hwnds, text, role, purpose, reveal, reply } => {
            let _ = reply.send(state.handle_locate(&hwnds, &Wanted::new(&text, role.as_deref()), purpose, reveal));
        }
        SceneCommand::Live { element_id, with_text, reply } => {
            let _ = reply.send(Ok(state.get_element(&element_id).and_then(|e| state.read_live(&e, with_text))));
        }
        SceneCommand::ClickPoint { element_id, reply } => {
            let _ = reply.send(state.handle_click_point(&element_id));
        }
        SceneCommand::Press { element_id, press, reply } => {
            let _ = reply.send(state.handle_press(&element_id, press));
        }
        SceneCommand::HoldsFocus { element_id, reply } => {
            let _ = reply.send(state.handle_holds_focus(&element_id));
        }
    }
}

fn is_cloaked(hwnd: HWND) -> bool {
    let mut cloaked = 0u32;
    let read = unsafe {
        DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, (&mut cloaked as *mut u32).cast(), std::mem::size_of::<u32>() as u32)
    };
    read.is_ok() && cloaked != 0
}

fn quick_title(hwnd: HWND) -> String {
    let mut buf = [0u16; 512];
    let len = unsafe { GetWindowTextW(hwnd, &mut buf) };
    String::from_utf16_lossy(&buf[..len.max(0) as usize])
}

pub fn root_owner(hwnd: isize) -> isize {
    let top = unsafe { GetAncestor(to_hwnd(hwnd), GA_ROOT) }.0 as isize;
    let mut current = if top != 0 { top } else { hwnd };
    for _ in 0..MAX_OWNERS {
        match unsafe { GetWindow(to_hwnd(current), GW_OWNER) } {
            Ok(owner) if !owner.0.is_null() => current = owner.0 as isize,
            _ => break,
        }
    }
    current
}

pub fn window_facts(hwnd: isize) -> Option<WindowFacts> {
    if !is_valid_hwnd(hwnd) {
        return None;
    }
    let handle = to_hwnd(hwnd);
    let mut pid = 0u32;
    let tid = unsafe { GetWindowThreadProcessId(handle, Some(&mut pid)) };
    let mut raw = RECT::default();
    let rect = if unsafe { GetWindowRect(handle, &mut raw) }.is_ok() { win_rect_to_rect(raw) } else { Rect::default() };
    let style = unsafe { GetWindowLongPtrW(handle, GWL_STYLE) } as u32;
    Some(WindowFacts {
        hwnd,
        pid,
        tid,
        root_owner: root_owner(hwnd),
        class_name: read_window_class(handle),
        title: quick_title(handle),
        rect,
        visible: unsafe { IsWindowVisible(handle) }.as_bool(),
        cloaked: is_cloaked(handle),
        minimized: unsafe { IsIconic(handle) }.as_bool(),
        enabled: style & WS_DISABLED.0 == 0,
        captioned: style & WS_CAPTION.0 == WS_CAPTION.0,
    })
}

unsafe extern "system" fn collect_visible_cb(hwnd: HWND, lparam: LPARAM) -> BOOL {
    let out = unsafe { &mut *(lparam.0 as *mut Vec<isize>) };
    if unsafe { IsWindowVisible(hwnd) }.as_bool() {
        out.push(hwnd.0 as isize);
    }
    BOOL(1)
}

fn visible_windows() -> Vec<WindowFacts> {
    let mut handles: Vec<isize> = Vec::new();
    let _ = unsafe { EnumWindows(Some(collect_visible_cb), LPARAM(&mut handles as *mut _ as isize)) };
    handles.into_iter().filter_map(window_facts).collect()
}

pub fn app_windows(hwnd: isize) -> Option<AppWindows> {
    let main = window_facts(hwnd)?;
    let info = window_info_from_hwnd(hwnd, false);
    let inner_hwnd = unwrap_uwp_core_window(hwnd, &info);
    let inner = if inner_hwnd != hwnd { window_facts(inner_hwnd) } else { None };
    let popups = visible_windows().into_iter().filter(|w| belongs_with(w, &main, inner.as_ref())).collect();
    let last_active = unsafe { GetLastActivePopup(to_hwnd(hwnd)) }.0 as isize;
    Some(AppWindows { main, popups, last_active })
}

fn hash_text(text: &str) -> u64 {
    let mut hasher = DefaultHasher::new();
    text.hash(&mut hasher);
    hasher.finish()
}

fn is_noise(node: &UiNode) -> bool {
    matches!(node.role.as_str(), "scrollbar" | "thumb" | "titlebar" | "tooltip") || node.rect.is_empty() && !node.has_focus
}

fn is_plain(node: &UiNode) -> bool {
    matches!(node.role.as_str(), "text" | "img" | "group" | "pane" | "ctrl" | "header" | "status")
        && !is_control(node)
}

fn rank(node: &UiNode) -> u8 {
    let named = !node.name.trim().is_empty() || !node.automation_id.trim().is_empty();
    if node.has_focus || node.layer == Some(UiLayer::Dialog) {
        0
    } else if is_control(node) && named {
        1
    } else if is_control(node) {
        2
    } else if node.role == "text" {
        3
    } else {
        4
    }
}

fn says_busy(node: &UiNode) -> bool {
    if !is_plain(node) && node.role != "progress" {
        return false;
    }
    let low = clean_label(&node.name);
    low.len() <= 60
        && ["loading", "please wait", "working on it", "just a moment", "one moment", "connecting", "getting things ready"]
            .iter()
            .any(|part| low.starts_with(part))
}

pub(crate) fn pick_for_scene(nodes: &[UiNode], cap: usize) -> Vec<usize> {
    let labels: Vec<(String, Rect)> = nodes
        .iter()
        .filter(|n| is_control(n) && !n.name.trim().is_empty())
        .map(|n| (clean_label(&n.name), n.rect))
        .collect();
    let repeats = |node: &UiNode| {
        let label = clean_label(&node.name);
        let (x, y) = node.rect.center();
        labels.iter().any(|(name, rect)| *name == label && rect.contains_point(x, y))
    };
    let mut keep: Vec<usize> = nodes
        .iter()
        .enumerate()
        .filter(|(_, n)| !is_noise(n))
        .filter(|(_, n)| !is_plain(n) || (!n.name.trim().is_empty() && !repeats(n)))
        .map(|(index, _)| index)
        .collect();
    if keep.len() > cap {
        keep.sort_by_key(|index| (rank(&nodes[*index]), *index));
        keep.truncate(cap);
        keep.sort_unstable();
    }
    keep
}

fn never_delivered(err: &windows_core::Error) -> bool {
    [UIA_E_ELEMENTNOTAVAILABLE, UIA_E_ELEMENTNOTENABLED, UIA_E_NOTSUPPORTED, UIA_E_INVALIDOPERATION]
        .contains(&(err.code().0 as u32))
}

fn settle(call: windows_core::Result<()>, what: &str) -> Pressed {
    match call {
        Ok(()) => Pressed::Done,
        Err(err) if never_delivered(&err) => Pressed::Unavailable(format!("{what} was refused by the control.")),
        Err(err) => Pressed::Unsure(format!("{what} failed: 0x{:08x}", err.code().0 as u32)),
    }
}

macro_rules! with_pattern {
    ($elem:expr, $pattern:ty, $id:expr, $what:expr, |$p:ident| $call:expr) => {
        match unsafe { $elem.GetCurrentPatternAs::<$pattern>($id) } {
            Ok($p) => settle(unsafe { $call }, $what),
            Err(_) => Pressed::Unavailable(format!("{} is unavailable.", $what)),
        }
    };
}

pub(super) fn press_element(elem: &IUIAutomationElement, press: &Press) -> Pressed {
    match press {
        Press::Invoke => with_pattern!(elem, IUIAutomationInvokePattern, UIA_InvokePatternId, "Invoke", |p| p.Invoke()),
        Press::Default => with_pattern!(
            elem,
            IUIAutomationLegacyIAccessiblePattern,
            UIA_LegacyIAccessiblePatternId,
            "Default action",
            |p| p.DoDefaultAction()
        ),
        Press::Toggle => with_pattern!(elem, IUIAutomationTogglePattern, UIA_TogglePatternId, "Toggle", |p| p.Toggle()),
        Press::Select => {
            with_pattern!(elem, IUIAutomationSelectionItemPattern, UIA_SelectionItemPatternId, "Select", |p| p.Select())
        }
        Press::Expand => {
            with_pattern!(elem, IUIAutomationExpandCollapsePattern, UIA_ExpandCollapsePatternId, "Expand", |p| p.Expand())
        }
        Press::Collapse => {
            with_pattern!(elem, IUIAutomationExpandCollapsePattern, UIA_ExpandCollapsePatternId, "Collapse", |p| p.Collapse())
        }
        Press::Reveal => {
            with_pattern!(elem, IUIAutomationScrollItemPattern, UIA_ScrollItemPatternId, "Scroll into view", |p| p.ScrollIntoView())
        }
        Press::Focus => settle(unsafe { elem.SetFocus() }, "Focus"),
        Press::Value(text) => {
            let value = BSTR::from(text.as_str());
            with_pattern!(elem, IUIAutomationValuePattern, UIA_ValuePatternId, "Value", |p| p.SetValue(&value))
        }
        Press::Range(value) => {
            with_pattern!(elem, IUIAutomationRangeValuePattern, UIA_RangeValuePatternId, "Range", |p| p.SetValue(*value))
        }
        Press::Scroll(direction) => {
            let (across, down) = match direction {
                ScrollDirection::Up => (ScrollAmount_NoAmount, ScrollAmount_LargeDecrement),
                ScrollDirection::Down => (ScrollAmount_NoAmount, ScrollAmount_LargeIncrement),
                ScrollDirection::Left => (ScrollAmount_LargeDecrement, ScrollAmount_NoAmount),
                ScrollDirection::Right => (ScrollAmount_LargeIncrement, ScrollAmount_NoAmount),
            };
            with_pattern!(elem, IUIAutomationScrollPattern, UIA_ScrollPatternId, "Scroll", |p| p.Scroll(across, down))
        }
    }
}

impl WorkerState {
    fn walk(&mut self, hwnd: isize, seen: &mut HashSet<Vec<i32>>) -> Result<Walked, UiaError> {
        let info = WindowInfo { hwnd, class_name: read_window_class(to_hwnd(hwnd)), ..WindowInfo::default() };
        let uia_hwnd = unwrap_uwp_core_window(hwnd, &info);
        let mut found = self.walk_once(uia_hwnd)?;
        if self.try_wake_lazy_a11y(uia_hwnd, found.len(), SPARSE_SNAPSHOT_THRESHOLD) {
            found = self.walk_once(uia_hwnd)?;
        }
        self.add_legacy_children(uia_hwnd, &mut found);
        found.retain(|(_, node)| node.runtime_id.is_empty() || seen.insert(node.runtime_id.clone()));
        Ok(found)
    }

    fn walk_once(&self, uia_hwnd: isize) -> Result<Walked, UiaError> {
        let root = unsafe { self.automation.ElementFromHandleBuildCache(to_hwnd(uia_hwnd), &self.cache_request) }
            .map_err(|e| UiaError::StaleTarget(format!("Window can't be read: {e}")))?;
        let mut out = self.find_all(&root, &self.onscreen_condition, false);
        if out.is_empty() {
            let mut stack: Vec<(IUIAutomationElement, usize)> = vec![(root.clone(), 0)];
            while let Some((elem, depth)) = stack.pop() {
                if out.len() >= MAX_WALK_NODES {
                    break;
                }
                if depth < MAX_SNAPSHOT_DEPTH {
                    stack.extend(self.children(&elem).into_iter().rev().map(|child| (child, depth + 1)));
                }
                if let Some(node) = extract_cached_node(&elem).filter(|_| depth > 0) {
                    out.push((elem, node));
                }
            }
        }
        if out.is_empty()
            && let Some(node) = extract_cached_node(&root)
        {
            out.push((root, node));
        }
        Ok(out)
    }

    fn find_all(&self, root: &IUIAutomationElement, condition: &IUIAutomationCondition, hidden: bool) -> Walked {
        let Ok(found) = (unsafe { root.FindAllBuildCache(TreeScope_Descendants, condition, &self.cache_request) }) else {
            return Vec::new();
        };
        let len = unsafe { found.Length() }.unwrap_or(0).max(0) as usize;
        (0..len.min(MAX_WALK_NODES))
            .filter_map(|index| {
                let elem = unsafe { found.GetElement(index as i32) }.ok()?;
                let node = if hidden { read_cached_node(&elem) } else { extract_cached_node(&elem) }?;
                Some((elem, node))
            })
            .collect()
    }

    fn handle_scene(&mut self, hwnds: &[isize], cap: usize) -> Result<UiScene, UiaError> {
        self.reset_cache();
        let started = Instant::now();
        let mut seen = HashSet::new();
        let mut out = UiScene::default();
        let mut failure = None;
        for (position, &hwnd) in hwnds.iter().enumerate() {
            let walked = match self.walk(hwnd, &mut seen) {
                Ok(walked) => walked,
                Err(err) => {
                    failure = Some(err);
                    continue;
                }
            };
            out.busy |= walked.iter().any(|(_, n)| says_busy(n));
            let nodes: Vec<UiNode> = walked.iter().map(|(_, n)| n.clone()).collect();
            let room = cap.saturating_sub(out.nodes.len());
            let share = if position + 1 == hwnds.len() { room } else { room.min((cap * 2 / 3).max(1)) };
            let keep = pick_for_scene(&nodes, share);
            out.total += nodes.iter().filter(|n| !is_noise(n) && (!is_plain(n) || !n.name.trim().is_empty())).count();
            let wanted: HashSet<usize> = keep.into_iter().collect();
            for (index, (elem, mut node)) in walked.into_iter().enumerate() {
                if wanted.contains(&index) {
                    let near = label_of(&node, nodes.iter());
                    node.id = self.store_element(elem);
                    out.nodes.push(SceneNode { node, surface: hwnd, near });
                }
            }
        }
        if out.nodes.is_empty()
            && let Some(err) = failure
        {
            return Err(err);
        }
        out.took_ms = started.elapsed().as_millis() as u64;
        Ok(out)
    }

    fn focus_signature(&self) -> String {
        let Ok(elem) = (unsafe { self.automation.GetFocusedElementBuildCache(&self.cache_request) }) else {
            return String::new();
        };
        read_cached_node(&elem).map(|n| format!("{:?}|{}|{}", n.runtime_id, n.role, n.automation_id)).unwrap_or_default()
    }

    fn handle_look(&mut self, hwnds: &[isize], light: bool) -> UiLook {
        let windows = visible_windows()
            .into_iter()
            .filter(|w| !w.cloaked && !w.rect.is_empty() && !w.title.trim().is_empty() && w.captioned)
            .map(|w| TopWindow { hwnd: w.hwnd, pid: w.pid, title: w.title })
            .collect();
        let mut seen = HashSet::new();
        let mut surfaces = Vec::new();
        let mut busy = false;
        let mut times: HashMap<String, usize> = HashMap::new();
        for &hwnd in hwnds {
            times.clear();
            let Some(facts) = window_facts(hwnd) else { continue };
            let skipped = light || !facts.enabled;
            let walked = if skipped { Vec::new() } else { self.walk(hwnd, &mut seen).unwrap_or_default() };
            let complete = !skipped && !walked.is_empty() && walked.len() < MAX_LOOK_NODES;
            busy |= walked.iter().any(|(_, n)| says_busy(n));
            let nodes = walked
                .into_iter()
                .take(MAX_LOOK_NODES)
                .map(|(_, n)| {
                    let id = if n.runtime_id.is_empty() {
                        format!("{}|{}|{}", n.role, n.automation_id, n.name)
                    } else {
                        format!("{:?}", n.runtime_id)
                    };
                    let nth = times.entry(id.clone()).and_modify(|n| *n += 1).or_insert(0);
                    LookNode {
                        key: if *nth == 0 { id } else { format!("{id}#{nth}") },
                        interactive: is_control(&n),
                        state: n.state.clone().unwrap_or_default(),
                        value: n.value.as_deref().map(hash_text).unwrap_or(0),
                        enabled: n.is_enabled,
                        protected: n.is_protected,
                        rect: n.rect,
                        role: n.role,
                        name: n.name,
                    }
                })
                .collect();
            surfaces.push(LookSurface { hwnd, title: facts.title, enabled: facts.enabled, nodes, complete });
        }
        UiLook {
            foreground: unsafe { GetForegroundWindow() }.0 as isize,
            focus: self.focus_signature(),
            surfaces,
            windows,
            busy,
        }
    }

    fn keep(
        &mut self,
        elem: IUIAutomationElement,
        mut node: UiNode,
        surface: isize,
        near: Option<String>,
    ) -> SceneNode {
        node.id = self.store_element(elem);
        SceneNode { node, surface, near }
    }

    fn handle_locate(
        &mut self,
        hwnds: &[isize],
        wanted: &Wanted,
        purpose: Purpose,
        reveal: bool,
    ) -> Result<UiMatch, UiaError> {
        if self.elements.len() > MAX_CACHED_ELEMENTS {
            self.reset_cache();
        }
        let mut seen = HashSet::new();
        let mut pool: Vec<(IUIAutomationElement, isize)> = Vec::new();
        let mut nodes: Vec<(UiNode, bool)> = Vec::new();
        let mut failure = None;
        for (position, &hwnd) in hwnds.iter().enumerate() {
            match self.walk(hwnd, &mut seen) {
                Ok(walked) => {
                    let front = hwnds.len() > 1 && position + 1 < hwnds.len();
                    for (elem, node) in walked {
                        pool.push((elem, hwnd));
                        nodes.push((node, front));
                    }
                }
                Err(err) => failure = Some(err),
            }
        }
        if nodes.is_empty()
            && let Some(err) = failure
        {
            return Err(err);
        }
        let mut result = locate(&nodes, wanted, purpose);
        if matches!(result, Located::Missing { .. })
            && reveal
            && let Some(revealed) = self.locate_hidden(hwnds, wanted, purpose)?
        {
            return Ok(revealed);
        }
        let (status, kind, indexes) = match &mut result {
            Located::Found { index, kind } => (MatchStatus::Found, Some(*kind), vec![*index]),
            Located::Ambiguous { indexes } => (MatchStatus::Ambiguous, None, std::mem::take(indexes)),
            Located::Missing { suggestions } => (MatchStatus::Missing, None, std::mem::take(suggestions)),
        };
        let kept = indexes
            .into_iter()
            .map(|index| {
                let (elem, surface) = pool[index].clone();
                let near = label_of(&nodes[index].0, nodes.iter().map(|(n, _)| n));
                self.keep(elem, nodes[index].0.clone(), surface, near)
            })
            .collect();
        Ok(UiMatch { status, kind, nodes: kept, revealed: false })
    }

    fn locate_hidden(&mut self, hwnds: &[isize], wanted: &Wanted, purpose: Purpose) -> Result<Option<UiMatch>, UiaError> {
        for &hwnd in hwnds {
            let info = WindowInfo { hwnd, class_name: read_window_class(to_hwnd(hwnd)), ..WindowInfo::default() };
            let uia_hwnd = unwrap_uwp_core_window(hwnd, &info);
            let Ok(root) = (unsafe { self.automation.ElementFromHandle(to_hwnd(uia_hwnd)) }) else { continue };
            let hidden = unsafe { self.automation.CreateNotCondition(&self.onscreen_condition) }
                .map_err(|e| UiaError::Com(format!("CreateNotCondition failed: {e}")))?;
            let walked = self.find_all(&root, &hidden, true);
            let nodes: Vec<(UiNode, bool)> = walked
                .iter()
                .enumerate()
                .map(|(index, (_, node))| {
                    let mut node = node.clone();
                    let left = index as i32 * 4;
                    node.rect = Rect { left, top: 0, right: left + 1, bottom: 1 };
                    (node, false)
                })
                .collect();
            let hit = match locate(&nodes, wanted, purpose) {
                Located::Found { index, kind } if !matches!(kind, MatchKind::Role | MatchKind::NearLabel) => {
                    Some((walked[index].0.clone(), kind)).filter(|(elem, _)| self.bring_into_view(elem))
                }
                _ => self.realize_named(&root, &wanted.spellings()).map(|elem| (elem, MatchKind::Exact)),
            };
            let Some((elem, kind)) = hit else { continue };
            let Ok(fresh) = (unsafe { elem.BuildUpdatedCache(&self.cache_request) }) else { continue };
            let Some(node) = read_cached_node(&fresh).filter(|n| !n.rect.is_empty()) else { continue };
            let kept = self.keep(fresh, node, hwnd, None);
            return Ok(Some(UiMatch { status: MatchStatus::Found, kind: Some(kind), nodes: vec![kept], revealed: true }));
        }
        Ok(None)
    }

    fn read_live(&self, elem: &IUIAutomationElement, with_text: bool) -> Option<UiLive> {
        let fresh = unsafe { elem.BuildUpdatedCache(&self.cache_request) }.ok()?;
        let node = read_cached_node(&fresh)?;
        let offscreen = unsafe { fresh.CachedIsOffscreen() }.is_ok_and(|b| b.as_bool()) && out_of_view(&fresh);
        let selected = cached_bool(&fresh, UIA_IsSelectionItemPatternAvailablePropertyId)
            .then(|| cached_bool(&fresh, UIA_SelectionItemIsSelectedPropertyId));
        let expanded = cached_i32(&fresh, UIA_ExpandCollapseExpandCollapseStatePropertyId)
            .filter(|state| (0..=2).contains(state) && cached_bool(&fresh, UIA_IsExpandCollapsePatternAvailablePropertyId))
            .map(|state| state != 0);
        let mut live = UiLive { offscreen, selected, expanded, ..UiLive::default() };
        if let Ok(value) = unsafe { fresh.GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId) } {
            live.takes_value = true;
            live.read_only = unsafe { value.CurrentIsReadOnly() }.map(|b| b.as_bool()).unwrap_or(false);
            if with_text && !node.is_protected {
                live.text = unsafe { value.CurrentValue() }.ok().map(|b| b.to_string());
            }
        }
        if with_text && !node.is_protected && live.text.as_deref().is_none_or(str::is_empty) {
            live.text = self.read_document(&fresh).or(live.text);
        }
        if let Ok(range) = unsafe { fresh.GetCurrentPatternAs::<IUIAutomationRangeValuePattern>(UIA_RangeValuePatternId) } {
            live.range = unsafe { range.CurrentValue() }.ok();
            live.range_limits = unsafe { range.CurrentMinimum().ok().zip(range.CurrentMaximum().ok()) };
        }
        if let Ok(scroll) = unsafe { fresh.GetCurrentPatternAs::<IUIAutomationScrollPattern>(UIA_ScrollPatternId) } {
            live.scrolled = unsafe { scroll.CurrentHorizontalScrollPercent().ok().zip(scroll.CurrentVerticalScrollPercent().ok()) };
            live.can_scroll = unsafe {
                (
                    scroll.CurrentHorizontallyScrollable().map(|b| b.as_bool()).unwrap_or(false),
                    scroll.CurrentVerticallyScrollable().map(|b| b.as_bool()).unwrap_or(false),
                )
            };
        }
        if node.role == "combo"
            && !node.is_protected
            && let Ok(selection) = unsafe { fresh.GetCurrentPatternAs::<IUIAutomationSelectionPattern>(UIA_SelectionPatternId) }
            && let Ok(chosen) = unsafe { selection.GetCurrentSelection() }
        {
            let len = unsafe { chosen.Length() }.unwrap_or(0).clamp(0, 5);
            live.chosen = (0..len)
                .filter_map(|i| unsafe { chosen.GetElement(i).and_then(|e| e.CurrentName()) }.ok())
                .map(|name| name.to_string())
                .collect();
        }
        live.multiline = node.role == "doc" || is_multiline(&fresh);
        live.node = node;
        Some(live)
    }

    fn read_document(&self, elem: &IUIAutomationElement) -> Option<String> {
        let pattern = unsafe { elem.GetCurrentPatternAs::<IUIAutomationTextPattern>(UIA_TextPatternId) }.ok()?;
        let range = unsafe { pattern.DocumentRange() }.ok()?;
        unsafe { range.GetText(MAX_TEXT_CHARS) }.ok().map(|b| b.to_string())
    }

    pub(super) fn parent(&self, elem: &IUIAutomationElement) -> Option<IUIAutomationElement> {
        let walker = unsafe { self.automation.ControlViewWalker() }.ok()?;
        unsafe { walker.GetParentElementBuildCache(elem, &self.cache_request) }.ok()
    }

    fn reaches(&self, elem: &IUIAutomationElement, x: i32, y: i32) -> bool {
        let Ok(hit) = (unsafe { self.automation.ElementFromPointBuildCache(POINT { x, y }, &self.cache_request) }) else {
            return false;
        };
        let mut cursor = Some(hit.clone());
        for _ in 0..MAX_PARENTS {
            let Some(current) = cursor else { break };
            if self.same(&current, elem) {
                return true;
            }
            if read_cached_node(&current).is_some_and(|n| is_control(&n) && n.is_enabled) {
                break;
            }
            cursor = self.parent(&current);
        }
        if read_cached_node(&hit).is_some_and(|n| is_control(&n)) {
            return false;
        }
        let mut cursor = self.parent(elem);
        for _ in 0..MAX_PARENTS {
            let Some(current) = cursor else { break };
            if self.same(&current, &hit) {
                return true;
            }
            cursor = self.parent(&current);
        }
        false
    }

    fn handle_click_point(&self, element_id: &str) -> Result<Option<(i32, i32)>, UiaError> {
        let elem = self.get_element(element_id).ok_or_else(|| UiaError::StaleTarget("element not cached".into()))?;
        let rect = unsafe { elem.CurrentBoundingRectangle() }
            .map(win_rect_to_rect)
            .map_err(|_| UiaError::StaleTarget("That control is gone.".into()))?;
        if rect.is_empty() {
            return Ok(None);
        }
        let mut points = Vec::new();
        let mut given = POINT::default();
        if unsafe { elem.GetClickablePoint(&mut given) }.map(|b| b.as_bool()).unwrap_or(false)
            && rect.contains_point(given.x, given.y)
        {
            points.push((given.x, given.y));
        }
        points.push(rect.center());
        let at = |fx: i32, fy: i32| (rect.left + rect.width() * fx / 100, rect.top + rect.height() * fy / 100);
        points.extend([at(25, 50), at(75, 50), at(50, 25), at(50, 75), at(12, 50), at(88, 50)]);
        points.dedup();
        Ok(points.into_iter().find(|&(x, y)| self.reaches(&elem, x, y)))
    }

    fn handle_press(&self, element_id: &str, press: Press) -> Result<Pressed, UiaError> {
        let elem = self.get_element(element_id).ok_or_else(|| UiaError::StaleTarget("element not cached".into()))?;
        if press == Press::Reveal {
            let seen = self.bring_into_view(&elem);
            return Ok(if seen { Pressed::Done } else { Pressed::Unavailable("It can't be scrolled into view.".into()) });
        }
        let wait = match press {
            Press::Value(_) => VALUE_WAIT_MS,
            _ => PRESS_WAIT_MS,
        };
        if matches!(press, Press::Value(_) | Press::Range(_)) {
            let node = unsafe { elem.BuildUpdatedCache(&self.cache_request) }
                .ok()
                .and_then(|fresh| read_cached_node(&fresh))
                .ok_or_else(|| UiaError::StaleTarget("That control is gone.".into()))?;
            if node.is_protected {
                return Err(UiaError::ProtectedField);
            }
        }
        let agile = AgileReference::new(&elem)
            .map_err(|e| UiaError::Com(format!("failed to create agile reference: {e}")))?;
        let (tx, rx) = mpsc::channel();
        std::thread::Builder::new()
            .name("nikki-uia-press".to_string())
            .spawn(move || {
                let Ok(_com) = ComGuard::init_mta() else { return };
                if let Ok(elem) = agile.resolve() {
                    let _ = tx.send(press_element(&elem, &press));
                }
            })
            .map_err(|err| UiaError::Com(format!("failed to spawn press thread: {err}")))?;
        match rx.recv_timeout(Duration::from_millis(wait)) {
            Ok(pressed) => Ok(pressed),
            Err(mpsc::RecvTimeoutError::Timeout) => Ok(Pressed::StillRunning),
            Err(mpsc::RecvTimeoutError::Disconnected) => Err(UiaError::Disconnected),
        }
    }

    fn handle_holds_focus(&self, element_id: &str) -> Result<bool, UiaError> {
        let elem = self.get_element(element_id).ok_or_else(|| UiaError::StaleTarget("element not cached".into()))?;
        let Ok(focused) = (unsafe { self.automation.GetFocusedElementBuildCache(&self.cache_request) }) else {
            return Ok(false);
        };
        let mut cursor = Some(focused);
        for _ in 0..MAX_PARENTS {
            let Some(current) = cursor else { break };
            if self.same(&current, &elem) {
                return Ok(true);
            }
            cursor = self.parent(&current);
        }
        Ok(false)
    }
}

fn is_multiline(elem: &IUIAutomationElement) -> bool {
    if let Ok(hwnd) = unsafe { elem.CurrentNativeWindowHandle() }
        && !hwnd.0.is_null()
        && read_window_class(hwnd).to_lowercase().contains("edit")
    {
        return unsafe { GetWindowLongPtrW(hwnd, GWL_STYLE) } & EDIT_MULTILINE != 0;
    }
    unsafe { elem.CurrentAriaProperties() }.is_ok_and(|p| p.to_string().to_lowercase().contains("multiline=true"))
}

impl UiaEngine {
    async fn ask<T>(
        &self,
        build: impl FnOnce(oneshot::Sender<Result<T, UiaError>>) -> SceneCommand,
        wait_ms: u64,
    ) -> Result<T, UiaError> {
        self.run(|reply| UiaCommand::Scene(build(reply)), wait_ms).await
    }

    pub async fn scene(&self, hwnds: Vec<isize>, cap: usize) -> Result<UiScene, UiaError> {
        self.ask(|reply| SceneCommand::Scene { hwnds, cap, reply }, SCENE_TIMEOUT_MS).await
    }

    pub async fn look(&self, hwnds: Vec<isize>, light: bool) -> Result<UiLook, UiaError> {
        self.ask(|reply| SceneCommand::Look { hwnds, light, reply }, SCENE_TIMEOUT_MS).await
    }

    pub async fn locate(
        &self,
        hwnds: Vec<isize>,
        text: &str,
        role: Option<&str>,
        purpose: Purpose,
        reveal: bool,
    ) -> Result<UiMatch, UiaError> {
        let (text, role) = (text.to_string(), role.map(str::to_string));
        self.ask(|reply| SceneCommand::Locate { hwnds, text, role, purpose, reveal, reply }, SCENE_TIMEOUT_MS).await
    }

    pub async fn live(&self, element_id: &str, with_text: bool) -> Result<Option<UiLive>, UiaError> {
        let element_id = element_id.to_string();
        self.ask(|reply| SceneCommand::Live { element_id, with_text, reply }, DEFAULT_OP_TIMEOUT_MS).await
    }

    pub async fn click_point(&self, element_id: &str) -> Result<Option<(i32, i32)>, UiaError> {
        let element_id = element_id.to_string();
        self.ask(|reply| SceneCommand::ClickPoint { element_id, reply }, DEFAULT_OP_TIMEOUT_MS).await
    }

    pub async fn press(&self, element_id: &str, press: Press) -> Result<Pressed, UiaError> {
        let element_id = element_id.to_string();
        self.ask(|reply| SceneCommand::Press { element_id, press, reply }, DEFAULT_OP_TIMEOUT_MS).await
    }

    pub async fn holds_focus(&self, element_id: &str) -> Result<bool, UiaError> {
        let element_id = element_id.to_string();
        self.ask(|reply| SceneCommand::HoldsFocus { element_id, reply }, DEFAULT_OP_TIMEOUT_MS).await
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn node(role: &str, name: &str, left: i32) -> UiNode {
        UiNode {
            role: role.into(),
            name: name.into(),
            rect: Rect { left, top: 0, right: left + 50, bottom: 20 },
            is_enabled: true,
            ..UiNode::default()
        }
    }

    #[test]
    fn controls_are_kept_before_plain_text_when_space_is_short() {
        let mut nodes: Vec<UiNode> = (0..20).map(|i| node("text", &format!("Line {i}"), i * 60)).collect();
        nodes.push(node("btn", "Save", 2_000));
        nodes.push(node("btn", "Cancel", 2_100));
        let kept = pick_for_scene(&nodes, 4);
        assert_eq!(kept.len(), 4);
        assert!(kept.contains(&20) && kept.contains(&21));
        assert!(kept.windows(2).all(|w| w[0] < w[1]));
    }

    #[test]
    fn captions_inside_controls_are_not_repeated() {
        let mut button = node("btn", "Save", 0);
        button.rect = Rect { left: 0, top: 0, right: 200, bottom: 40 };
        let nodes = vec![button, node("text", "Save", 20), node("text", "Total: 4", 400), node("scrollbar", "Vertical", 500)];
        assert_eq!(pick_for_scene(&nodes, 60), vec![0, 2]);
    }

    #[test]
    fn text_that_only_claims_to_be_clickable_is_still_a_caption() {
        let mut button = node("btn", "Run", 0);
        button.rect = Rect { left: 0, top: 0, right: 200, bottom: 40 };
        let mut caption = node("text", "Run", 20);
        caption.actions = vec![UiAction::Invoke];
        let mut other = node("text", "3 files changed", 400);
        other.actions = vec![UiAction::Invoke];
        assert_eq!(pick_for_scene(&[button, caption, other], 60), vec![0, 2]);
    }

    #[test]
    fn loading_messages_mark_the_window_busy() {
        assert!(says_busy(&node("text", "Loading…", 0)));
        assert!(says_busy(&node("progress", "Please wait", 0)));
        assert!(!says_busy(&node("btn", "Loading dock", 0)));
        assert!(!says_busy(&node("text", "Finished loading", 0)));
    }
}
