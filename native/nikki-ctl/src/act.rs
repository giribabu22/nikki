use crate::native_actions::{self, NativeAction, NativeRequest};
use crate::protocol::{
    array_to_rect, is_blocked_window, is_secret_token, sanitize_node, sanitize_window, truncate_chars, SafeNode,
};
use crate::{
    bring_forward, foreground_hwnd, guard_verify_verdict, hwnd_pid, is_valid_window, resolve_target_window,
    CancelGuard, SidecarState,
};
use nikki_uia::{
    count_text, same_text, is_interactive, LookDiff, MatchStatus, NamedChange, Press, Pressed, Purpose, Rect,
    SceneNode, ScrollDirection, TargetVerification, UiAction, UiLive, UiLook, UiNode, WindowInfo,
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};
use tokio::sync::OwnedMutexGuard;

type Result<T> = std::result::Result<T, anyhow::Error>;

pub const DEFAULT_SCENE_NODES: usize = 60;
pub const MAX_SCENE_NODES: usize = 200;
pub const MAX_SETTLE_MS: u64 = 6_000;
pub const DEFAULT_ACT_TIMEOUT_MS: u64 = 9_000;
pub const MAX_ACT_TEXT_CHARS: usize = 12_000;
const MAX_ASK_CHARS: usize = 160;
const MAX_WAIT_MS: u64 = 6_000;
const POLL_MS: u64 = 70;
const SECOND_LOOK_MS: u64 = 250;
const SLOW_LOOK_MS: u128 = 700;
const LONG_TEXT_CHARS: usize = 400;
const MAX_SCROLL_STEPS: u8 = 20;
const MIN_CHANGED_PIXELS: usize = 24;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Verb {
    Click,
    DoubleClick,
    RightClick,
    Hover,
    Open,
    Focus,
    Type,
    Toggle,
    On,
    Off,
    Select,
    Expand,
    Collapse,
    Choose,
    Set,
    Scroll,
    Drag,
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TextMode {
    #[default]
    Replace,
    Append,
    Insert,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActRequest {
    pub hwnd: isize,
    pub pid: u32,
    pub element_id: String,
    pub verb: Verb,
    pub expected_role: String,
    #[serde(default)]
    pub expected_name: String,
    pub expected_rect: [i32; 4],
    #[serde(default)]
    pub text: String,
    #[serde(default)]
    pub mode: TextMode,
    #[serde(default)]
    pub submit: bool,
    #[serde(default)]
    pub direction: Option<ScrollDirection>,
    #[serde(default)]
    pub steps: Option<u8>,
    #[serde(default)]
    pub to: Option<[i32; 2]>,
    #[serde(default)]
    pub real_input: Option<bool>,
    #[serde(default)]
    pub wait_ms: Option<u64>,
}

impl ActRequest {
    pub fn validate(&self) -> std::result::Result<(), &'static str> {
        if self.hwnd <= 0 || self.pid == 0 {
            return Err("A concrete window and process are required.");
        }
        if self.element_id.is_empty() || self.element_id.len() > 32 || !self.element_id.chars().all(|c| c.is_ascii_graphic()) {
            return Err("element_id is invalid.");
        }
        if self.expected_role.is_empty() || self.expected_role.len() > 24 || self.expected_name.chars().count() > 80 {
            return Err("The expected control is invalid.");
        }
        let [left, top, right, bottom] = self.expected_rect;
        if right < left || bottom < top {
            return Err("expected_rect is invalid.");
        }
        let takes_text = matches!(self.verb, Verb::Type | Verb::Choose | Verb::Set);
        if !takes_text && !self.text.is_empty() {
            return Err("Only type, choose and set take text.");
        }
        if matches!(self.verb, Verb::Choose | Verb::Set) && self.text.trim().is_empty() {
            return Err("choose and set need a value.");
        }
        if self.text.chars().count() > MAX_ACT_TEXT_CHARS || self.text.contains('\0') {
            return Err("The text is too long or invalid.");
        }
        if self.submit && self.verb != Verb::Type {
            return Err("Only type can submit.");
        }
        if (self.verb == Verb::Scroll) != self.direction.is_some() {
            return Err("scroll needs a direction, and only scroll takes one.");
        }
        if (self.verb == Verb::Drag) != self.to.is_some() {
            return Err("drag needs a destination, and only drag takes one.");
        }
        if self.to.is_some_and(|[x, y]| x.unsigned_abs() > 100_000 || y.unsigned_abs() > 100_000) {
            return Err("The destination is out of range.");
        }
        if self.steps.is_some_and(|n| n == 0 || n > MAX_SCROLL_STEPS) || self.wait_ms.is_some_and(|ms| ms > MAX_WAIT_MS) {
            return Err("steps or wait_ms is out of range.");
        }
        Ok(())
    }

    fn by_hand(&self) -> bool {
        let pointed_at = matches!(self.verb, Verb::Click | Verb::Select | Verb::On | Verb::Off | Verb::Toggle);
        self.real_input.unwrap_or(pointed_at)
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SceneRequest {
    #[serde(default)]
    pub hwnd: isize,
    #[serde(default)]
    pub max_nodes: Option<usize>,
    #[serde(default)]
    pub settle_ms: Option<u64>,
}

impl SceneRequest {
    pub fn validate(&self) -> std::result::Result<(), &'static str> {
        let nodes_ok = self.max_nodes.is_none_or(|n| (1..=MAX_SCENE_NODES).contains(&n));
        if self.hwnd < 0 || !nodes_ok || self.settle_ms.is_some_and(|ms| ms > MAX_SETTLE_MS) {
            return Err("The scene request is out of range.");
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FindRequest {
    #[serde(default)]
    pub hwnd: isize,
    pub text: String,
    #[serde(default)]
    pub role: Option<String>,
    #[serde(default)]
    pub purpose: String,
    #[serde(default)]
    pub reveal: bool,
}

impl FindRequest {
    pub fn validate(&self) -> std::result::Result<(), &'static str> {
        let role_ok = self.role.as_deref().is_none_or(|r| r.len() <= 24 && r.chars().all(|c| c.is_ascii_alphanumeric()));
        let text_ok = !self.text.trim().is_empty() && self.text.chars().count() <= MAX_ASK_CHARS;
        if self.hwnd < 0 || !role_ok || !text_ok || Purpose::parse(&self.purpose).is_none() {
            return Err("The control to find is invalid.");
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct Surface {
    hwnd: isize,
    pid: u32,
    title: String,
    kind: &'static str,
    enabled: bool,
    class_name: String,
    rect: Rect,
}

struct App {
    window: WindowInfo,
    pid: u32,
    surfaces: Vec<Surface>,
    last_active: isize,
    refused: Option<&'static str>,
}

impl App {
    fn hwnds(&self) -> Vec<isize> {
        self.surfaces.iter().map(|s| s.hwnd).collect()
    }

    fn surface(&self, hwnd: isize) -> Option<&Surface> {
        self.surfaces.iter().find(|s| s.hwnd == hwnd)
    }

    fn main(&self) -> &Surface {
        &self.surfaces[self.surfaces.len() - 1]
    }

    fn front(&self) -> &Surface {
        let foreground = foreground_hwnd();
        if let Some(surface) = self.surface(foreground) {
            return surface;
        }
        let main = self.main();
        if main.enabled {
            return main;
        }
        self.surface(self.last_active)
            .filter(|s| s.enabled)
            .or_else(|| self.surfaces.iter().find(|s| s.enabled && s.kind == "dialog"))
            .unwrap_or(main)
    }

    fn reachable(&self) -> Vec<isize> {
        let open: Vec<isize> = self.surfaces.iter().filter(|s| s.enabled).map(|s| s.hwnd).collect();
        if open.is_empty() { self.hwnds() } else { open }
    }
}

async fn open_app(state: &SidecarState, hwnd: isize) -> Result<App> {
    let (window, pid) = resolve_target_window(state, hwnd).await?;
    let pid = pid.ok_or_else(|| anyhow::anyhow!("blocked_window:unverified_window"))?;
    let target = window.hwnd;
    let found = tokio::task::spawn_blocking(move || {
        nikki_uia::app_windows(target).map(|app| {
            let details: Vec<WindowInfo> =
                app.popups.iter().map(|p| nikki_uia::window_info_from_hwnd(p.hwnd, false)).collect();
            (app, details)
        })
    })
    .await?
    .ok_or_else(|| anyhow::anyhow!("stale_target:The window is gone."))?;
    let (app, details) = found;
    let mut surfaces = Vec::new();
    let mut refused = None;
    for (popup, info) in app.popups.iter().zip(details) {
        if let Some(reason) = is_blocked_window(&info, Some(popup.pid), &state.exclude_pids) {
            refused = Some(reason);
            continue;
        }
        surfaces.push(Surface {
            hwnd: popup.hwnd,
            pid: popup.pid,
            title: popup.title.clone(),
            kind: if popup.captioned { "dialog" } else { "popup" },
            enabled: popup.enabled,
            class_name: popup.class_name.clone(),
            rect: popup.rect,
        });
    }
    surfaces.push(Surface {
        hwnd: target,
        pid,
        title: window.title.clone(),
        kind: "main",
        enabled: app.main.enabled,
        class_name: window.class_name.clone(),
        rect: window.rect,
    });
    Ok(App { window, pid, surfaces, last_active: app.last_active, refused })
}

fn safe_label(text: &str) -> String {
    if is_secret_token(text) { "[protected]".into() } else { truncate_chars(text, 80) }
}

fn surface_json(surface: &Surface, front: isize) -> Value {
    json!({
        "hwnd": surface.hwnd,
        "pid": surface.pid,
        "title": safe_label(&surface.title),
        "kind": surface.kind,
        "enabled": surface.enabled,
        "front": surface.hwnd == front,
        "rect": [surface.rect.left, surface.rect.top, surface.rect.right, surface.rect.bottom],
    })
}

fn node_json(found: &SceneNode) -> Value {
    let node = &found.node;
    let mut out = serde_json::to_value(sanitize_node(node)).unwrap_or_default();
    if let Some(map) = out.as_object_mut() {
        map.insert("surface".into(), json!(found.surface));
        map.insert("runtime_id".into(), json!(node.runtime_id));
        if let Some(near) = &found.near {
            map.insert("near".into(), json!(safe_label(near)));
        }
    }
    out
}

async fn wait_until_still(state: &SidecarState, hwnd: isize, settle_ms: u64) -> Result<bool> {
    let deadline = Instant::now() + Duration::from_millis(settle_ms);
    let mut last: Option<UiLook> = None;
    loop {
        let app = open_app(state, hwnd).await?;
        let started = Instant::now();
        let look = state.uia.look(app.hwnds(), false).await?;
        let hung = app.window.is_hung;
        if !hung && !look.busy && last.as_ref().is_some_and(|before| look.same_as(before)) {
            return Ok(true);
        }
        if Instant::now() + started.elapsed() >= deadline {
            return Ok(false);
        }
        last = Some(look);
        tokio::time::sleep(Duration::from_millis(140)).await;
    }
}

pub async fn scene(state: &SidecarState, request: SceneRequest) -> Result<Value> {
    state.set_last_observed_window(None);
    let settled = match request.settle_ms.filter(|ms| *ms > 0) {
        Some(ms) => {
            let hwnd = resolve_target_window(state, request.hwnd).await?.0.hwnd;
            Some(wait_until_still(state, hwnd, ms).await?)
        }
        None => None,
    };
    let app = open_app(state, request.hwnd).await?;
    let front = app.front().hwnd;
    let scene = state.uia.scene(app.reachable(), request.max_nodes.unwrap_or(DEFAULT_SCENE_NODES)).await?;
    state.set_last_observed_window(Some((app.window.hwnd, Some(app.pid))));
    let nodes: Vec<Value> = scene.nodes.iter().map(node_json).collect();
    Ok(json!({
        "window": sanitize_window(&app.window, Some(app.pid)),
        "surfaces": app.surfaces.iter().map(|s| surface_json(s, front)).collect::<Vec<_>>(),
        "nodes": nodes,
        "total": scene.total,
        "is_sparse": scene.nodes.len() <= 3,
        "busy": scene.busy || app.window.is_hung,
        "settled": settled,
        "refused_dialog": app.refused.is_some(),
        "took_ms": scene.took_ms,
    }))
}

pub async fn find_control(state: &SidecarState, request: FindRequest) -> Result<Value> {
    let mut app = open_app(state, request.hwnd).await?;
    let purpose = Purpose::parse(&request.purpose).unwrap_or_default();
    let look_for = |hwnds| state.uia.locate(hwnds, &request.text, request.role.as_deref(), purpose, request.reveal);
    let mut found = look_for(app.reachable()).await?;
    if found.status == MatchStatus::Missing && request.reveal {
        tokio::time::sleep(Duration::from_millis(SECOND_LOOK_MS)).await;
        app = open_app(state, app.window.hwnd).await?;
        found = look_for(app.reachable()).await?;
    }
    state.set_last_observed_window(Some((app.window.hwnd, Some(app.pid))));
    let front = app.front().hwnd;
    let where_is = |hwnd: isize| app.surface(hwnd).map(|s| json!({"kind": s.kind, "title": safe_label(&s.title)}));
    let nodes: Vec<Value> = found
        .nodes
        .iter()
        .map(|n| {
            let mut out = node_json(n);
            if let Some(map) = out.as_object_mut() {
                map.insert("in".into(), json!(where_is(n.surface)));
            }
            out
        })
        .collect();
    Ok(json!({
        "window": sanitize_window(&app.window, Some(app.pid)),
        "surfaces": app.surfaces.iter().map(|s| surface_json(s, front)).collect::<Vec<_>>(),
        "status": found.status.tag(),
        "match": found.kind.map(|k| k.tag()),
        "revealed": found.revealed,
        "refused_dialog": app.refused.is_some(),
        "controls": nodes,
    }))
}

struct Hands<'a> {
    state: &'a SidecarState,
    guard: Option<OwnedMutexGuard<()>>,
    cancel: Arc<AtomicBool>,
    _on_drop: CancelGuard,
}

impl Hands<'_> {
    fn stopped(&self) -> bool {
        self.cancel.load(Ordering::Acquire)
    }

    fn keep_going(&self) -> Result<()> {
        if self.stopped() { Err(anyhow::anyhow!("cancelled:Operation cancelled.")) } else { Ok(()) }
    }

    async fn send(&mut self, surface: &Surface, action: NativeAction) -> Result<Value> {
        self.keep_going()?;
        let pastes = native_actions::action_uses_paste_text(&action);
        if pastes && self.state.uia.has_secret_control(surface.hwnd).await.unwrap_or(true) {
            return Err(anyhow::anyhow!("protected_field:The window shows a protected field, so nothing was pasted."));
        }
        let step = NativeRequest { hwnd: surface.hwnd, pid: surface.pid, activate: false, action };
        let guard = self.guard.take();
        let flag = self.cancel.clone();
        let exclude = self.state.exclude_pids.clone();
        let (guard, sent) = tokio::task::spawn_blocking(move || {
            let sent = native_actions::execute_with_context_and_guards(step, &flag, None, &exclude, pastes, None);
            (guard, sent)
        })
        .await?;
        self.guard = guard;
        sent
    }

    async fn keys(&mut self, surface: &Surface, keys: &str) -> Result<Value> {
        self.send(surface, NativeAction::Hotkey { keys: keys.to_string() }).await
    }
}

#[derive(Debug, Clone, Default, PartialEq)]
struct Outcome {
    delivered: bool,
    verified: bool,
    already: bool,
    method: &'static str,
    effect: &'static str,
    detail: String,
    picture_changed: bool,
    unsure: String,
}

impl Outcome {
    fn sent(method: &'static str) -> Self {
        Self { delivered: true, method, effect: "none", ..Self::default() }
    }

    fn already(effect: &'static str) -> Self {
        Self { verified: true, already: true, method: "none", effect, ..Self::default() }
    }

    fn seen(mut self, effect: &'static str, detail: &str) -> Self {
        self.verified = true;
        self.effect = effect;
        self.detail = safe_label(detail);
        self
    }
}

struct Before {
    look: UiLook,
    slow: bool,
    picture: Option<Picture>,
    target: Option<(String, String)>,
}

struct Picture {
    hwnd: isize,
    width: u32,
    height: u32,
    pixels: Vec<u8>,
}

async fn take_picture(hwnd: isize) -> Option<Picture> {
    tokio::task::spawn_blocking(move || crate::window_capture::capture_window_bgra(hwnd))
        .await
        .ok()?
        .ok()
        .map(|(width, height, pixels)| Picture { hwnd, width, height, pixels })
}

fn changed_pixels(before: &Picture, after: &Picture, area: Option<Rect>) -> usize {
    if before.width != after.width || before.height != after.height || before.pixels.len() != after.pixels.len() {
        return usize::MAX;
    }
    let (width, height) = (before.width as i32, before.height as i32);
    let area = area.unwrap_or(Rect { left: 0, top: 0, right: width, bottom: height });
    let (left, right) = (area.left.clamp(0, width), area.right.clamp(0, width));
    let (top, bottom) = (area.top.clamp(0, height), area.bottom.clamp(0, height));
    let mut changed = 0usize;
    for y in top..bottom {
        for x in left..right {
            let at = ((y * width + x) * 4) as usize;
            let differs = (0..3).any(|c| before.pixels[at + c].abs_diff(after.pixels[at + c]) > 24);
            changed += usize::from(differs);
        }
    }
    changed
}

async fn remember(state: &SidecarState, app: &App, with_picture: Option<isize>) -> Result<Before> {
    let started = Instant::now();
    let look = state.uia.look(app.hwnds(), false).await?;
    let slow = started.elapsed().as_millis() > SLOW_LOOK_MS;
    let picture = match with_picture {
        Some(hwnd) => take_picture(hwnd).await,
        None => None,
    };
    Ok(Before { look, slow, picture, target: None })
}

fn what_changed(diff: &LookDiff, target: Option<&(String, String)>) -> String {
    let show = |change: &NamedChange| {
        if change.state.is_empty() { change.name.clone() } else { format!("{} ({})", change.name, change.state) }
    };
    let own = target.and_then(|(role, name)| diff.restated.iter().find(|c| c.role == *role && c.name == *name));
    if let Some(change) = own.filter(|c| !c.name.trim().is_empty() && !c.state.is_empty()) {
        return show(change);
    }
    [&diff.renamed, &diff.restated, &diff.appeared, &diff.vanished]
        .into_iter()
        .find_map(|list| list.iter().find(|c| !c.name.trim().is_empty()).map(show))
        .unwrap_or_default()
}

fn judge(
    diff: &LookDiff,
    app_pids: &[u32],
    own_pids: &std::collections::HashSet<u32>,
    target: Option<&(String, String)>,
) -> Option<(&'static str, String)> {
    let related = diff
        .opened
        .iter()
        .filter(|w| !own_pids.contains(&w.pid))
        .find(|w| w.pid == 0 || app_pids.contains(&w.pid) || diff.foreground == Some(w.hwnd));
    if let Some(window) = related {
        return Some(("opened", window.title.clone()));
    }
    if diff.retitled.is_some() || diff.has_new_content() {
        let title = diff.retitled.clone().unwrap_or_default();
        return Some(("changed", if title.is_empty() { what_changed(diff, target) } else { title }));
    }
    if !diff.closed.is_empty() {
        return Some(("closed", String::new()));
    }
    None
}

struct Seen {
    effect: Option<(&'static str, String)>,
    diff: LookDiff,
}

async fn look_again(state: &SidecarState, hwnd: isize, before: &Before, pids: &[u32], light: bool) -> Result<Seen> {
    if !is_valid_window(hwnd) {
        return Ok(Seen { effect: Some(("closed", String::new())), diff: LookDiff::default() });
    }
    let hwnds = match open_app(state, hwnd).await {
        Ok(app) => app.hwnds(),
        Err(_) => vec![hwnd],
    };
    let look = state.uia.look(hwnds, light).await?;
    let diff = look.changes_since(&before.look);
    let effect = judge(&diff, pids, &state.exclude_pids, before.target.as_ref()).or_else(|| {
        let front = diff.foreground.filter(|fg| *fg != 0 && !before.look.surfaces.iter().any(|s| s.hwnd == *fg))?;
        let pid = hwnd_pid(front)?;
        if state.exclude_pids.contains(&pid) {
            return None;
        }
        let info = nikki_uia::window_info_from_hwnd(front, true);
        let title = if is_blocked_window(&info, Some(pid), &state.exclude_pids).is_some() { String::new() } else { info.title };
        Some(("switched", title))
    });
    Ok(Seen { effect, diff })
}

async fn watch(
    hands: &Hands<'_>,
    app: &App,
    before: &Before,
    outcome: Outcome,
    wait_ms: u64,
    counts_movement: bool,
) -> Result<Outcome> {
    let pids: Vec<u32> = app.surfaces.iter().map(|s| s.pid).collect();
    let deadline = Instant::now() + Duration::from_millis(wait_ms);
    let mut outcome = outcome;
    let mut focus_moved = false;
    loop {
        tokio::time::sleep(Duration::from_millis(POLL_MS)).await;
        hands.keep_going()?;
        let last_try = Instant::now() >= deadline;
        let seen = look_again(hands.state, app.window.hwnd, before, &pids, before.slow && !last_try).await?;
        focus_moved |= seen.diff.focus_moved;
        if let Some((effect, detail)) = seen.effect {
            return Ok(outcome.seen(effect, &detail));
        }
        if counts_movement && seen.diff.moved > 0 {
            return Ok(outcome.seen("moved", ""));
        }
        if last_try {
            break;
        }
    }
    if let Some(picture) = &before.picture
        && let Some(after) = take_picture(picture.hwnd).await
    {
        outcome.picture_changed = changed_pixels(picture, &after, None) >= MIN_CHANGED_PIXELS;
    }
    if focus_moved {
        outcome.effect = "focused";
    }
    Ok(outcome)
}

async fn check_target(state: &SidecarState, request: &ActRequest) -> Result<UiLive> {
    let live = match state.uia.live(&request.element_id, false).await? {
        Some(live) => live,
        None => return Err(anyhow::anyhow!("target_not_cached:That control needs to be found again.")),
    };
    if sanitize_node(&live.node).is_protected {
        return Err(anyhow::anyhow!("protected_field:Refused to access protected credential field."));
    }
    if live.offscreen || live.node.rect.is_empty() {
        let shown = matches!(state.uia.press(&request.element_id, Press::Reveal).await?, Pressed::Done);
        tokio::time::sleep(Duration::from_millis(100)).await;
        let live = state.uia.live(&request.element_id, false).await?.filter(|l| shown && !l.offscreen && !l.node.rect.is_empty());
        return live
            .filter(|l| l.node.role == request.expected_role && truncate_chars(&l.node.name, 80) == request.expected_name)
            .ok_or_else(|| anyhow::anyhow!("stale_target:That control is no longer on screen."));
    }
    if !live.node.is_enabled {
        return Err(anyhow::anyhow!("control_disabled:That control is greyed out right now."));
    }
    let verdict = state
        .uia
        .verify_target(&request.element_id, &request.expected_role, "", array_to_rect(request.expected_rect))
        .await?;
    match guard_verify_verdict(&request.expected_name, verdict) {
        TargetVerification::Matched { .. } => {}
        TargetVerification::ProtectedField { .. } => {
            return Err(anyhow::anyhow!("protected_field:Refused to access protected credential field."));
        }
        TargetVerification::NotCached => {
            return Err(anyhow::anyhow!("target_not_cached:That control needs to be found again."));
        }
        TargetVerification::StaleTarget { .. } => {
            return Err(anyhow::anyhow!("stale_target:The control moved or changed."));
        }
    }
    if truncate_chars(&live.node.name, 80) != request.expected_name {
        return Err(anyhow::anyhow!("stale_target:The control's label changed."));
    }
    Ok(live)
}

async fn come_forward(state: &SidecarState, app: &App) -> Result<Surface> {
    let front = app.front().clone();
    if foreground_hwnd() != front.hwnd {
        bring_forward(front.hwnd, front.pid).await?;
    }
    if app.refused.is_some() && !app.main().enabled {
        return Err(anyhow::anyhow!("blocked_window:A protected dialog is open."));
    }
    state.set_last_observed_window(Some((app.window.hwnd, Some(app.pid))));
    Ok(front)
}

async fn mouse_point(state: &SidecarState, request: &ActRequest) -> Result<(i32, i32)> {
    state
        .uia
        .click_point(&request.element_id)
        .await?
        .ok_or_else(|| anyhow::anyhow!("control_covered:Something covers that control."))
}

fn click_at(x: i32, y: i32, button: &str, clicks: u8) -> NativeAction {
    NativeAction::Click { x, y, button: button.into(), clicks, modifiers: Vec::new(), restore_cursor: false }
}

fn press_order(node: &UiNode, expanded: Option<bool>, verb: Verb) -> Vec<Press> {
    let can = |action: UiAction| node.actions.contains(&action);
    let unfold = || if expanded == Some(true) { Press::Collapse } else { Press::Expand };
    let mut order = Vec::new();
    match verb {
        Verb::Open => {
            if can(UiAction::Invoke) {
                order.push(Press::Invoke);
            }
        }
        _ => match node.role.as_str() {
            "edit" | "doc" | "spin" | "item" => {}
            "combo" => {
                if can(UiAction::Expand) {
                    order.push(unfold());
                }
            }
            "chk" => {
                if can(UiAction::Toggle) {
                    order.push(Press::Toggle);
                }
            }
            "rad" | "tab" => {
                if can(UiAction::Select) {
                    order.push(Press::Select);
                }
            }
            "menu" if can(UiAction::Expand) => order.push(unfold()),
            _ => {
                if can(UiAction::Invoke) {
                    order.push(Press::Invoke);
                } else if can(UiAction::Toggle) {
                    order.push(Press::Toggle);
                } else if can(UiAction::Expand) {
                    order.push(unfold());
                } else if can(UiAction::Select) {
                    order.push(Press::Select);
                }
            }
        },
    }
    order
}

async fn press_or_click(
    hands: &mut Hands<'_>,
    request: &ActRequest,
    front: &Surface,
    node: &UiNode,
    mut order: Vec<Press>,
    clicks: u8,
) -> Result<Outcome> {
    if !request.by_hand()
        && let Some(outcome) = press_first(hands, &request.element_id, std::mem::take(&mut order)).await?
    {
        return Ok(outcome);
    }
    match mouse_point(hands.state, request).await {
        Ok((x, y)) => {
            hands.send(front, click_at(x, y, "left", clicks)).await?;
            Ok(Outcome::sent("mouse"))
        }
        Err(err) => {
            order.push(if node.actions.contains(&UiAction::Select) { Press::Select } else { Press::Default });
            press_first(hands, &request.element_id, order).await?.ok_or(err)
        }
    }
}

async fn press_first(hands: &Hands<'_>, id: &str, order: Vec<Press>) -> Result<Option<Outcome>> {
    for press in order {
        hands.keep_going()?;
        let unsure = match hands.state.uia.press(id, press).await? {
            Pressed::Done => String::new(),
            Pressed::StillRunning => "The app is still working on it.".to_string(),
            Pressed::Unsure(why) => truncate_chars(&why, 120),
            Pressed::Unavailable(_) => continue,
        };
        return Ok(Some(Outcome { unsure, ..Outcome::sent("control") }));
    }
    Ok(None)
}

fn stands(live: &UiLive, verb: Verb, was: Option<&str>) -> Option<&'static str> {
    let state = live.node.state.as_deref();
    let is = |wanted: &'static str| (state == Some(wanted)).then_some(wanted);
    match verb {
        Verb::On => is("on").or_else(|| is("selected")),
        Verb::Off => is("off"),
        Verb::Select if live.selected == Some(true) => Some("selected"),
        Verb::Select => is("on"),
        Verb::Expand => (live.expanded == Some(true)).then_some("expanded"),
        Verb::Collapse => (live.expanded == Some(false)).then_some("collapsed"),
        _ if was == Some("on") => is("off"),
        _ => is("on"),
    }
}

async fn state_becomes(hands: &Hands<'_>, request: &ActRequest, was: Option<&str>, wait_ms: u64) -> Result<Option<&'static str>> {
    let deadline = Instant::now() + Duration::from_millis(wait_ms);
    loop {
        hands.keep_going()?;
        let live = hands.state.uia.live(&request.element_id, false).await?;
        if let Some(state) = live.and_then(|l| stands(&l, request.verb, was)) {
            return Ok(Some(state));
        }
        if Instant::now() >= deadline {
            return Ok(None);
        }
        tokio::time::sleep(Duration::from_millis(POLL_MS)).await;
    }
}

async fn switch_to(hands: &mut Hands<'_>, request: &ActRequest, front: &Surface, live: &UiLive, before: &Before, app: &App) -> Result<Outcome> {
    let state = live.node.state.as_deref();
    if request.verb != Verb::Toggle
        && let Some(now) = stands(live, request.verb, state)
    {
        return Ok(Outcome::already("state").seen("state", now));
    }
    let can = |action: UiAction| live.node.actions.contains(&action);
    let order = match request.verb {
        Verb::On | Verb::Off | Verb::Toggle if can(UiAction::Toggle) => vec![Press::Toggle],
        Verb::On if can(UiAction::Select) => vec![Press::Select],
        Verb::Select if can(UiAction::Select) => vec![Press::Select],
        Verb::Expand if can(UiAction::Expand) => vec![Press::Expand],
        Verb::Collapse if can(UiAction::Expand) => vec![Press::Collapse],
        _ => Vec::new(),
    };
    let wait = request.wait_ms.unwrap_or(1_200);
    let mut outcome = press_or_click(hands, request, front, &live.node, order.clone(), 1).await?;
    let mut reached = state_becomes(hands, request, state, wait).await?;
    if reached.is_none() && outcome.unsure.is_empty() {
        let now = hands.state.uia.live(&request.element_id, false).await?;
        let ignored = now.as_ref().is_some_and(|l| l.node.state == live.node.state && l.selected == live.selected);
        let halfway = now.as_ref().is_some_and(|l| l.node.state.as_deref() == Some("indeterminate"))
            && matches!(request.verb, Verb::On | Verb::Off);
        let again = if halfway && !ignored {
            Some(press_or_click(hands, request, front, &live.node, order, 1).await?)
        } else if ignored && outcome.method == "mouse" {
            press_first(hands, &request.element_id, order).await?
        } else if ignored
            && !matches!(request.verb, Verb::Expand | Verb::Collapse)
            && let Ok((x, y)) = mouse_point(hands.state, request).await
        {
            hands.send(front, click_at(x, y, "left", 1)).await?;
            Some(Outcome::sent("mouse"))
        } else {
            None
        };
        if let Some(second) = again {
            outcome = second;
            reached = state_becomes(hands, request, state, wait).await?;
        }
    }
    if let Some(state) = reached {
        return Ok(outcome.seen("state", state));
    }
    let watched = watch(hands, app, before, outcome, 200, false).await?;
    let opens = request.verb == Verb::Expand && live.expanded.is_none() && matches!(watched.effect, "opened" | "changed");
    Ok(Outcome { verified: watched.verified && opens, ..watched })
}

fn is_chromium(surface: &Surface) -> bool {
    surface.class_name.starts_with("Chrome_") || surface.class_name.starts_with("Mozilla")
}

async fn hold_field(hands: &mut Hands<'_>, request: &ActRequest, front: &Surface) -> Result<()> {
    let id = &request.element_id;
    if !hands.state.uia.holds_focus(id).await? {
        let _ = hands.state.uia.press(id, Press::Focus).await?;
        for _ in 0..5 {
            if hands.state.uia.holds_focus(id).await? {
                break;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
    }
    if !hands.state.uia.holds_focus(id).await? {
        let (x, y) = mouse_point(hands.state, request).await?;
        hands.send(front, click_at(x, y, "left", 1)).await?;
        tokio::time::sleep(Duration::from_millis(120)).await;
    }
    let focused = hands.state.uia.query_focused().await?;
    if focused.as_ref().is_none_or(|n| sanitize_node(n).is_protected) {
        return Err(anyhow::anyhow!("protected_field:Focused control is protected or unavailable."));
    }
    if hands.state.uia.holds_focus(id).await? {
        return Ok(());
    }
    Err(anyhow::anyhow!("pattern_unavailable:The field didn't take the keyboard, so nothing was typed."))
}

fn must_paste(text: &str, multiline: bool) -> bool {
    text.contains('\t') || (text.contains(['\n', '\r']) && !multiline) || text.chars().count() > LONG_TEXT_CHARS
}

fn text_landed(before: Option<&str>, after: Option<&str>, text: &str, mode: TextMode) -> bool {
    let Some(after) = after else { return false };
    if mode == TextMode::Replace {
        return same_text(after, text);
    }
    let had = before.map(|b| count_text(b, text)).unwrap_or(0);
    count_text(after, text) > had
}

async fn read_text(state: &SidecarState, id: &str) -> Result<Option<String>> {
    Ok(state.uia.live(id, true).await?.and_then(|l| l.text))
}

async fn wait_for_text(hands: &Hands<'_>, request: &ActRequest, before: Option<&str>, wait_ms: u64) -> Result<bool> {
    let deadline = Instant::now() + Duration::from_millis(wait_ms);
    loop {
        hands.keep_going()?;
        let shown = read_text(hands.state, &request.element_id).await?;
        if text_landed(before, shown.as_deref(), &request.text, request.mode) {
            return Ok(true);
        }
        if Instant::now() >= deadline {
            return Ok(false);
        }
        tokio::time::sleep(Duration::from_millis(POLL_MS)).await;
    }
}

async fn type_text(hands: &mut Hands<'_>, request: &ActRequest, front: &Surface, live: &UiLive) -> Result<Outcome> {
    let typable = live.takes_value || matches!(live.node.role.as_str(), "edit" | "doc" | "combo" | "spin");
    if !typable || (live.read_only && live.takes_value && live.node.role != "doc") {
        return Err(anyhow::anyhow!("pattern_unavailable:That control doesn't take text."));
    }
    let before = read_text(hands.state, &request.element_id).await?;
    if request.mode == TextMode::Replace && before.as_deref().is_some_and(|b| same_text(b, &request.text)) {
        return Ok(Outcome::already("text"));
    }
    let wait = request.wait_ms.unwrap_or(1_500) + (request.text.chars().count() as u64) / 2;
    let direct = request.mode == TextMode::Replace
        && !request.by_hand()
        && live.takes_value
        && !live.read_only
        && !live.multiline
        && !is_chromium(front);
    if direct {
        match hands.state.uia.press(&request.element_id, Press::Value(request.text.clone())).await? {
            Pressed::Done | Pressed::StillRunning => {
                let landed = wait_for_text(hands, request, before.as_deref(), wait).await?;
                let sent = Outcome::sent("control");
                return Ok(if landed { sent.seen("text", "") } else { sent });
            }
            Pressed::Unsure(why) => {
                let mut sent = Outcome::sent("control");
                sent.unsure = truncate_chars(&why, 120);
                let landed = wait_for_text(hands, request, before.as_deref(), wait).await?;
                return Ok(if landed { sent.seen("text", "") } else { sent });
            }
            Pressed::Unavailable(_) => {}
        }
    }
    hold_field(hands, request, front).await?;
    match request.mode {
        TextMode::Replace if before.as_deref().is_none_or(|b| !b.is_empty()) => {
            hands.keys(front, "ctrl+a").await?;
            if request.text.is_empty() {
                hands.keys(front, "delete").await?;
            }
        }
        TextMode::Append => {
            hands.keys(front, if live.multiline { "ctrl+end" } else { "end" }).await?;
        }
        _ => {}
    }
    if !request.text.is_empty() {
        if !hands.state.uia.holds_focus(&request.element_id).await? {
            return Err(anyhow::anyhow!("stale_target:The field lost the keyboard, so nothing was typed."));
        }
        let action = if must_paste(&request.text, live.multiline) {
            NativeAction::PasteText { text: request.text.clone(), restore_clipboard: true }
        } else {
            NativeAction::Type { text: request.text.clone(), press_enter: false, delay_ms: None }
        };
        hands.send(front, action).await?;
    }
    let sent = Outcome::sent("keyboard");
    let landed = wait_for_text(hands, request, before.as_deref(), wait).await?;
    Ok(if landed { sent.seen("text", "") } else { sent })
}

fn shows_choice(live: &UiLive, wanted: &str) -> bool {
    let wanted = nikki_uia::clean_label(wanted);
    let matches = |text: &str| nikki_uia::clean_label(text) == wanted;
    live.chosen.iter().any(|c| matches(c)) || live.text.as_deref().is_some_and(matches) || matches(&live.node.name)
}

async fn choose(hands: &mut Hands<'_>, request: &ActRequest, app: &App, front: &Surface, live: &UiLive) -> Result<Outcome> {
    let id = request.element_id.clone();
    if hands.state.uia.live(&id, true).await?.is_some_and(|l| shows_choice(&l, &request.text)) {
        return Ok(Outcome::already("choice"));
    }
    if live.expanded != Some(true) {
        let order = if live.node.actions.contains(&UiAction::Expand) { vec![Press::Expand] } else { Vec::new() };
        press_or_click(hands, request, front, &live.node, order, 1).await?;
    }
    let deadline = Instant::now() + Duration::from_millis(1_500);
    let option = loop {
        tokio::time::sleep(Duration::from_millis(120)).await;
        hands.keep_going()?;
        let now = open_app(hands.state, app.window.hwnd).await?;
        let found = hands.state.uia.locate(now.reachable(), &request.text, None, Purpose::Select, true).await?;
        let picks: Vec<_> = found
            .nodes
            .into_iter()
            .filter(|n| matches!(n.node.role.as_str(), "item" | "menu" | "rad" | "btn" | "chk" | "text" | "ctrl"))
            .collect();
        if found.status == MatchStatus::Found
            && let Some(option) = picks.into_iter().next()
        {
            break Some(option);
        }
        if Instant::now() >= deadline {
            break None;
        }
    };
    let Some(option) = option else {
        let _ = hands.state.uia.press(&id, Press::Collapse).await;
        return Err(anyhow::anyhow!("control_not_found:That choice isn't in the list."));
    };
    let place = if request.real_input == Some(false) { None } else { hands.state.uia.click_point(&option.node.id).await? };
    let outcome = if let Some((x, y)) = place {
        let front = open_app(hands.state, app.window.hwnd).await?.front().clone();
        hands.send(&front, click_at(x, y, "left", 1)).await?;
        Outcome::sent("mouse")
    } else {
        press_first(hands, &option.node.id, vec![Press::Select, Press::Invoke])
            .await?
            .ok_or_else(|| anyhow::anyhow!("control_covered:Something covers that choice."))?
    };
    let mut shown = false;
    for _ in 0..12 {
        tokio::time::sleep(Duration::from_millis(POLL_MS)).await;
        shown = hands.state.uia.live(&id, true).await?.is_some_and(|l| shows_choice(&l, &request.text));
        if shown {
            break;
        }
    }
    let open = hands.state.uia.live(&id, false).await?.is_some_and(|l| l.expanded == Some(true));
    if open {
        let _ = hands.state.uia.press(&id, Press::Collapse).await;
    }
    Ok(if shown { outcome.seen("choice", &request.text) } else { outcome })
}

fn wanted_number(text: &str, limits: Option<(f64, f64)>) -> Option<f64> {
    let trimmed = text.trim();
    let (number, percent) = match trimmed.strip_suffix('%') {
        Some(rest) => (rest.trim(), true),
        None => (trimmed, false),
    };
    let value: f64 = number.parse().ok()?;
    let (low, high) = limits.unwrap_or((0.0, 100.0));
    let value = if percent { low + (high - low) * value / 100.0 } else { value };
    (value.is_finite() && value >= low && value <= high).then_some(value)
}

async fn set_number(hands: &mut Hands<'_>, request: &ActRequest, front: &Surface, live: &UiLive) -> Result<Outcome> {
    let Some(now) = live.range else {
        if live.node.role != "slider" {
            return type_text(hands, request, front, live).await;
        }
        let number = wanted_number(&request.text, live.range_limits)
            .ok_or_else(|| anyhow::anyhow!("invalid_args:That value is outside what this control allows."))?;
        let plain = ActRequest { text: number.to_string(), mode: TextMode::Replace, submit: false, ..request.clone() };
        return type_text(hands, &plain, front, live).await;
    };
    let wanted = wanted_number(&request.text, live.range_limits)
        .ok_or_else(|| anyhow::anyhow!("invalid_args:That value is outside what this control allows."))?;
    let span = live.range_limits.map(|(low, high)| (high - low).abs()).unwrap_or(100.0).max(1.0);
    let close = |value: f64| (value - wanted).abs() <= span / 100.0;
    if (now - wanted).abs() < f64::EPSILON {
        return Ok(Outcome::already("value"));
    }
    match hands.state.uia.press(&request.element_id, Press::Range(wanted)).await? {
        Pressed::Unavailable(why) => return Err(anyhow::anyhow!("pattern_unavailable:{why}")),
        Pressed::Done | Pressed::StillRunning | Pressed::Unsure(_) => {}
    }
    let sent = Outcome::sent("control");
    for _ in 0..12 {
        tokio::time::sleep(Duration::from_millis(POLL_MS)).await;
        let value = hands.state.uia.live(&request.element_id, false).await?.and_then(|l| l.range);
        if value.is_some_and(close) {
            return Ok(sent.seen("value", &format!("{}", value.unwrap_or(wanted).round())));
        }
    }
    Ok(sent)
}

fn at_the_end(live: &UiLive, direction: ScrollDirection) -> bool {
    let Some((across, down)) = live.scrolled else { return false };
    match direction {
        ScrollDirection::Up => down <= 0.0,
        ScrollDirection::Down => down >= 99.9 || !live.can_scroll.1,
        ScrollDirection::Left => across <= 0.0,
        ScrollDirection::Right => across >= 99.9 || !live.can_scroll.0,
    }
}

async fn scroll(hands: &mut Hands<'_>, request: &ActRequest, app: &App, front: &Surface, live: &UiLive, before: &Before) -> Result<Outcome> {
    let direction = request.direction.unwrap_or(ScrollDirection::Down);
    let steps = request.steps.unwrap_or(1);
    let sideways = matches!(direction, ScrollDirection::Left | ScrollDirection::Right);
    let can = if sideways { live.can_scroll.0 } else { live.can_scroll.1 };
    if live.scrolled.is_some() && at_the_end(live, direction) {
        return Ok(Outcome::already("end"));
    }
    if can && !request.by_hand() {
        for _ in 0..steps {
            hands.keep_going()?;
            if !matches!(
                hands.state.uia.press(&request.element_id, Press::Scroll(direction)).await?,
                Pressed::Done | Pressed::StillRunning
            ) {
                break;
            }
            tokio::time::sleep(Duration::from_millis(40)).await;
        }
        let sent = Outcome::sent("control");
        for _ in 0..8 {
            let now = hands.state.uia.live(&request.element_id, false).await?;
            if now.as_ref().is_some_and(|l| l.scrolled.is_some() && l.scrolled != live.scrolled) {
                let ended = now.is_some_and(|l| at_the_end(&l, direction));
                return Ok(sent.seen("scrolled", if ended { "end" } else { "" }));
            }
            tokio::time::sleep(Duration::from_millis(POLL_MS)).await;
        }
        return watch(hands, app, before, sent, 200, true).await;
    }
    let (x, y) = mouse_point(hands.state, request).await.unwrap_or_else(|_| live.node.rect.center());
    let sign = if matches!(direction, ScrollDirection::Down | ScrollDirection::Left) { -1 } else { 1 };
    let delta = sign * 3 * i32::from(steps);
    let wheel = NativeAction::Scroll { x, y, delta, horizontal: sideways, modifiers: Vec::new(), restore_cursor: false };
    hands.send(front, wheel).await?;
    watch(hands, app, before, Outcome::sent("mouse"), request.wait_ms.unwrap_or(700), true).await
}

async fn deliver(hands: &mut Hands<'_>, request: &ActRequest) -> Result<Outcome> {
    let state = hands.state;
    let app = open_app(state, request.hwnd).await?;
    if app.pid != request.pid {
        return Err(anyhow::anyhow!("stale_target:Window identity changed."));
    }
    let front = come_forward(state, &app).await?;
    let live = check_target(state, request).await?;
    hands.keep_going()?;
    let node = live.node.clone();
    let uses_mouse = matches!(request.verb, Verb::DoubleClick | Verb::RightClick | Verb::Hover | Verb::Drag) || request.by_hand();
    let before = match request.verb {
        Verb::Type | Verb::Choose | Verb::Set | Verb::Hover | Verb::Focus => None,
        _ => {
            let looked = remember(state, &app, uses_mouse.then_some(front.hwnd)).await?;
            Some(Before { target: Some((node.role.clone(), node.name.clone())), ..looked })
        }
    };
    let quick = request.wait_ms.unwrap_or(1_300);
    let outcome = match (request.verb, &before) {
        (Verb::Click | Verb::Open, Some(before)) => {
            let order = press_order(&node, live.expanded, request.verb);
            let clicks = if request.verb == Verb::Open { 2 } else { 1 };
            let sent = press_or_click(hands, request, &front, &node, order, clicks).await?;
            let wait = if request.verb == Verb::Open { request.wait_ms.unwrap_or(4_000) } else { quick };
            settle_click(hands, request, &app, &node, before, sent, wait).await?
        }
        (Verb::DoubleClick | Verb::RightClick, Some(before)) => {
            let (x, y) = mouse_point(state, request).await?;
            let action = if request.verb == Verb::RightClick { click_at(x, y, "right", 1) } else { click_at(x, y, "left", 2) };
            hands.send(&front, action).await?;
            let wait = if request.verb == Verb::DoubleClick { request.wait_ms.unwrap_or(3_000) } else { quick };
            watch(hands, &app, before, Outcome::sent("mouse"), wait, false).await?
        }
        (Verb::Drag, Some(before)) => {
            let (x1, y1) = mouse_point(state, request).await.unwrap_or_else(|_| node.rect.center());
            let [x2, y2] = request.to.unwrap_or([x1, y1]);
            let drag = NativeAction::Drag { x1, y1, x2, y2, button: None, modifiers: Vec::new(), restore_cursor: false };
            hands.send(&front, drag).await?;
            watch(hands, &app, before, Outcome::sent("mouse"), quick, true).await?
        }
        (Verb::Hover, _) => {
            let (x, y) = mouse_point(state, request).await?;
            hands.send(&front, NativeAction::Move { x, y, modifiers: Vec::new(), relative: false }).await?;
            Outcome::sent("mouse").seen("pointer", "")
        }
        (Verb::Focus, _) => {
            hold_field(hands, request, &front).await?;
            Outcome::sent("keyboard").seen("focused", "")
        }
        (Verb::Type, _) => {
            let typed = type_text(hands, request, &front, &live).await?;
            if request.submit { submit(hands, request, &app, typed).await? } else { typed }
        }
        (Verb::Choose, _) => choose(hands, request, &app, &front, &live).await?,
        (Verb::Set, _) => set_number(hands, request, &front, &live).await?,
        (Verb::Scroll, Some(before)) => scroll(hands, request, &app, &front, &live, before).await?,
        (_, Some(before)) => switch_to(hands, request, &front, &live, before, &app).await?,
        _ => return Err(anyhow::anyhow!("invalid_args:That action isn't supported.")),
    };
    Ok(outcome)
}

async fn settle_click(
    hands: &mut Hands<'_>,
    request: &ActRequest,
    app: &App,
    node: &UiNode,
    before: &Before,
    sent: Outcome,
    wait_ms: u64,
) -> Result<Outcome> {
    let id = &request.element_id;
    if nikki_uia::is_editable(node) {
        for _ in 0..8 {
            if hands.state.uia.holds_focus(id).await? {
                return Ok(sent.seen("focused", ""));
            }
            tokio::time::sleep(Duration::from_millis(60)).await;
        }
    }
    let watched = watch(hands, app, before, sent, wait_ms, false).await?;
    if watched.verified || !is_interactive(node) {
        return Ok(watched);
    }
    let now = hands.state.uia.live(id, false).await?;
    if let Some(live) = &now
        && live.selected == Some(true)
        && matches!(live.node.role.as_str(), "item" | "tab" | "rad")
    {
        return Ok(watched.seen("state", "selected"));
    }
    Ok(watched)
}

async fn submit(hands: &mut Hands<'_>, request: &ActRequest, app: &App, typed: Outcome) -> Result<Outcome> {
    if !typed.verified {
        return Ok(typed);
    }
    let now = open_app(hands.state, app.window.hwnd).await?;
    let front = now.front().clone();
    if !hands.state.uia.holds_focus(&request.element_id).await? {
        hold_field(hands, request, &front).await?;
    }
    let before = remember(hands.state, &now, None).await?;
    hands.keys(&front, "enter").await?;
    let sent = watch(hands, &now, &before, Outcome::sent("keyboard"), request.wait_ms.unwrap_or(3_000), false).await?;
    Ok(Outcome { detail: sent.detail, effect: if sent.verified { sent.effect } else { "typed" }, ..sent })
}

pub async fn act(state: &SidecarState, request: ActRequest, start_gen: u64, guard: OwnedMutexGuard<()>) -> Result<Value> {
    let started = Instant::now();
    let cancel = state.register_cancel_flag(start_gen);
    let mut hands = Hands { state, guard: Some(guard), cancel: cancel.clone(), _on_drop: CancelGuard { flag: cancel } };
    let outcome = deliver(&mut hands, &request).await?;
    let control: Option<SafeNode> = if is_valid_window(request.hwnd) {
        state.uia.live(&request.element_id, false).await.ok().flatten().map(|l| sanitize_node(&l.node))
    } else {
        None
    };
    let front = foreground_hwnd();
    let front_window = if front == request.hwnd || !is_valid_window(front) {
        None
    } else {
        let info = nikki_uia::window_info_from_hwnd(front, true);
        let pid = hwnd_pid(front);
        is_blocked_window(&info, pid, &state.exclude_pids).is_none().then(|| sanitize_window(&info, pid))
    };
    drop(hands);
    Ok(json!({
        "hwnd": request.hwnd,
        "sent": outcome.delivered,
        "delivered": outcome.delivered,
        "verified": outcome.verified,
        "already": outcome.already,
        "method": outcome.method,
        "effect": outcome.effect,
        "detail": outcome.detail,
        "picture_changed": outcome.picture_changed,
        "unsure": outcome.unsure,
        "state": control.as_ref().and_then(|c| c.state.clone()),
        "control": control,
        "front": front_window,
        "took_ms": started.elapsed().as_millis() as u64,
    }))
}

pub struct Evidence {
    before: Before,
    hwnd: isize,
    pids: Vec<u32>,
    clipboard: u32,
    area: Option<Rect>,
    text: Option<(String, Option<String>)>,
}

async fn focused_text(state: &SidecarState) -> Option<String> {
    let focused = state.uia.query_focused().await.ok().flatten()?;
    if sanitize_node(&focused).is_protected {
        return None;
    }
    state.uia.live(&focused.id, true).await.ok().flatten().and_then(|l| l.text)
}

fn typed_part(action: &NativeAction) -> Option<String> {
    match action {
        NativeAction::Type { text, .. } | NativeAction::PasteText { text, .. } => Some(text.clone()),
        NativeAction::RunSteps { steps, .. } => steps.iter().rev().find_map(typed_part),
        _ => None,
    }
    .filter(|t| !t.trim().is_empty())
}

fn touched_area(action: &NativeAction) -> Option<Rect> {
    let around = |points: &mut dyn Iterator<Item = (i32, i32)>| {
        points.fold(None, |area: Option<Rect>, (x, y)| {
            let area = area.unwrap_or(Rect { left: x, top: y, right: x + 1, bottom: y + 1 });
            Some(Rect {
                left: area.left.min(x - 3),
                top: area.top.min(y - 3),
                right: area.right.max(x + 4),
                bottom: area.bottom.max(y + 4),
            })
        })
    };
    match action {
        NativeAction::DrawStrokes { strokes, .. } => {
            around(&mut strokes.iter().flat_map(|s| s.points.iter().map(|p| (p[0], p[1]))))
        }
        NativeAction::Drag { x1, y1, x2, y2, .. } => around(&mut [(*x1, *y1), (*x2, *y2)].into_iter()),
        NativeAction::RunSteps { steps, .. } => {
            let mut corners = Vec::new();
            for area in steps.iter().filter_map(touched_area) {
                corners.push((area.left + 3, area.top + 3));
                corners.push((area.right - 4, area.bottom - 4));
            }
            around(&mut corners.into_iter())
        }
        _ => None,
    }
}

pub async fn begin_evidence(state: &SidecarState, request: &NativeRequest) -> Option<Evidence> {
    let app = open_app(state, request.hwnd).await.ok()?;
    let front = app.front().clone();
    let area = touched_area(&request.action).map(|a| Rect {
        left: a.left - front.rect.left,
        top: a.top - front.rect.top,
        right: a.right - front.rect.left,
        bottom: a.bottom - front.rect.top,
    });
    let needs_picture = !native_actions::is_keyboard_action(&request.action);
    let before = remember(state, &app, needs_picture.then_some(front.hwnd)).await.ok()?;
    let text = match typed_part(&request.action) {
        Some(text) => Some((text, focused_text(state).await)),
        None => None,
    };
    Some(Evidence {
        before,
        hwnd: app.window.hwnd,
        pids: app.surfaces.iter().map(|s| s.pid).collect(),
        clipboard: native_actions::clipboard_sequence_number(),
        area,
        text,
    })
}

pub async fn finish_evidence(state: &SidecarState, evidence: Evidence, action: &NativeAction, result: &mut Value) {
    let Some(map) = result.as_object_mut() else { return };
    if map.get("stopped_reason").is_some() || map.get("sent") == Some(&json!(false)) {
        return;
    }
    let copies = matches!(action, NativeAction::Hotkey { keys } if matches!(
        keys.to_ascii_lowercase().replace(' ', "").as_str(),
        "ctrl+c" | "ctrl+x" | "ctrl+insert"
    ));
    let moves = matches!(action, NativeAction::Scroll { .. } | NativeAction::Drag { .. } | NativeAction::RunSteps { .. });
    let deadline = Instant::now() + Duration::from_millis(1_200);
    let mut effect: Option<(&'static str, String)> = None;
    loop {
        tokio::time::sleep(Duration::from_millis(POLL_MS)).await;
        if let Some((text, before)) = &evidence.text {
            let shown = focused_text(state).await;
            if text_landed(before.as_deref(), shown.as_deref(), text, TextMode::Insert) {
                effect = Some(("text", String::new()));
                break;
            }
        }
        if copies && native_actions::clipboard_sequence_number() != evidence.clipboard {
            effect = Some(("copied", String::new()));
            break;
        }
        let last_try = Instant::now() >= deadline;
        if evidence.text.is_none()
            && let Ok(seen) = look_again(state, evidence.hwnd, &evidence.before, &evidence.pids, evidence.before.slow && !last_try).await
        {
            effect = seen.effect.or_else(|| (moves && seen.diff.moved > 0).then(|| ("moved", String::new())));
            if effect.is_some() {
                break;
            }
        }
        if last_try {
            break;
        }
    }
    let mut picture_changed = false;
    if effect.is_none()
        && let Some(picture) = &evidence.before.picture
        && let Some(after) = take_picture(picture.hwnd).await
    {
        picture_changed = changed_pixels(picture, &after, evidence.area) >= MIN_CHANGED_PIXELS;
        if picture_changed && evidence.area.is_some() {
            effect = Some(("drawn", String::new()));
        }
    }
    map.insert("picture_changed".into(), json!(picture_changed));
    match effect {
        Some((effect, detail)) => {
            map.insert("verified".into(), json!(true));
            map.insert("effect".into(), json!(effect));
            map.insert("detail".into(), json!(safe_label(&detail)));
            map.insert("message".into(), json!("The app reacted to the input."));
        }
        None => {
            map.insert("verified".into(), json!(false));
            map.insert("effect".into(), json!("none"));
        }
    }
}

pub fn own_dialog_in_front(hwnd: isize, pid: u32) -> Option<(isize, u32)> {
    let front = foreground_hwnd();
    if front == 0 || front == hwnd || hwnd_pid(front) != Some(pid) {
        return None;
    }
    let app = nikki_uia::app_windows(hwnd)?;
    let popup = app.popups.iter().find(|p| p.hwnd == front && p.pid == pid && p.enabled)?;
    (!native_actions::is_shell_or_credential_class(&popup.class_name)).then_some((front, pid))
}

pub fn is_own_popup(popup: isize, hwnd: isize, pid: u32) -> bool {
    popup != 0
        && popup != hwnd
        && hwnd_pid(popup) == Some(pid)
        && nikki_uia::app_windows(hwnd).is_some_and(|app| app.popups.iter().any(|p| p.hwnd == popup))
}

#[cfg(test)]
mod tests {
    use super::*;
    use nikki_uia::TopWindow;
    use std::collections::HashSet;

    fn request(verb: &str, extra: &str) -> std::result::Result<ActRequest, String> {
        let line = format!(
            r#"{{"hwnd":5,"pid":6,"element_id":"e1","verb":"{verb}","expected_role":"btn","expected_name":"Save","expected_rect":[1,2,30,40]{extra}}}"#
        );
        let parsed: ActRequest = serde_json::from_str(&line).map_err(|e| e.to_string())?;
        parsed.validate().map_err(str::to_string)?;
        Ok(parsed)
    }

    fn node(role: &str, actions: &[UiAction]) -> UiNode {
        UiNode { role: role.into(), actions: actions.to_vec(), is_enabled: true, ..UiNode::default() }
    }

    #[test]
    fn act_requests_are_strict() {
        assert!(request("click", "").is_ok());
        assert!(request("type", r#","text":"hello","mode":"append""#).is_ok());
        assert!(request("scroll", r#","direction":"down","steps":3"#).is_ok());
        assert!(request("drag", r#","to":[40,50]"#).is_ok());
        for (verb, extra) in [
            ("shell", ""),
            ("click", r#","text":"x""#),
            ("click", r#","command":"x""#),
            ("click", r#","submit":true"#),
            ("scroll", ""),
            ("scroll", r#","direction":"down","steps":0"#),
            ("drag", ""),
            ("drag", r#","to":[400000,1]"#),
            ("choose", ""),
            ("click", r#","wait_ms":60000"#),
        ] {
            assert!(request(verb, extra).is_err(), "{verb} {extra}");
        }
    }

    #[test]
    fn pointing_actions_use_the_real_mouse_unless_asked_otherwise() {
        for verb in ["click", "select", "on", "off", "toggle"] {
            assert!(request(verb, "").unwrap().by_hand(), "{verb}");
        }
        assert!(!request("click", r#","real_input":false"#).unwrap().by_hand());
        for verb in ["expand", "collapse", "open", "focus"] {
            assert!(!request(verb, "").unwrap().by_hand(), "{verb}");
        }
        assert!(request("type", r#","text":"x","real_input":true"#).unwrap().by_hand());
    }

    #[test]
    fn a_control_that_cannot_be_reached_is_pressed_by_its_own_action() {
        assert_eq!(press_order(&node("btn", &[UiAction::Invoke]), None, Verb::Click), vec![Press::Invoke]);
        assert_eq!(press_order(&node("btn", &[UiAction::Toggle]), None, Verb::Click), vec![Press::Toggle]);
        let menu = node("menu", &[UiAction::Invoke, UiAction::Expand]);
        assert_eq!(press_order(&menu, Some(false), Verb::Click), vec![Press::Expand]);
        assert_eq!(press_order(&menu, Some(true), Verb::Click), vec![Press::Collapse]);
        assert_eq!(press_order(&node("tab", &[UiAction::Select]), None, Verb::Click), vec![Press::Select]);
        assert_eq!(press_order(&node("btn", &[]), None, Verb::Click), vec![]);
    }

    #[test]
    fn clicking_a_list_item_selects_it_and_opening_it_is_separate() {
        let file = node("item", &[UiAction::Invoke, UiAction::Select]);
        assert_eq!(press_order(&file, None, Verb::Click), vec![]);
        assert_eq!(press_order(&file, None, Verb::Open), vec![Press::Invoke]);
    }

    #[test]
    fn a_selected_folder_is_only_open_when_it_says_so() {
        let mut folder = UiLive { selected: Some(true), expanded: Some(false), ..UiLive::default() };
        folder.node.state = Some("selected".into());
        assert_eq!(stands(&folder, Verb::Expand, Some("selected")), None);
        assert_eq!(stands(&folder, Verb::Collapse, Some("selected")), Some("collapsed"));
        assert_eq!(stands(&folder, Verb::Select, Some("selected")), Some("selected"));
        folder.expanded = Some(true);
        assert_eq!(stands(&folder, Verb::Expand, Some("selected")), Some("expanded"));
    }

    #[test]
    fn a_toggle_must_really_flip() {
        let live = |state: &str| {
            let mut live = UiLive::default();
            live.node.state = Some(state.into());
            live
        };
        assert_eq!(stands(&live("on"), Verb::Toggle, Some("off")), Some("on"));
        assert_eq!(stands(&live("on"), Verb::Toggle, Some("on")), None);
        assert_eq!(stands(&live("off"), Verb::Toggle, Some("on")), Some("off"));
        assert_eq!(stands(&live("on"), Verb::Off, Some("on")), None);
    }

    #[test]
    fn the_controls_own_change_is_named_first() {
        let change = |name: &str, state: &str| NamedChange { role: "tab".into(), name: name.into(), state: state.into() };
        let diff = LookDiff { restated: vec![change("General", ""), change("Advanced", "selected")], ..LookDiff::default() };
        let target = ("tab".to_string(), "Advanced".to_string());
        assert_eq!(what_changed(&diff, Some(&target)), "Advanced (selected)");
        assert_eq!(what_changed(&diff, None), "General");
    }

    #[test]
    fn typed_text_counts_only_when_it_is_new() {
        assert!(text_landed(Some(""), Some("hello"), "hello", TextMode::Replace));
        assert!(!text_landed(Some(""), Some("hello world"), "hello", TextMode::Replace));
        assert!(!text_landed(Some("hello"), Some("hello"), "hello", TextMode::Append));
        assert!(text_landed(Some("hello"), Some("hello hello"), "hello", TextMode::Append));
        assert!(!text_landed(Some(""), None, "hello", TextMode::Insert));
    }

    #[test]
    fn line_breaks_never_press_enter_in_a_single_line_field() {
        assert!(must_paste("one\ntwo", false));
        assert!(!must_paste("one\ntwo", true));
        assert!(must_paste("a\tb", true));
        assert!(must_paste(&"x".repeat(LONG_TEXT_CHARS + 1), true));
        assert!(!must_paste("hello", false));
    }

    #[test]
    fn only_windows_of_the_app_count_as_a_reaction() {
        let own = HashSet::from([99]);
        let opened = |pid: u32, hwnd: isize| LookDiff { opened: vec![TopWindow { hwnd, pid, title: "New".into() }], ..LookDiff::default() };
        assert_eq!(judge(&opened(7, 3), &[7], &own, None).unwrap().0, "opened");
        assert!(judge(&opened(8, 3), &[7], &own, None).is_none());
        assert!(judge(&opened(99, 3), &[7, 99], &own, None).is_none());
        let front = LookDiff { foreground: Some(3), ..opened(8, 3) };
        assert_eq!(judge(&front, &[7], &own, None).unwrap().0, "opened");
        let state = LookDiff { restated: vec![NamedChange { role: "btn".into(), name: "Bold".into(), state: "on".into() }], ..LookDiff::default() };
        assert_eq!(judge(&state, &[7], &own, None).unwrap(), ("changed", "Bold (on)".to_string()));
        assert!(judge(&LookDiff { focus_moved: true, moved: 4, ..LookDiff::default() }, &[7], &own, None).is_none());
    }

    #[test]
    fn slider_values_accept_numbers_and_percent() {
        assert_eq!(wanted_number("40", Some((0.0, 100.0))), Some(40.0));
        assert_eq!(wanted_number("50%", Some((0.0, 10.0))), Some(5.0));
        assert_eq!(wanted_number("140", Some((0.0, 100.0))), None);
        assert_eq!(wanted_number("loud", Some((0.0, 100.0))), None);
    }

    #[test]
    fn a_choice_is_confirmed_from_the_control_itself() {
        let live = UiLive { text: Some("Dark".into()), ..UiLive::default() };
        assert!(shows_choice(&live, "dark"));
        assert!(!shows_choice(&live, "Light"));
        assert!(shows_choice(&UiLive { chosen: vec!["Light".into()], ..UiLive::default() }, "Light"));
    }

    #[test]
    fn a_picture_change_is_measured_inside_the_touched_area() {
        let blank = |fill: u8| Picture { hwnd: 1, width: 20, height: 20, pixels: vec![fill; 20 * 20 * 4] };
        let before = blank(255);
        let mut after = blank(255);
        for x in 2..12usize {
            for y in 2..6usize {
                after.pixels[(y * 20 + x) * 4] = 0;
            }
        }
        assert_eq!(changed_pixels(&before, &after, None), 40);
        assert_eq!(changed_pixels(&before, &after, Some(Rect { left: 12, top: 0, right: 20, bottom: 20 })), 0);
        let action: NativeAction = serde_json::from_str(r#"{"kind":"drag","x1":10,"y1":10,"x2":30,"y2":14}"#).unwrap();
        assert_eq!(touched_area(&action), Some(Rect { left: 7, top: 7, right: 34, bottom: 18 }));
    }

    #[test]
    fn secret_labels_never_leave_in_a_detail() {
        assert_eq!(safe_label("Your password is weak"), "[protected]");
        assert_eq!(Outcome::sent("mouse").seen("opened", "Save As").detail, "Save As");
    }
}
