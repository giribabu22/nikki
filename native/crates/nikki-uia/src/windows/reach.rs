use super::scene::{Walked, press_element};
use super::*;
use crate::scene_types::{Press, Pressed};
use std::time::Instant;
use windows::Win32::UI::Accessibility::{
    AccessibleChildren, AccessibleObjectFromWindow, IAccessible, IUIAutomationItemContainerPattern,
    IUIAutomationVirtualizedItemPattern, TreeScope_Children, UIA_IsItemContainerPatternAvailablePropertyId,
    UIA_ItemContainerPatternId, UIA_ScrollPatternNoScroll, UIA_VirtualizedItemPatternId,
};
use windows_core::{IUnknown, Interface};

const LEGACY_HIDDEN: u32 = 0x8000 | 0x1_0000;
const MAX_LEGACY_CHILDREN: i32 = 200;
const MAX_LEGACY_DEPTH: usize = 3;
const SMALL_SURFACE: usize = 12;
const MAX_CONTAINERS: i32 = 12;
const MAX_LISTED: i32 = 5_000;
const MAX_PAGES: usize = 30;
const REVEAL_BUDGET: Duration = Duration::from_millis(2_500);
const REVEAL_SETTLE_MS: u64 = 90;
const PAGE_SETTLE_MS: u64 = 50;
const VT_I4: u16 = 3;
const VT_DISPATCH: u16 = 9;

fn legacy_says_visible(elem: &IUIAutomationElement) -> bool {
    let Ok(legacy) = (unsafe {
        elem.GetCurrentPatternAs::<IUIAutomationLegacyIAccessiblePattern>(UIA_LegacyIAccessiblePatternId)
    }) else {
        return false;
    };
    unsafe { legacy.CurrentRole() }.is_ok_and(|role| role != 0)
        && unsafe { legacy.CurrentState() }.is_ok_and(|state| state & LEGACY_HIDDEN == 0)
        && unsafe { elem.CurrentBoundingRectangle() }.is_ok_and(|rect| !win_rect_to_rect(rect).is_empty())
}

pub(super) fn out_of_view(elem: &IUIAutomationElement) -> bool {
    let claimed = unsafe { elem.CurrentIsOffscreen() }.map(|b| b.as_bool()).unwrap_or(true);
    claimed && !legacy_says_visible(elem)
}

fn legacy_child(slot: &VARIANT, parent: &IAccessible) -> Option<(IAccessible, i32)> {
    unsafe {
        let raw = &slot.as_raw().Anonymous.Anonymous;
        match raw.vt {
            VT_I4 => Some((parent.clone(), raw.Anonymous.lVal)),
            VT_DISPATCH => {
                let pointer = raw.Anonymous.pdispVal;
                IUnknown::from_raw_borrowed(&pointer)?.cast::<IAccessible>().ok().map(|child| (child, 0))
            }
            _ => None,
        }
    }
}

fn vertical_scroll(elem: &IUIAutomationElement) -> Option<IUIAutomationScrollPattern> {
    let scroll = unsafe { elem.GetCurrentPatternAs::<IUIAutomationScrollPattern>(UIA_ScrollPatternId) }.ok()?;
    unsafe { scroll.CurrentVerticallyScrollable() }.is_ok_and(|b| b.as_bool()).then_some(scroll)
}

pub(super) fn scroll_percent_for(index: usize, count: usize, view_percent: f64) -> f64 {
    let count = count.max(1) as f64;
    let shown = (count * view_percent.clamp(0.0, 100.0) / 100.0).max(1.0);
    let hidden = count - shown;
    if hidden <= 0.0 {
        return 0.0;
    }
    ((index as f64 + 0.5 - shown / 2.0) / hidden * 100.0).clamp(0.0, 100.0)
}

impl WorkerState {
    pub(super) fn same(&self, a: &IUIAutomationElement, b: &IUIAutomationElement) -> bool {
        let (first, second) = (read_runtime_id(a), read_runtime_id(b));
        if !first.is_empty() && !second.is_empty() {
            return first == second;
        }
        if first.is_empty() != second.is_empty() {
            return false;
        }
        let facts = |elem: &IUIAutomationElement| unsafe {
            (
                elem.CurrentControlType().ok().map(|c| c.0),
                elem.CurrentName().ok().map(|n| n.to_string()),
                elem.CurrentBoundingRectangle().ok().map(win_rect_to_rect),
            )
        };
        facts(a) == facts(b)
    }

    pub(super) fn add_legacy_children(&self, hwnd: isize, found: &mut Walked) {
        if found.len() > SMALL_SURFACE || unsafe { IsHungAppWindow(to_hwnd(hwnd)) }.as_bool() {
            return;
        }
        let mut raw: *mut c_void = std::ptr::null_mut();
        let asked = unsafe {
            AccessibleObjectFromWindow(to_hwnd(hwnd), OBJID_CLIENT.0 as u32, &IAccessible::IID, &mut raw)
        };
        if asked.is_err() || raw.is_null() {
            return;
        }
        let root = unsafe { IAccessible::from_raw(raw) };
        let listed = unsafe { root.accChildCount() }.unwrap_or(0);
        if listed <= 0 || listed as usize <= found.len().saturating_sub(1) {
            return;
        }
        let mut queue = VecDeque::from([(root, 0usize)]);
        let mut visited = 0;
        while let Some((parent, depth)) = queue.pop_front() {
            let count = unsafe { parent.accChildCount() }.unwrap_or(0).clamp(0, MAX_LEGACY_CHILDREN);
            let mut slots = vec![VARIANT::default(); count as usize];
            let mut got = 0i32;
            if count == 0 || unsafe { AccessibleChildren(&parent, 0, &mut slots, &mut got) }.is_err() {
                continue;
            }
            for slot in slots.iter().take(got.max(0) as usize) {
                visited += 1;
                if visited > MAX_LEGACY_CHILDREN {
                    return;
                }
                let Some((child, id)) = legacy_child(slot, &parent) else { continue };
                let Ok(elem) =
                    (unsafe { self.automation.ElementFromIAccessibleBuildCache(&child, id, &self.cache_request) })
                else {
                    continue;
                };
                let Some(node) = read_cached_node(&elem).filter(|n| !n.rect.is_empty()) else { continue };
                if out_of_view(&elem) {
                    continue;
                }
                let plain = matches!(node.role.as_str(), "pane" | "group" | "ctrl" | "scrollbar" | "titlebar");
                let known = found.iter().any(|(_, n)| n.name == node.name && n.rect == node.rect);
                if !known && !(plain && node.name.trim().is_empty()) {
                    found.push((elem, node));
                }
                if id == 0 && depth + 1 < MAX_LEGACY_DEPTH {
                    queue.push_back((child, depth + 1));
                }
            }
        }
    }

    pub(super) fn bring_into_view(&self, elem: &IUIAutomationElement) -> bool {
        if !out_of_view(elem) {
            return true;
        }
        if matches!(press_element(elem, &Press::Reveal), Pressed::Done) {
            std::thread::sleep(Duration::from_millis(REVEAL_SETTLE_MS));
            if !out_of_view(elem) {
                return true;
            }
        }
        let mut cursor = self.parent(elem);
        for _ in 0..MAX_SNAPSHOT_DEPTH {
            let Some(container) = cursor else { return false };
            if let Some(scroll) = vertical_scroll(&container) {
                return self.scroll_until_seen(&container, &scroll, elem);
            }
            cursor = self.parent(&container);
        }
        false
    }

    fn scroll_until_seen(
        &self,
        container: &IUIAutomationElement,
        scroll: &IUIAutomationScrollPattern,
        elem: &IUIAutomationElement,
    ) -> bool {
        let began = Instant::now();
        let start = unsafe { scroll.CurrentVerticalScrollPercent() }.unwrap_or(0.0);
        let jump = |percent: f64| {
            let _ = unsafe { scroll.SetScrollPercent(UIA_ScrollPatternNoScroll, percent) };
            std::thread::sleep(Duration::from_millis(PAGE_SETTLE_MS));
            !out_of_view(elem)
        };
        if let Some(percent) = self.place_in_list(container, scroll, elem)
            && jump(percent)
        {
            return true;
        }
        if jump(0.0) {
            return true;
        }
        for _ in 0..MAX_PAGES {
            if began.elapsed() > REVEAL_BUDGET
                || unsafe { scroll.Scroll(ScrollAmount_NoAmount, ScrollAmount_LargeIncrement) }.is_err()
            {
                break;
            }
            std::thread::sleep(Duration::from_millis(PAGE_SETTLE_MS));
            if !out_of_view(elem) {
                return true;
            }
            if unsafe { scroll.CurrentVerticalScrollPercent() }.is_ok_and(|p| p >= 99.9) {
                break;
            }
        }
        let _ = unsafe { scroll.SetScrollPercent(UIA_ScrollPatternNoScroll, start) };
        false
    }

    fn place_in_list(
        &self,
        container: &IUIAutomationElement,
        scroll: &IUIAutomationScrollPattern,
        elem: &IUIAutomationElement,
    ) -> Option<f64> {
        let everything = unsafe { self.automation.CreateTrueCondition() }.ok()?;
        let listed =
            unsafe { container.FindAllBuildCache(TreeScope_Children, &everything, &self.cache_request) }.ok()?;
        let count = unsafe { listed.Length() }.ok()?;
        if !(1..=MAX_LISTED).contains(&count) {
            return None;
        }
        let id = read_runtime_id(elem);
        let name = unsafe { elem.CurrentName() }.ok()?.to_string();
        let index = (0..count).find(|&i| {
            unsafe { listed.GetElement(i) }.is_ok_and(|item| {
                if id.is_empty() {
                    unsafe { item.CachedName() }.is_ok_and(|n| n.to_string() == name)
                } else {
                    read_runtime_id(&item) == id
                }
            })
        })?;
        let view = unsafe { scroll.CurrentVerticalViewSize() }.unwrap_or(0.0);
        Some(scroll_percent_for(index as usize, count as usize, view))
    }

    pub(super) fn realize_named(&self, root: &IUIAutomationElement, names: &[String]) -> Option<IUIAutomationElement> {
        let condition = unsafe {
            self.automation
                .CreatePropertyCondition(UIA_IsItemContainerPatternAvailablePropertyId, &VARIANT::from(true))
        }
        .ok()?;
        let containers = unsafe { root.FindAll(TreeScope_Descendants, &condition) }.ok()?;
        for index in 0..unsafe { containers.Length() }.unwrap_or(0).clamp(0, MAX_CONTAINERS) {
            let Ok(container) = (unsafe { containers.GetElement(index) }) else { continue };
            if out_of_view(&container) {
                continue;
            }
            let Ok(pattern) = (unsafe {
                container.GetCurrentPatternAs::<IUIAutomationItemContainerPattern>(UIA_ItemContainerPatternId)
            }) else {
                continue;
            };
            for name in names {
                let Ok(item) = (unsafe {
                    pattern.FindItemByProperty(None, UIA_NamePropertyId, &VARIANT::from(name.as_str()))
                }) else {
                    continue;
                };
                if let Ok(virtual_item) = unsafe {
                    item.GetCurrentPatternAs::<IUIAutomationVirtualizedItemPattern>(UIA_VirtualizedItemPatternId)
                } {
                    let _ = unsafe { virtual_item.Realize() };
                    std::thread::sleep(Duration::from_millis(REVEAL_SETTLE_MS));
                }
                if self.bring_into_view(&item) {
                    return Some(item);
                }
            }
        }
        None
    }
}

#[cfg(test)]
mod tests {
    use super::scroll_percent_for;

    #[test]
    fn a_far_row_is_reached_by_its_place_in_the_list() {
        assert_eq!(scroll_percent_for(0, 200, 5.0), 0.0);
        assert_eq!(scroll_percent_for(199, 200, 5.0), 100.0);
        let middle = scroll_percent_for(149, 200, 5.0);
        assert!((middle - 76.05).abs() < 0.1, "{middle}");
    }

    #[test]
    fn a_list_that_fits_does_not_scroll() {
        assert_eq!(scroll_percent_for(3, 5, 100.0), 0.0);
        assert_eq!(scroll_percent_for(0, 0, 0.0), 0.0);
    }
}
