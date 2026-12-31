use crate::types::Rect;
use std::collections::{HashMap, HashSet};

pub const MAX_LOOK_NODES: usize = 1_500;
const MAX_NAMED_CHANGES: usize = 6;

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct WindowFacts {
    pub hwnd: isize,
    pub pid: u32,
    pub tid: u32,
    pub root_owner: isize,
    pub class_name: String,
    pub title: String,
    pub rect: Rect,
    pub visible: bool,
    pub cloaked: bool,
    pub minimized: bool,
    pub enabled: bool,
    pub captioned: bool,
}

const DECORATION_CLASSES: &[&str] = &[
    "tooltips_class32",
    "sysshadow",
    "ime",
    "msctfime ui",
    "default ime",
    "cicerouiwndframe",
    "gdi+ hook window class",
    "foregroundstaging",
];

const TRANSIENT_CLASS_PARTS: &[&str] = &[
    "#32768",
    "#32770",
    "combolbox",
    "popup",
    "net ui tool window",
    "nuidialog",
    "msocommandbar",
    "chrome_widgetwin_2",
    "dropdown",
    "xaml_windowed",
    "tooltip",
    "menu",
    "autocomplete",
    "auto-suggest",
    "sunawtwindow",
];

fn is_decoration(class_name: &str) -> bool {
    let low = class_name.trim().to_lowercase();
    DECORATION_CLASSES.contains(&low.as_str()) || low.contains("tooltip")
}

fn is_transient(class_name: &str) -> bool {
    let low = class_name.trim().to_lowercase();
    TRANSIENT_CLASS_PARTS.iter().any(|part| low.contains(part))
}

pub fn belongs_with(window: &WindowFacts, main: &WindowFacts, inner: Option<&WindowFacts>) -> bool {
    if window.hwnd == main.hwnd
        || inner.is_some_and(|i| i.hwnd == window.hwnd)
        || !window.visible
        || window.cloaked
        || window.minimized
        || window.rect.is_empty()
        || is_decoration(&window.class_name)
    {
        return false;
    }
    let owned = window.root_owner == main.hwnd || inner.is_some_and(|i| window.root_owner == i.hwnd);
    if owned {
        return true;
    }
    let same_app = window.pid == main.pid || inner.is_some_and(|i| i.pid == window.pid);
    let same_thread = window.tid == main.tid || inner.is_some_and(|i| i.tid == window.tid);
    let stands_alone = window.root_owner != 0 && window.root_owner != window.hwnd;
    same_app && !stands_alone && is_transient(&window.class_name) && (same_thread || !window.captioned)
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct LookNode {
    pub key: String,
    pub role: String,
    pub name: String,
    pub state: String,
    pub value: u64,
    pub enabled: bool,
    pub protected: bool,
    pub interactive: bool,
    pub rect: Rect,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct LookSurface {
    pub hwnd: isize,
    pub title: String,
    pub enabled: bool,
    pub nodes: Vec<LookNode>,
    pub complete: bool,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct TopWindow {
    pub hwnd: isize,
    pub pid: u32,
    pub title: String,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct UiLook {
    pub foreground: isize,
    pub focus: String,
    pub surfaces: Vec<LookSurface>,
    pub windows: Vec<TopWindow>,
    pub busy: bool,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct NamedChange {
    pub role: String,
    pub name: String,
    pub state: String,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct LookDiff {
    pub opened: Vec<TopWindow>,
    pub closed: Vec<isize>,
    pub retitled: Option<String>,
    pub foreground: Option<isize>,
    pub focus_moved: bool,
    pub appeared: Vec<NamedChange>,
    pub vanished: Vec<NamedChange>,
    pub restated: Vec<NamedChange>,
    pub renamed: Vec<NamedChange>,
    pub revalued: usize,
    pub moved: usize,
}

impl LookDiff {
    pub fn is_reaction(&self) -> bool {
        !self.opened.is_empty() || !self.closed.is_empty() || self.retitled.is_some() || self.has_new_content()
    }

    pub fn has_new_content(&self) -> bool {
        !self.appeared.is_empty()
            || !self.vanished.is_empty()
            || !self.restated.is_empty()
            || !self.renamed.is_empty()
            || self.revalued > 0
    }

    pub fn is_empty(&self) -> bool {
        !self.is_reaction() && !self.focus_moved && self.foreground.is_none() && self.moved == 0
    }
}

pub fn changes_by_itself(before: &str, after: &str) -> bool {
    let shape = |text: &str| -> String {
        let mut out = String::new();
        for c in text.chars() {
            let c = if c.is_ascii_digit() { '0' } else { c };
            if !(c == '0' && out.ends_with('0')) {
                out.push(c);
            }
        }
        out.to_lowercase()
    };
    let (a, b) = (shape(before), shape(after));
    if a != b {
        return false;
    }
    a.contains("0:0")
        || [" ago", "0 sec", "0 min", "elapsed", "remaining", " left", "0 ms", "0ms", " fps", "b/s", "0 kb", "0 mb"]
            .iter()
            .any(|part| a.contains(part))
}

fn named(node: &LookNode) -> NamedChange {
    NamedChange {
        role: node.role.clone(),
        name: if node.protected { String::new() } else { node.name.clone() },
        state: node.state.clone(),
    }
}

fn is_background(node: &LookNode) -> bool {
    matches!(node.role.as_str(), "progress" | "tooltip" | "scrollbar" | "thumb" | "img")
        || (node.name.trim().is_empty() && !node.interactive)
}

fn push(list: &mut Vec<NamedChange>, node: &LookNode) {
    if list.len() < MAX_NAMED_CHANGES {
        list.push(named(node));
    }
}

fn compare_nodes(before: &LookSurface, after: &LookSurface, out: &mut LookDiff) {
    if !before.complete || !after.complete {
        return;
    }
    let old: HashMap<&str, &LookNode> = before.nodes.iter().map(|n| (n.key.as_str(), n)).collect();
    let new: HashSet<&str> = after.nodes.iter().map(|n| n.key.as_str()).collect();
    for node in &after.nodes {
        let Some(was) = old.get(node.key.as_str()) else {
            if !is_background(node) {
                push(&mut out.appeared, node);
            }
            continue;
        };
        if is_background(node) {
            continue;
        }
        if was.state != node.state || was.enabled != node.enabled {
            push(&mut out.restated, node);
        }
        if was.name != node.name && !changes_by_itself(&was.name, &node.name) {
            push(&mut out.renamed, node);
        }
        if was.value != node.value {
            out.revalued += 1;
        }
        if was.rect != node.rect {
            out.moved += 1;
        }
    }
    for node in &before.nodes {
        if !new.contains(node.key.as_str()) && !is_background(node) {
            push(&mut out.vanished, node);
        }
    }
    drop_twins(out);
}

fn drop_twins(out: &mut LookDiff) {
    let mut left = Vec::new();
    for gone in std::mem::take(&mut out.vanished) {
        let twin = out.appeared.iter().position(|n| {
            n.role == gone.role && n.state == gone.state && (n.name == gone.name || changes_by_itself(&gone.name, &n.name))
        });
        match twin {
            Some(index) => {
                out.appeared.remove(index);
            }
            None => left.push(gone),
        }
    }
    out.vanished = left;
}

impl UiLook {
    pub fn changes_since(&self, before: &UiLook) -> LookDiff {
        let mut out = LookDiff::default();
        let had: HashSet<isize> = before.windows.iter().map(|w| w.hwnd).chain(before.surfaces.iter().map(|s| s.hwnd)).collect();
        let has: HashSet<isize> = self.windows.iter().map(|w| w.hwnd).chain(self.surfaces.iter().map(|s| s.hwnd)).collect();
        for window in &self.windows {
            if !had.contains(&window.hwnd) {
                out.opened.push(window.clone());
            }
        }
        for surface in &self.surfaces {
            let listed = out.opened.iter().any(|w| w.hwnd == surface.hwnd);
            let has_controls = surface.nodes.iter().any(|n| n.interactive);
            if !had.contains(&surface.hwnd) && !listed && has_controls {
                out.opened.push(TopWindow { hwnd: surface.hwnd, pid: 0, title: surface.title.clone() });
            }
        }
        for surface in &before.surfaces {
            if !has.contains(&surface.hwnd) && (surface.nodes.is_empty() || surface.nodes.iter().any(|n| n.interactive)) {
                out.closed.push(surface.hwnd);
            }
        }
        if self.foreground != before.foreground {
            out.foreground = Some(self.foreground);
        }
        out.focus_moved = !self.focus.is_empty() && self.focus != before.focus;
        for surface in &self.surfaces {
            let Some(was) = before.surfaces.iter().find(|s| s.hwnd == surface.hwnd) else { continue };
            if was.title != surface.title && !changes_by_itself(&was.title, &surface.title) {
                out.retitled = Some(surface.title.clone());
            }
            compare_nodes(was, surface, &mut out);
        }
        out
    }

    pub fn same_as(&self, other: &UiLook) -> bool {
        let diff = self.changes_since(other);
        !diff.is_reaction() && diff.foreground.is_none() && self.surfaces.len() == other.surfaces.len()
    }
}

pub fn same_text(shown: &str, wanted: &str) -> bool {
    plain_text(shown) == plain_text(wanted)
}

pub fn plain_text(text: &str) -> String {
    let unified = text.replace("\r\n", "\n").replace(['\r', '\u{b}', '\u{2028}', '\u{2029}'], "\n").replace('\u{a0}', " ");
    unified
        .split('\n')
        .map(str::trim_end)
        .collect::<Vec<_>>()
        .join("\n")
        .trim_end_matches('\n')
        .to_string()
}

pub fn count_text(shown: &str, wanted: &str) -> usize {
    let (shown, wanted) = (plain_text(shown), plain_text(wanted));
    if wanted.is_empty() { 0 } else { shown.matches(wanted.as_str()).count() }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn window(hwnd: isize) -> WindowFacts {
        WindowFacts {
            hwnd,
            pid: 10,
            tid: 100,
            root_owner: hwnd,
            class_name: "AppWindow".into(),
            rect: Rect { left: 0, top: 0, right: 800, bottom: 600 },
            visible: true,
            enabled: true,
            captioned: true,
            ..WindowFacts::default()
        }
    }

    fn node(key: &str, role: &str, name: &str) -> LookNode {
        LookNode {
            key: key.into(),
            role: role.into(),
            name: name.into(),
            enabled: true,
            interactive: matches!(role, "btn" | "menu" | "edit"),
            ..LookNode::default()
        }
    }

    fn look(nodes: Vec<LookNode>) -> UiLook {
        UiLook {
            foreground: 1,
            focus: "f".into(),
            surfaces: vec![LookSurface { hwnd: 1, title: "App".into(), enabled: true, nodes, complete: true }],
            windows: vec![TopWindow { hwnd: 1, pid: 10, title: "App".into() }],
            busy: false,
        }
    }

    #[test]
    fn dialogs_menus_and_dropdowns_belong_to_their_window() {
        let main = window(1);
        let dialog = WindowFacts { root_owner: 1, pid: 77, class_name: "#32770".into(), ..window(2) };
        assert!(belongs_with(&dialog, &main, None));
        let dropdown = WindowFacts { class_name: "ComboLBox".into(), captioned: false, ..window(3) };
        assert!(belongs_with(&dropdown, &main, None));
        let menu = WindowFacts { class_name: "#32768".into(), root_owner: 1, captioned: false, ..window(4) };
        assert!(belongs_with(&menu, &main, None));
    }

    #[test]
    fn other_windows_are_never_mistaken_for_popups() {
        let main = window(1);
        assert!(!belongs_with(&window(2), &main, None));
        assert!(!belongs_with(&main, &main, None));
        let foreign = WindowFacts { pid: 11, class_name: "#32768".into(), ..window(3) };
        assert!(!belongs_with(&foreign, &main, None));
        let sibling_dialog = WindowFacts { root_owner: 9, class_name: "#32770".into(), ..window(4) };
        assert!(!belongs_with(&sibling_dialog, &main, None));
        for hidden in [
            WindowFacts { visible: false, root_owner: 1, ..window(5) },
            WindowFacts { cloaked: true, root_owner: 1, ..window(5) },
            WindowFacts { minimized: true, root_owner: 1, ..window(5) },
            WindowFacts { class_name: "tooltips_class32".into(), root_owner: 1, ..window(5) },
            WindowFacts { rect: Rect::default(), root_owner: 1, ..window(5) },
        ] {
            assert!(!belongs_with(&hidden, &main, None), "{hidden:?}");
        }
    }

    #[test]
    fn a_store_app_popup_belongs_to_the_frame_around_it() {
        let frame = window(1);
        let core = WindowFacts { pid: 55, tid: 550, class_name: "Windows.UI.Core.CoreWindow".into(), ..window(2) };
        let popup = WindowFacts { pid: 55, tid: 550, class_name: "Xaml_WindowedPopupClass".into(), captioned: false, ..window(3) };
        assert!(!belongs_with(&popup, &frame, None));
        assert!(belongs_with(&popup, &frame, Some(&core)));
    }

    #[test]
    fn a_new_window_or_dialog_is_a_reaction() {
        let before = look(vec![node("a", "btn", "Save")]);
        let mut after = before.clone();
        after.windows.push(TopWindow { hwnd: 2, pid: 10, title: "Save As".into() });
        let diff = after.changes_since(&before);
        assert!(diff.is_reaction());
        assert_eq!(diff.opened[0].title, "Save As");
        assert_eq!(before.changes_since(&after).closed, Vec::<isize>::new());
    }

    #[test]
    fn a_closed_popup_is_a_reaction() {
        let mut before = look(vec![node("a", "btn", "Save")]);
        before.surfaces.push(LookSurface { hwnd: 5, enabled: true, nodes: vec![node("m", "menu", "Copy")], complete: true, ..LookSurface::default() });
        let after = look(vec![node("a", "btn", "Save")]);
        assert_eq!(after.changes_since(&before).closed, vec![5]);
    }

    #[test]
    fn a_hint_bubble_is_not_a_reaction() {
        let before = look(vec![node("a", "btn", "Save")]);
        let mut after = before.clone();
        after.surfaces.push(LookSurface { hwnd: 6, enabled: true, nodes: vec![node("t", "text", "Save this file")], complete: true, ..LookSurface::default() });
        assert!(!after.changes_since(&before).is_reaction());
    }

    #[test]
    fn state_name_and_value_changes_are_seen() {
        let before = look(vec![node("a", "btn", "Bold"), node("d", "text", "Display is 5"), node("v", "edit", "Notes")]);
        let mut after = before.clone();
        after.surfaces[0].nodes[0].state = "on".into();
        after.surfaces[0].nodes[1].name = "Display is 57".into();
        after.surfaces[0].nodes[2].value = 9;
        let diff = after.changes_since(&before);
        assert_eq!((diff.restated.len(), diff.renamed.len(), diff.revalued), (1, 1, 1));
        assert_eq!(diff.restated[0].state, "on");
    }

    #[test]
    fn clocks_and_progress_do_not_count() {
        let before = look(vec![node("c", "text", "10:41 AM"), node("p", "progress", "40%"), node("s", "text", "3 seconds ago")]);
        let mut after = before.clone();
        after.surfaces[0].nodes[0].name = "10:42 AM".into();
        after.surfaces[0].nodes[1].name = "57%".into();
        after.surfaces[0].nodes[2].name = "14 seconds ago".into();
        assert!(!after.changes_since(&before).is_reaction());
        assert!(!changes_by_itself("Display is 5", "Display is 57"));
        assert!(!changes_by_itself("Ln 1, Col 1", "Ln 1, Col 9"));
    }

    #[test]
    fn redrawn_controls_with_new_ids_do_not_count() {
        let before = look(vec![node("1", "btn", "Save"), node("2", "btn", "Open")]);
        let after = look(vec![node("9", "btn", "Save"), node("8", "btn", "Open")]);
        assert!(!after.changes_since(&before).is_reaction());
    }

    #[test]
    fn an_incomplete_look_claims_nothing_about_controls() {
        let mut before = look(vec![node("a", "btn", "Save")]);
        before.surfaces[0].complete = false;
        let after = look(vec![node("b", "btn", "Other")]);
        assert!(!after.changes_since(&before).is_reaction());
    }

    #[test]
    fn protected_names_never_leave_a_change() {
        let before = look(vec![]);
        let mut secret = node("s", "edit", "Card number 4111");
        secret.protected = true;
        let after = look(vec![secret]);
        assert_eq!(after.changes_since(&before).appeared[0].name, "");
    }

    #[test]
    fn typed_text_is_compared_without_line_ending_noise() {
        assert!(same_text("one\r\ntwo\r", "one\ntwo"));
        assert!(same_text("one\rtwo", "one\ntwo\n"));
        assert!(!same_text("one two", "one\ntwo"));
        assert!(!same_text("hello world", "hello"));
        assert_eq!(count_text("milk\r\neggs\r\nmilk", "milk"), 2);
        assert_eq!(count_text("anything", ""), 0);
    }
}
