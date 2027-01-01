//! Non-Windows stub implementation of `nikki-uia`.

use crate::locate::Purpose;
use crate::look::{UiLook, WindowFacts};
use crate::scene_types::{AppWindows, Press, Pressed, UiLive, UiMatch, UiScene};
use crate::types::{
    PointHit, Rect, ScrollDirection, TargetVerification, UiNode, UiSnapshot, UiaActionResult, UiaError,
    WindowInfo,
};

/// Returns an empty `WindowInfo` on non-Windows targets.
pub fn window_info_from_hwnd(_hwnd: isize, _is_foreground: bool) -> WindowInfo {
    WindowInfo::default()
}

/// Returns an empty window list on non-Windows targets.
pub fn enumerate_visible_windows() -> Vec<WindowInfo> {
    Vec::new()
}

pub fn root_owner(hwnd: isize) -> isize {
    hwnd
}

pub fn window_facts(_hwnd: isize) -> Option<WindowFacts> {
    None
}

pub fn app_windows(_hwnd: isize) -> Option<AppWindows> {
    None
}

/// Non-Windows stub engine returning `Err(UiaError::NotSupported)` for all calls.
#[derive(Clone, Debug)]
pub struct UiaEngine;

impl UiaEngine {
    pub fn start() -> Result<Self, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn scene(&self, _hwnds: Vec<isize>, _cap: usize) -> Result<UiScene, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn look(&self, _hwnds: Vec<isize>, _light: bool) -> Result<UiLook, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn locate(
        &self,
        _hwnds: Vec<isize>,
        _text: &str,
        _role: Option<&str>,
        _purpose: Purpose,
        _reveal: bool,
    ) -> Result<UiMatch, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn live(&self, _element_id: &str, _with_text: bool) -> Result<Option<UiLive>, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn click_point(&self, _element_id: &str) -> Result<Option<(i32, i32)>, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn press(&self, _element_id: &str, _press: Press) -> Result<Pressed, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn holds_focus(&self, _element_id: &str) -> Result<bool, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn foreground_window_info(&self) -> Result<WindowInfo, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn list_windows(&self) -> Result<Vec<WindowInfo>, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn snapshot_foreground(&self, _max_nodes: usize) -> Result<UiSnapshot, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn snapshot_window(
        &self,
        _hwnd: isize,
        _max_nodes: usize,
    ) -> Result<UiSnapshot, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn query_controls(
        &self,
        _hwnd: isize,
        _roles: Vec<String>,
        _name_hint: Option<String>,
        _limit: usize,
    ) -> Result<Vec<UiNode>, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn read_page(&self, _hwnd: isize, _max_nodes: usize) -> Result<Option<crate::types::PageSnapshot>, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn query_focused(&self) -> Result<Option<UiNode>, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn element_from_point(
        &self,
        _x: i32,
        _y: i32,
    ) -> Result<Option<PointHit>, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn has_secret_control(&self, _hwnd: isize) -> Result<bool, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn verify_target(
        &self,
        _element_id: &str,
        _expected_role: &str,
        _expected_name: &str,
        _expected_rect: Rect,
    ) -> Result<TargetVerification, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn invoke(&self, _element_id: &str) -> Result<UiaActionResult, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn set_value(
        &self,
        _element_id: &str,
        _value: &str,
    ) -> Result<UiaActionResult, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn toggle(&self, _element_id: &str) -> Result<UiaActionResult, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn select(&self, _element_id: &str) -> Result<UiaActionResult, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn expand(
        &self,
        _element_id: &str,
        _expand: bool,
    ) -> Result<UiaActionResult, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn focus(&self, _element_id: &str) -> Result<UiaActionResult, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn scroll(
        &self,
        _element_id: &str,
        _direction: ScrollDirection,
    ) -> Result<UiaActionResult, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn grid_info(
        &self,
        _element_id: &str,
    ) -> Result<crate::types::GridInfo, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn grid_cell(
        &self,
        _element_id: &str,
        _row: i32,
        _column: i32,
    ) -> Result<crate::types::GridCell, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn window_state(
        &self,
        _element_id: &str,
    ) -> Result<crate::types::WindowState, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn window_action(
        &self,
        _element_id: &str,
        _action: crate::types::WindowPatternAction,
    ) -> Result<UiaActionResult, UiaError> {
        Err(UiaError::NotSupported)
    }

    pub async fn read_text_selection(
        &self,
        _element_id: &str,
        _max_chars: usize,
    ) -> Result<crate::types::TextSelectionSnapshot, UiaError> {
        Err(UiaError::NotSupported)
    }
}
