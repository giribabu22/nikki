use crate::locate::MatchKind;
use crate::look::WindowFacts;
use crate::types::{ScrollDirection, UiNode};

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct AppWindows {
    pub main: WindowFacts,
    pub popups: Vec<WindowFacts>,
    pub last_active: isize,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct SceneNode {
    pub node: UiNode,
    pub surface: isize,
    pub near: Option<String>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct UiScene {
    pub nodes: Vec<SceneNode>,
    pub total: usize,
    pub busy: bool,
    pub took_ms: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MatchStatus {
    Found,
    Ambiguous,
    Missing,
}

impl MatchStatus {
    pub fn tag(self) -> &'static str {
        match self {
            Self::Found => "found",
            Self::Ambiguous => "ambiguous",
            Self::Missing => "missing",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UiMatch {
    pub status: MatchStatus,
    pub kind: Option<MatchKind>,
    pub nodes: Vec<SceneNode>,
    pub revealed: bool,
}

#[derive(Debug, Clone, Default, PartialEq)]
pub struct UiLive {
    pub node: UiNode,
    pub text: Option<String>,
    pub takes_value: bool,
    pub read_only: bool,
    pub multiline: bool,
    pub offscreen: bool,
    pub selected: Option<bool>,
    pub expanded: Option<bool>,
    pub range: Option<f64>,
    pub range_limits: Option<(f64, f64)>,
    pub scrolled: Option<(f64, f64)>,
    pub can_scroll: (bool, bool),
    pub chosen: Vec<String>,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Press {
    Invoke,
    Default,
    Toggle,
    Select,
    Expand,
    Collapse,
    Focus,
    Reveal,
    Value(String),
    Range(f64),
    Scroll(ScrollDirection),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Pressed {
    Done,
    StillRunning,
    Unavailable(String),
    Unsure(String),
}
