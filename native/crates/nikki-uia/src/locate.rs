use crate::types::{Rect, UiAction, UiNode, normalize_role_tag};

const MIN_SCORE: i32 = 40;
const TIE_MARGIN: i32 = 2;
const MAX_SUGGESTIONS: usize = 8;

const EDITABLE: &[&str] = &["edit", "doc", "combo", "spin"];

const ROLE_WORDS: &[(&str, &[&str])] = &[
    ("radio button", &["rad"]),
    ("check box", &["chk"]),
    ("tick box", &["chk"]),
    ("toggle switch", &["btn", "chk"]),
    ("toggle button", &["btn", "chk"]),
    ("push button", &["btn"]),
    ("menu item", &["menu", "btn", "item"]),
    ("menu option", &["menu", "btn", "item"]),
    ("list item", &["item"]),
    ("tree item", &["item"]),
    ("combo box", &["combo"]),
    ("list box", &["list", "combo"]),
    ("drop down", &["combo", "btn", "menu"]),
    ("text editor", EDITABLE),
    ("text box", EDITABLE),
    ("text field", EDITABLE),
    ("text area", EDITABLE),
    ("text input", EDITABLE),
    ("input field", EDITABLE),
    ("input box", EDITABLE),
    ("edit box", EDITABLE),
    ("edit field", EDITABLE),
    ("button", &["btn"]),
    ("icon", &["btn", "img", "item", "tab", "link"]),
    ("hyperlink", &["link"]),
    ("link", &["link"]),
    ("tab", &["tab"]),
    ("checkbox", &["chk"]),
    ("switch", &["btn", "chk"]),
    ("toggle", &["btn", "chk"]),
    ("radio", &["rad"]),
    ("menu", &["menu", "btn"]),
    ("option", &["menu", "item", "rad", "btn", "chk", "combo"]),
    ("combobox", &["combo"]),
    ("dropdown", &["combo", "btn", "menu"]),
    ("textbox", EDITABLE),
    ("textarea", EDITABLE),
    ("editor", EDITABLE),
    ("field", EDITABLE),
    ("input", EDITABLE),
    ("box", &["edit", "doc", "combo", "chk", "spin"]),
    ("tool", &["btn", "rad", "item", "chk"]),
    ("page", &["item", "tab", "link", "btn"]),
    ("section", &["item", "tab", "link", "btn"]),
    ("cell", &["item", "edit"]),
    ("slider", &["slider"]),
    ("folder", &["item", "link", "btn"]),
    ("file", &["item", "link", "btn"]),
    ("item", &["item", "menu", "link"]),
    ("row", &["item"]),
    ("list", &["list", "combo"]),
];

const LEADING_ROLE_WORDS: &[&str] = &["cell", "button", "checkbox", "menu", "link", "tab", "row", "option", "folder", "file"];

const FILLER: &[&str] = &["the", "a", "an", "and"];

const MAKES_NEW: &[&str] = &["new", "add", "create"];

const CHANGES_MEANING: &[&str] = &[
    "add", "all", "allow", "archive", "as", "block", "buy", "cancel", "clear", "close", "copy", "create", "cut",
    "delete", "deny", "disable", "discard", "dont", "download", "edit", "empty", "enable", "end", "erase",
    "everyone", "exit", "export", "find", "format", "forward", "hibernate", "hide", "import", "install", "leave",
    "lock", "log", "logout", "move", "never", "new", "no", "not", "off", "open", "order", "others", "out",
    "overwrite", "paste", "pay", "permanently", "pin", "post", "print", "publish", "purchase", "quit", "redo",
    "remove", "rename", "replace", "reply", "report", "reset", "restart", "restore", "run", "save", "send",
    "share", "shut", "shutdown", "sign", "sleep", "start", "stop", "submit", "subscribe", "undo", "uninstall",
    "unpin", "unsubscribe", "upload", "without",
];

const NUMBER_WORDS: &[(&str, &str)] = &[
    ("0", "zero"),
    ("1", "one"),
    ("2", "two"),
    ("3", "three"),
    ("4", "four"),
    ("5", "five"),
    ("6", "six"),
    ("7", "seven"),
    ("8", "eight"),
    ("9", "nine"),
    ("+", "plus"),
    ("-", "minus"),
    ("*", "multiply"),
    ("x", "multiply"),
    ("×", "multiply"),
    ("/", "divide"),
    ("÷", "divide"),
    ("=", "equals"),
    ("%", "percent"),
];

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub enum Purpose {
    #[default]
    Click,
    Type,
    Toggle,
    Select,
    Expand,
    Scroll,
    Set,
}

impl Purpose {
    pub fn parse(raw: &str) -> Option<Self> {
        Some(match raw.trim().to_ascii_lowercase().as_str() {
            "" | "click" | "open" | "double_click" | "right_click" | "hover" | "drag" | "focus" => Self::Click,
            "type" => Self::Type,
            "toggle" => Self::Toggle,
            "select" | "choose" => Self::Select,
            "expand" | "collapse" => Self::Expand,
            "scroll" => Self::Scroll,
            "set" => Self::Set,
            _ => return None,
        })
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MatchKind {
    Exact,
    Label,
    Id,
    Partial,
    Role,
    NearLabel,
}

impl MatchKind {
    pub fn tag(self) -> &'static str {
        match self {
            Self::Exact => "exact",
            Self::Label => "label",
            Self::Id => "id",
            Self::Partial => "partial",
            Self::Role => "role",
            Self::NearLabel => "near_label",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Located {
    Found { index: usize, kind: MatchKind },
    Ambiguous { indexes: Vec<usize> },
    Missing { suggestions: Vec<usize> },
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Wanted {
    given: String,
    raw: String,
    full: String,
    name: String,
    roles: Vec<String>,
    role_given: bool,
}

impl Wanted {
    pub fn new(text: &str, role: Option<&str>) -> Self {
        let raw = text.trim().to_lowercase();
        let cleaned = clean_label(text);
        let full = without_article(&cleaned).to_string();
        let (name, words) = split_role(&full);
        let mut roles: Vec<String> = words.iter().map(|r| (*r).to_string()).collect();
        let role = role.map(normalize_role_tag).filter(|r| !r.is_empty());
        let role_given = role.is_some();
        if let Some(role) = role {
            roles = vec![role];
        }
        Self { given: text.trim().to_string(), raw, full, name, roles, role_given }
    }

    pub fn is_empty(&self) -> bool {
        self.full.is_empty() && self.roles.is_empty()
    }

    pub fn spellings(&self) -> Vec<String> {
        let mut out: Vec<String> = Vec::new();
        for text in [self.given.as_str(), self.name.as_str()] {
            let text = text.trim();
            let mut first = text.chars();
            let capital = first.next().map(|c| c.to_uppercase().chain(first).collect::<String>()).unwrap_or_default();
            let titled = text
                .split(' ')
                .map(|word| {
                    let mut rest = word.chars();
                    rest.next().map(|c| c.to_uppercase().chain(rest).collect::<String>()).unwrap_or_default()
                })
                .collect::<Vec<_>>()
                .join(" ");
            for form in [text.to_string(), capital, titled] {
                if !form.is_empty() && !out.contains(&form) {
                    out.push(form);
                }
            }
        }
        out
    }
}

fn is_modifier(part: &str) -> bool {
    matches!(part, "ctrl" | "control" | "shift" | "alt" | "win" | "windows" | "cmd" | "altgr")
}

fn is_named_key(part: &str) -> bool {
    let function_key = part.strip_prefix('f').is_some_and(|n| n.parse::<u8>().is_ok_and(|n| (1..=24).contains(&n)));
    function_key
        || matches!(
            part,
            "del" | "delete" | "ins" | "insert" | "esc" | "escape" | "enter" | "return" | "tab" | "space"
                | "spacebar" | "home" | "end" | "pgup" | "pgdn" | "page up" | "page down" | "backspace" | "up"
                | "down" | "left" | "right" | "plus" | "minus"
        )
}

fn is_shortcut(text: &str) -> bool {
    let text = text.trim();
    if text.is_empty() {
        return false;
    }
    text.split([',', ' ']).filter(|chord| !chord.is_empty()).all(|chord| {
        let parts: Vec<&str> = chord.split('+').collect();
        if parts.len() == 1 {
            return is_named_key(parts[0]);
        }
        let (last, held) = parts.split_last().unwrap_or((&"", &[]));
        !held.is_empty()
            && held.iter().all(|p| is_modifier(p.trim()))
            && (last.trim().chars().count() <= 1 || is_named_key(last.trim()))
    })
}

fn without_article(text: &str) -> &str {
    ["the ", "a ", "an "]
        .iter()
        .find_map(|article| text.strip_prefix(article))
        .map(str::trim_start)
        .filter(|rest| !rest.is_empty())
        .unwrap_or(text)
}

fn drop_inner_shortcuts(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut rest = text;
    while let Some(open) = rest.find('(') {
        let Some(close) = rest[open..].find(')').map(|at| open + at) else { break };
        out.push_str(&rest[..open]);
        if open > 0 && is_shortcut(&rest[open + 1..close]) {
            while out.ends_with(' ') {
                out.pop();
            }
        } else {
            out.push_str(&rest[open..=close]);
        }
        rest = &rest[close + 1..];
    }
    out.push_str(rest);
    out
}

fn strip_shortcut(text: &str) -> &str {
    let trimmed = text.trim_end();
    if let Some(open) = trimmed.strip_suffix(')').and_then(|body| body.rfind('(')) {
        let inner = &trimmed[open + 1..trimmed.len() - 1];
        if open > 0 && is_shortcut(inner) {
            return trimmed[..open].trim_end();
        }
    }
    if let Some(space) = trimmed.rfind(' ') {
        let last = &trimmed[space + 1..];
        if last.contains('+') && last.len() > 2 && is_shortcut(last) {
            return trimmed[..space].trim_end();
        }
    }
    trimmed
}

pub fn clean_label(raw: &str) -> String {
    let first = raw.trim_matches(['\t', '\r', '\n', ' ']).split('\t').next().unwrap_or_default();
    let mut plain = String::with_capacity(first.len());
    let mut chars = first.chars().peekable();
    while let Some(c) = chars.next() {
        match c {
            '&' if chars.peek() == Some(&'&') => {
                chars.next();
                plain.push('&');
            }
            '&' if chars.peek().is_some_and(|next| next.is_alphanumeric()) => {}
            '\u{2018}' | '\u{2019}' | '\u{02bc}' => plain.push('\''),
            '\u{201c}' | '\u{201d}' => plain.push('"'),
            '\u{2010}'..='\u{2015}' => plain.push('-'),
            '\u{200b}'..='\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2060}' | '\u{feff}' => {}
            c if c.is_whitespace() || c.is_control() => plain.push(' '),
            c if ('\u{e000}'..='\u{f8ff}').contains(&c) => plain.push(' '),
            c => plain.extend(c.to_lowercase()),
        }
    }
    let squashed = drop_inner_shortcuts(&plain.split_whitespace().collect::<Vec<_>>().join(" "));
    let mut text = strip_shortcut(&squashed);
    loop {
        let shorter = text
            .trim_end_matches(['…', ':', '*', ' '])
            .trim_end_matches("...")
            .trim_matches(['"', '\u{ab}', '\u{bb}', ' ']);
        if shorter.len() == text.len() || shorter.is_empty() {
            break;
        }
        text = shorter;
    }
    if text.len() > 2 && text.starts_with('\'') && text.ends_with('\'') {
        text = &text[1..text.len() - 1];
    }
    text.to_string()
}

fn split_role(full: &str) -> (String, Vec<&'static str>) {
    for (word, roles) in ROLE_WORDS {
        if full == *word {
            return (String::new(), roles.to_vec());
        }
        if let Some(rest) = full.strip_suffix(word)
            && let Some(name) = rest.strip_suffix(' ')
        {
            return (clean_label(name), roles.to_vec());
        }
    }
    for lead in LEADING_ROLE_WORDS {
        if let Some(name) = full.strip_prefix(lead).and_then(|rest| rest.strip_prefix(' '))
            && let Some((_, roles)) = ROLE_WORDS.iter().find(|(word, _)| word == lead)
        {
            return (clean_label(name), roles.to_vec());
        }
    }
    (full.to_string(), Vec::new())
}

fn one_spelling(word: String) -> String {
    let word = word.replace("colour", "color").replace("favourite", "favorite").replace("behaviour", "behavior");
    match word.as_str() {
        "centre" => return "center".into(),
        "grey" => return "gray".into(),
        "dialogue" => return "dialog".into(),
        "licence" => return "license".into(),
        "catalogue" => return "catalog".into(),
        _ => {}
    }
    if word.is_ascii() && word.len() > 5 {
        for (british, american) in [("ise", "ize"), ("ised", "ized"), ("ising", "izing"), ("isation", "ization")] {
            if let Some(stem) = word.strip_suffix(british) {
                return format!("{stem}{american}");
            }
        }
    }
    word
}

pub fn words(text: &str) -> Vec<String> {
    let joined: String = text.chars().filter(|c| !matches!(c, '\'' | '\u{2019}')).collect();
    let all: Vec<String> = joined
        .split(|c: char| !c.is_alphanumeric())
        .filter(|w| !w.is_empty())
        .map(|w| one_spelling(w.to_lowercase()))
        .collect();
    let telling: Vec<String> = all.iter().filter(|w| !FILLER.contains(&w.as_str())).cloned().collect();
    if telling.is_empty() { all } else { telling }
}

fn singular(word: &str) -> &str {
    if CHANGES_MEANING.contains(&word) {
        return word;
    }
    for ending in ["shes", "ches", "xes", "sses"] {
        if word.len() > ending.len() + 1 && word.ends_with(ending) {
            return &word[..word.len() - 2];
        }
    }
    if word.len() > 3 && word.ends_with('s') && !word.ends_with("ss") { &word[..word.len() - 1] } else { word }
}

fn nearly_the_same_words(wanted: &[String], shown: &[String]) -> bool {
    wanted.len() == shown.len()
        && wanted.iter().zip(shown).all(|(w, s)| {
            w == s || (!CHANGES_MEANING.contains(&w.as_str()) && !CHANGES_MEANING.contains(&singular(s)) && singular(w) == singular(s))
        })
}

fn id_words(id: &str) -> Vec<String> {
    let mut spaced = String::with_capacity(id.len() + 8);
    let mut last: Option<char> = None;
    for c in id.chars() {
        if let Some(prev) = last {
            let new_word = (prev.is_lowercase() && c.is_uppercase())
                || (prev.is_numeric() != c.is_numeric() && prev.is_alphanumeric() && c.is_alphanumeric());
            if new_word {
                spaced.push(' ');
            }
        }
        spaced.push(c);
        last = Some(c);
    }
    words(&spaced)
}

pub fn alternative(name: &str) -> Option<&'static str> {
    NUMBER_WORDS
        .iter()
        .find_map(|(symbol, word)| if *symbol == name { Some(*word) } else if *word == name { Some(*symbol) } else { None })
}

pub fn is_control(node: &UiNode) -> bool {
    matches!(
        node.role.as_str(),
        "btn" | "edit" | "combo" | "link" | "chk" | "rad" | "tab" | "menu" | "item" | "doc" | "slider" | "spin"
    ) || node.actions.iter().any(|a| matches!(a, UiAction::Toggle | UiAction::Select | UiAction::Expand))
}

pub fn is_interactive(node: &UiNode) -> bool {
    is_control(node) || node.actions.contains(&UiAction::Invoke)
}

pub fn is_editable(node: &UiNode) -> bool {
    matches!(node.role.as_str(), "edit" | "doc")
        || (matches!(node.role.as_str(), "combo" | "spin") && node.actions.contains(&UiAction::Value))
}

fn fits(node: &UiNode, purpose: Purpose) -> bool {
    match purpose {
        Purpose::Click => is_interactive(node),
        Purpose::Type => is_editable(node),
        Purpose::Toggle => {
            node.actions.contains(&UiAction::Toggle) || matches!(node.role.as_str(), "chk" | "rad")
        }
        Purpose::Select => {
            node.actions.contains(&UiAction::Select)
                || node.actions.contains(&UiAction::Expand)
                || matches!(node.role.as_str(), "item" | "tab" | "rad" | "combo")
        }
        Purpose::Expand => node.actions.contains(&UiAction::Expand),
        Purpose::Scroll => node.actions.contains(&UiAction::Scroll),
        Purpose::Set => matches!(node.role.as_str(), "slider" | "spin" | "combo" | "edit" | "chk"),
    }
}

fn extra_words_are_harmless(wanted: &[String], shown: &[String]) -> bool {
    let makes_new = wanted.len() > 1 && wanted.iter().any(|w| MAKES_NEW.contains(&w.as_str()));
    shown
        .iter()
        .filter(|w| !wanted.contains(w))
        .all(|w| !CHANGES_MEANING.contains(&w.as_str()) || (makes_new && MAKES_NEW.contains(&w.as_str())))
}

fn title_part(label: &str) -> Option<(&str, &str)> {
    [" - ", " (", ", ", ": ", " | "]
        .iter()
        .filter_map(|mark| label.find(mark).map(|at| (at, mark.len())))
        .filter(|(at, _)| *at > 0)
        .min()
        .map(|(at, len)| (&label[..at], &label[at + len..]))
}

fn details_are_harmless(details: &str) -> bool {
    words(details).iter().all(|w| matches!(w.as_str(), "new" | "off" | "no") || !CHANGES_MEANING.contains(&w.as_str()))
}

fn name_score(raw: &str, wanted: &str, node: &UiNode) -> Option<(i32, MatchKind)> {
    if wanted.is_empty() {
        return None;
    }
    let shown_raw = node.name.trim().to_lowercase();
    if !shown_raw.is_empty() && shown_raw == raw {
        return Some((100, MatchKind::Exact));
    }
    let shown = clean_label(&node.name);
    if !shown.is_empty() && shown == wanted {
        return Some((97, MatchKind::Label));
    }
    let other = alternative(wanted);
    if other.is_some_and(|o| o == shown) {
        return Some((95, MatchKind::Label));
    }
    let id = node.automation_id.trim();
    if !id.is_empty() && id.to_lowercase() == raw {
        return Some((90, MatchKind::Id));
    }
    let want_words = words(wanted);
    let mut id_parts = id_words(id);
    if let Some(symbol) = other
        && !id_parts.is_empty()
        && id_parts.iter().any(|w| w == symbol || w == wanted)
    {
        return Some((80, MatchKind::Id));
    }
    if want_words.is_empty() {
        return other.and_then(|o| name_score(o, o, node)).map(|(s, k)| (s - 5, k));
    }
    while id_parts.len() > want_words.len()
        && id_parts.last().is_some_and(|w| ROLE_WORDS.iter().any(|(role, _)| role == w) || w == "btn" || w == "txt")
    {
        id_parts.pop();
    }
    if !id_parts.is_empty() && id_parts == want_words {
        return Some((86, MatchKind::Id));
    }
    let long_enough = wanted.chars().filter(|c| c.is_alphanumeric()).count() >= 2;
    let shown_words = words(&shown);
    if shown_words == want_words && want_words.len() + 1 >= shown.split(' ').count() {
        return Some((94, MatchKind::Label));
    }
    if let Some((title, details)) = title_part(&shown)
        && words(title) == want_words
        && details_are_harmless(details)
    {
        return Some((88, MatchKind::Label));
    }
    if long_enough && nearly_the_same_words(&want_words, &shown_words) {
        return Some((76, MatchKind::Partial));
    }
    if long_enough
        && !shown_words.is_empty()
        && want_words.iter().all(|w| shown_words.contains(w))
        && extra_words_are_harmless(&want_words, &shown_words)
    {
        let extra = (shown_words.len() - want_words.len().min(shown_words.len())) as i32;
        let base = if shown_words.starts_with(&want_words) { 72 } else { 62 };
        return Some((base - (extra * 2).min(16), MatchKind::Partial));
    }
    if let Some(o) = other
        && shown_words.first().is_some_and(|w| w == o)
        && extra_words_are_harmless(&[o.to_string()], &shown_words)
    {
        return Some((70 - (shown_words.len() as i32).min(10), MatchKind::Partial));
    }
    if long_enough
        && !id_parts.is_empty()
        && want_words.iter().all(|w| id_parts.contains(w))
        && extra_words_are_harmless(&want_words, &id_parts)
    {
        return Some((50 - ((id_parts.len() - want_words.len()) as i32).min(8), MatchKind::Partial));
    }
    None
}

fn score(node: &UiNode, front: bool, wanted: &Wanted, purpose: Purpose) -> Option<(i32, MatchKind)> {
    let by_full = name_score(&wanted.raw, &wanted.full, node);
    let hinted = !wanted.roles.is_empty();
    let role_fits = wanted.roles.contains(&node.role);
    let by_name = if hinted && wanted.name != wanted.full { name_score(&wanted.name, &wanted.name, node) } else { None };
    let by_name = by_name.filter(|(_, kind)| role_fits || *kind != MatchKind::Partial).map(|(points, kind)| (points - 4, kind));
    let ((mut points, kind), role_word_in_label) = match (by_full, by_name) {
        (Some(a), Some(b)) => if b.0 > a.0 { (b, false) } else { (a, true) },
        (Some(a), None) => (a, true),
        (None, Some(b)) => (b, false),
        (None, None) if wanted.name.is_empty() && role_fits => ((60, MatchKind::Role), false),
        (None, None) => return None,
    };
    let already_there = purpose == Purpose::Click
        && kind != MatchKind::Partial
        && node.role == "tab"
        && node.state.as_deref() == Some("selected");
    points -= if already_there { 12 } else { 0 };
    if hinted {
        let first_choice = wanted.roles[0] == node.role || wanted.roles[0] == EDITABLE[0];
        points += match (role_fits, first_choice) {
            (true, true) => 6,
            (true, false) => 3,
            _ if role_word_in_label && !wanted.role_given => 0,
            _ => -12,
        };
    }
    points += if is_control(node) {
        4
    } else if is_interactive(node) {
        -3
    } else {
        -9
    };
    points += if fits(node, purpose) { 6 } else { -6 };
    points += if front { 9 } else { 0 };
    points -= if node.is_enabled { 0 } else { 14 };
    points += if kind == MatchKind::Role && node.has_focus { 10 } else { 0 };
    Some((points, kind))
}

fn starts_like(wanted: &str, node: &UiNode) -> bool {
    let want = words(wanted);
    !want.is_empty() && words(&clean_label(&node.name)).starts_with(&want)
}

fn mostly_covers(a: &Rect, b: &Rect) -> bool {
    let width = i64::from(a.right.min(b.right)) - i64::from(a.left.max(b.left));
    let height = i64::from(a.bottom.min(b.bottom)) - i64::from(a.top.max(b.top));
    let smaller = a.area().min(b.area());
    width > 0 && height > 0 && smaller > 0 && width * height * 100 >= smaller * 80
}

fn is_labelled_from_outside(node: &UiNode) -> bool {
    matches!(node.role.as_str(), "edit" | "doc" | "combo" | "slider" | "spin" | "chk" | "rad" | "list")
        || node.actions.contains(&UiAction::Toggle)
}

fn takes_label(node: &UiNode, purpose: Purpose) -> bool {
    if !node.is_enabled || node.rect.is_empty() {
        return false;
    }
    if purpose == Purpose::Type {
        return is_editable(node);
    }
    node.name.trim().is_empty() && is_labelled_from_outside(node) && fits(node, purpose)
}

fn label_gap(label: &Rect, control: &UiNode) -> Option<i64> {
    let r = &control.rect;
    let middle = label.center().1;
    let level = middle >= r.top && middle <= r.bottom;
    if level && matches!(control.role.as_str(), "chk" | "rad") && r.right <= label.left + 8 && label.left - r.right <= 40 {
        Some(i64::from((label.left - r.right).max(0)))
    } else if level && r.left >= label.right - 8 && r.left - label.right <= 400 {
        Some(i64::from((r.left - label.right).max(0)))
    } else if r.top >= label.bottom - 6 && r.top - label.bottom <= 48 && (r.left - label.left).abs() <= 80 {
        Some(i64::from((r.top - label.bottom).max(0)) + 200)
    } else {
        None
    }
}

fn control_near(label: &Rect, nodes: &[(UiNode, bool)], purpose: Purpose) -> Option<usize> {
    let reach = if purpose == Purpose::Click { 260 } else { i64::MAX };
    nodes
        .iter()
        .enumerate()
        .filter(|(_, (node, _))| takes_label(node, purpose))
        .filter_map(|(index, (node, _))| label_gap(label, node).map(|gap| (gap, index)))
        .filter(|(gap, _)| *gap < reach)
        .min()
        .map(|(_, index)| index)
}

pub(crate) fn label_of<'a>(control: &UiNode, nodes: impl Iterator<Item = &'a UiNode>) -> Option<String> {
    if !control.name.trim().is_empty() || !is_labelled_from_outside(control) {
        return None;
    }
    nodes
        .filter(|n| n.role == "text" && !n.rect.is_empty())
        .filter(|n| (1..=60).contains(&n.name.trim().chars().count()))
        .filter_map(|n| label_gap(&n.rect, control).map(|gap| (gap, n)))
        .min_by_key(|(gap, _)| *gap)
        .map(|(_, n)| n.name.trim().to_string())
}

fn suggestions(nodes: &[(UiNode, bool)], wanted: &Wanted) -> Vec<usize> {
    let want = words(&wanted.name);
    let mut ranked: Vec<(i32, usize)> = nodes
        .iter()
        .enumerate()
        .filter(|(_, (n, _))| is_control(n) && !n.is_protected && !n.name.trim().is_empty() && !n.rect.is_empty())
        .map(|(index, (node, front))| {
            let shown = words(&node.name);
            let shared = want.iter().filter(|w| shown.contains(w)).count() as i32;
            let close = want.iter().any(|w| w.len() >= 3 && shown.iter().any(|s| s.starts_with(w.as_str()) || w.starts_with(s.as_str()) && s.len() >= 3));
            (shared * 10 + i32::from(close) * 5 + i32::from(*front) * 2, index)
        })
        .collect();
    let any_related = ranked.iter().any(|(points, _)| *points >= 5);
    ranked.retain(|(points, _)| !any_related || *points >= 5);
    ranked.sort_by_key(|(points, index)| (std::cmp::Reverse(*points), *index));
    let mut seen: Vec<String> = Vec::new();
    let mut out = Vec::new();
    for (_, index) in ranked {
        let label = clean_label(&nodes[index].0.name);
        if seen.contains(&label) {
            continue;
        }
        seen.push(label);
        out.push(index);
        if out.len() >= MAX_SUGGESTIONS {
            break;
        }
    }
    out
}

pub fn locate(nodes: &[(UiNode, bool)], wanted: &Wanted, purpose: Purpose) -> Located {
    if wanted.is_empty() {
        return Located::Missing { suggestions: suggestions(nodes, wanted) };
    }
    let mut hits: Vec<(i32, usize, MatchKind)> = nodes
        .iter()
        .enumerate()
        .filter(|(_, (node, _))| !node.rect.is_empty())
        .filter_map(|(index, (node, front))| {
            score(node, *front, wanted, purpose).map(|(points, kind)| (points, index, kind))
        })
        .filter(|(points, _, _)| *points >= MIN_SCORE)
        .collect();
    hits.sort_by_key(|(points, index, _)| (std::cmp::Reverse(*points), *index));
    if purpose != Purpose::Type
        && hits.iter().any(|(_, index, kind)| {
            let node = &nodes[*index].0;
            is_control(node) && (*kind != MatchKind::Partial || starts_like(&wanted.name, node))
        })
    {
        hits.retain(|(_, index, _)| is_control(&nodes[*index].0));
    }

    let answers = |node: &UiNode| if purpose == Purpose::Type { is_editable(node) } else { is_control(node) };
    if hits.first().is_none_or(|(_, index, _)| !answers(&nodes[*index].0))
        && let Some((_, label, _)) = hits.iter().find(|(_, index, _)| !is_interactive(&nodes[*index].0))
        && let Some(index) = control_near(&nodes[*label].0.rect, nodes, purpose)
    {
        return Located::Found { index, kind: MatchKind::NearLabel };
    }

    let Some(&(best, _, _)) = hits.first() else {
        return Located::Missing { suggestions: suggestions(nodes, wanted) };
    };
    let mut distinct: Vec<(usize, MatchKind)> = Vec::new();
    for (points, index, kind) in hits {
        if points < best - TIE_MARGIN {
            break;
        }
        let repeated = distinct.iter().any(|(kept, _)| {
            let (a, b) = (&nodes[*kept], &nodes[index]);
            a.1 == b.1 && mostly_covers(&a.0.rect, &b.0.rect)
        });
        if !repeated {
            distinct.push((index, kind));
        }
    }
    match distinct.as_slice() {
        [(index, kind)] => Located::Found { index: *index, kind: *kind },
        many => Located::Ambiguous { indexes: many.iter().take(MAX_SUGGESTIONS).map(|(index, _)| *index).collect() },
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn node(role: &str, name: &str, left: i32, top: i32) -> UiNode {
        UiNode {
            role: role.into(),
            name: name.into(),
            rect: Rect { left, top, right: left + 60, bottom: top + 20 },
            is_enabled: true,
            actions: match role {
                "btn" | "link" | "menu" => vec![UiAction::Invoke],
                "chk" => vec![UiAction::Toggle],
                "edit" | "doc" => vec![UiAction::Value],
                "item" | "tab" => vec![UiAction::Select],
                "combo" => vec![UiAction::Expand, UiAction::Value],
                _ => vec![],
            },
            ..UiNode::default()
        }
    }

    fn with_id(mut n: UiNode, id: &str) -> UiNode {
        n.automation_id = id.into();
        n
    }

    fn scene(nodes: Vec<UiNode>) -> Vec<(UiNode, bool)> {
        nodes.into_iter().map(|n| (n, false)).collect()
    }

    fn found(nodes: &[(UiNode, bool)], text: &str, purpose: Purpose) -> Option<String> {
        match locate(nodes, &Wanted::new(text, None), purpose) {
            Located::Found { index, .. } => Some(format!("{}:{}", nodes[index].0.role, nodes[index].0.name)),
            _ => None,
        }
    }

    #[test]
    fn labels_are_compared_the_way_people_read_them() {
        for (raw, clean) in [
            ("&File", "file"),
            ("Save &As...", "save as"),
            ("Save As…", "save as"),
            ("Save\tCtrl+S", "save"),
            ("Bold (Ctrl+B)", "bold"),
            ("Keyboard shortcuts (Ctrl+K, Ctrl+S)", "keyboard shortcuts"),
            ("Refresh (F5)", "refresh"),
            ("File name:", "file name"),
            ("  Bluetooth & devices ", "bluetooth & devices"),
            ("\u{201c}Budget\u{201d}", "budget"),
            ("Don\u{2019}t save", "don't save"),
            ("C++", "c++"),
            ("Notes (old)", "notes (old)"),
            ("\u{e72a} Next", "next"),
        ] {
            assert_eq!(clean_label(raw), clean, "{raw:?}");
        }
    }

    #[test]
    fn an_exact_label_wins_over_longer_ones() {
        let nodes = scene(vec![node("menu", "Save As…", 0, 0), node("menu", "Save\tCtrl+S", 0, 30), node("menu", "Save all", 0, 60)]);
        assert_eq!(found(&nodes, "save", Purpose::Click).as_deref(), Some("menu:Save\tCtrl+S"));
        assert_eq!(found(&nodes, "Save as", Purpose::Click).as_deref(), Some("menu:Save As…"));
    }

    #[test]
    fn a_missing_control_never_becomes_a_different_action() {
        let nodes = scene(vec![node("btn", "Don't save", 0, 0), node("btn", "Save as", 80, 0), node("btn", "Cancel", 160, 0)]);
        match locate(&nodes, &Wanted::new("Save", None), Purpose::Click) {
            Located::Missing { suggestions } => assert_eq!(suggestions[..2], [0, 1]),
            other => panic!("{other:?}"),
        }
        let files = scene(vec![node("btn", "Delete file", 0, 0), node("btn", "New folder", 80, 0)]);
        assert_eq!(found(&files, "file", Purpose::Click), None);
        assert_eq!(found(&files, "folder", Purpose::Click), None);
    }

    #[test]
    fn role_words_pick_the_right_kind_of_control() {
        let nodes = scene(vec![node("text", "Save", 0, 0), node("menu", "Save", 0, 40), node("btn", "Save", 200, 0)]);
        assert_eq!(found(&nodes, "Save button", Purpose::Click).as_deref(), Some("btn:Save"));
        assert_eq!(found(&nodes, "the Save menu item", Purpose::Click).as_deref(), Some("menu:Save"));
        let named = scene(vec![node("btn", "Color picker button", 0, 0), node("btn", "Color picker", 100, 0)]);
        assert_eq!(found(&named, "Color picker button", Purpose::Click).as_deref(), Some("btn:Color picker button"));
    }

    #[test]
    fn a_control_beats_its_own_caption() {
        let mut item = node("item", "Bluetooth & devices", 0, 0);
        item.rect = Rect { left: 0, top: 0, right: 300, bottom: 40 };
        let mut caption = node("text", "Bluetooth & devices", 40, 10);
        caption.rect = Rect { left: 40, top: 10, right: 200, bottom: 30 };
        let nodes = scene(vec![caption, item]);
        assert_eq!(found(&nodes, "Bluetooth & devices", Purpose::Click).as_deref(), Some("item:Bluetooth & devices"));
    }

    #[test]
    fn equal_matches_are_reported_not_guessed() {
        let nodes = scene(vec![node("btn", "Edit", 0, 0), node("btn", "Edit", 0, 100)]);
        assert_eq!(locate(&nodes, &Wanted::new("Edit", None), Purpose::Click), Located::Ambiguous { indexes: vec![0, 1] });
    }

    #[test]
    fn an_open_popup_comes_before_the_window_behind_it() {
        let nodes = vec![(node("btn", "Copy", 0, 0), false), (node("menu", "Copy", 300, 300), true)];
        assert_eq!(found(&nodes, "copy", Purpose::Click).as_deref(), Some("menu:Copy"));
    }

    #[test]
    fn calculator_keys_work_by_symbol_digit_or_word() {
        let nodes = scene(vec![
            with_id(node("btn", "Five", 0, 0), "num5Button"),
            with_id(node("btn", "Plus", 80, 0), "plusButton"),
            with_id(node("btn", "Multiply by", 160, 0), "multiplyButton"),
            with_id(node("btn", "Equals", 240, 0), "equalButton"),
        ]);
        for (ask, got) in [("5", "btn:Five"), ("five", "btn:Five"), ("+", "btn:Plus"), ("*", "btn:Multiply by"), ("×", "btn:Multiply by"), ("=", "btn:Equals")] {
            assert_eq!(found(&nodes, ask, Purpose::Click).as_deref(), Some(got), "{ask}");
        }
    }

    #[test]
    fn changing_details_in_a_label_are_ignored() {
        let nodes = scene(vec![node("item", "Inbox (12 unread)", 0, 0), node("item", "Sent", 0, 30), node("btn", "Search settings", 0, 60)]);
        assert_eq!(found(&nodes, "Inbox", Purpose::Click).as_deref(), Some("item:Inbox (12 unread)"));
        assert_eq!(found(&nodes, "settings", Purpose::Click).as_deref(), Some("btn:Search settings"));
    }

    #[test]
    fn typing_goes_to_a_field_not_to_its_label() {
        let mut field = node("edit", "", 100, 0);
        field.rect = Rect { left: 100, top: 0, right: 300, bottom: 20 };
        let nodes = scene(vec![node("text", "First name", 0, 0), field, node("edit", "Notes", 100, 200)]);
        match locate(&nodes, &Wanted::new("first name", None), Purpose::Type) {
            Located::Found { index, kind } => assert_eq!((index, kind), (1, MatchKind::NearLabel)),
            other => panic!("{other:?}"),
        }
        assert_eq!(found(&nodes, "Notes field", Purpose::Type).as_deref(), Some("edit:Notes"));
    }

    #[test]
    fn an_unnamed_control_answers_to_the_label_beside_it() {
        let at = |role: &str, left: i32, top: i32| {
            let mut n = node(role, "", left, top);
            n.rect = Rect { left, top, right: left + 200, bottom: top + 24 };
            n
        };
        let nodes = scene(vec![
            node("text", "Brightness", 0, 0),
            at("slider", 0, 24),
            node("text", "Country", 0, 100),
            at("combo", 100, 98),
            node("btn", "Save", 0, 200),
        ]);
        for (ask, purpose, index) in [
            ("brightness", Purpose::Set, 1),
            ("brightness slider", Purpose::Click, 1),
            ("country", Purpose::Click, 3),
            ("country", Purpose::Select, 3),
        ] {
            assert_eq!(
                locate(&nodes, &Wanted::new(ask, None), purpose),
                Located::Found { index, kind: MatchKind::NearLabel },
                "{ask}"
            );
        }
        let texts: Vec<UiNode> = nodes.iter().map(|(n, _)| n.clone()).collect();
        assert_eq!(label_of(&texts[1], texts.iter()).as_deref(), Some("Brightness"));
        assert_eq!(label_of(&texts[3], texts.iter()).as_deref(), Some("Country"));
        assert_eq!(label_of(&texts[4], texts.iter()), None);
    }

    #[test]
    fn plain_text_far_from_any_field_stays_plain_text() {
        let nodes = scene(vec![node("text", "Welcome home", 0, 0), node("edit", "", 390, 0), node("btn", "Export", 70, 0)]);
        assert_eq!(found(&nodes, "welcome home", Purpose::Click).as_deref(), Some("text:Welcome home"));
    }

    #[test]
    fn a_checkbox_can_have_its_label_after_it() {
        let mut tick = node("chk", "", 0, 0);
        tick.rect = Rect { left: 0, top: 0, right: 18, bottom: 20 };
        let nodes = scene(vec![tick, node("text", "Send reports", 24, 0)]);
        assert!(matches!(
            locate(&nodes, &Wanted::new("send reports", None), Purpose::Toggle),
            Located::Found { index: 0, kind: MatchKind::NearLabel }
        ));
    }

    #[test]
    fn a_kind_of_control_is_enough_when_there_is_only_one() {
        let nodes = scene(vec![node("btn", "OK", 0, 0), node("doc", "Text editor", 0, 40)]);
        for ask in ["text area", "the text box", "editor", "text field"] {
            assert_eq!(found(&nodes, ask, Purpose::Type).as_deref(), Some("doc:Text editor"), "{ask}");
        }
        let mut second = node("edit", "Second", 0, 200);
        second.has_focus = true;
        let two = scene(vec![node("edit", "First", 0, 100), second]);
        assert_eq!(found(&two, "text box", Purpose::Type).as_deref(), Some("edit:Second"));
    }

    #[test]
    fn automation_ids_are_understood() {
        let nodes = scene(vec![with_id(node("btn", "", 0, 0), "SearchButton"), with_id(node("edit", "", 80, 0), "fileNameBox")]);
        assert!(matches!(locate(&nodes, &Wanted::new("search", None), Purpose::Click), Located::Found { index: 0, kind: MatchKind::Id }));
        assert!(matches!(locate(&nodes, &Wanted::new("file name", None), Purpose::Type), Located::Found { index: 1, kind: MatchKind::Id }));
    }

    #[test]
    fn disabled_controls_are_still_found_so_nikki_can_say_so() {
        let mut off = node("btn", "Paste", 0, 0);
        off.is_enabled = false;
        assert_eq!(found(&scene(vec![off]), "Paste", Purpose::Click).as_deref(), Some("btn:Paste"));
    }

    #[test]
    fn suggestions_never_name_protected_fields() {
        let mut secret = node("edit", "Password", 0, 0);
        secret.is_protected = true;
        let nodes = scene(vec![secret, node("btn", "Sign in", 0, 40)]);
        match locate(&nodes, &Wanted::new("username", None), Purpose::Type) {
            Located::Missing { suggestions } => assert_eq!(suggestions, vec![1]),
            other => panic!("{other:?}"),
        }
    }

    #[test]
    fn everyday_wording_finds_the_same_control() {
        let nodes = scene(vec![
            node("btn", "Eraser", 0, 0),
            node("btn", "Colour picker", 80, 0),
            node("btn", "Text", 160, 0),
            node("rad", "Brushes", 240, 0),
            node("btn", "Minimise", 320, 0),
            node("item", "Bluetooth & devices", 0, 40),
            node("item", "B2", 0, 80),
        ]);
        for (ask, got) in [
            ("the eraser", "btn:Eraser"),
            ("eraser tool", "btn:Eraser"),
            ("color picker", "btn:Colour picker"),
            ("the colour picker tool", "btn:Colour picker"),
            ("text tool", "btn:Text"),
            ("brush", "rad:Brushes"),
            ("minimize", "btn:Minimise"),
            ("bluetooth and devices", "item:Bluetooth & devices"),
            ("bluetooth and devices page", "item:Bluetooth & devices"),
            ("cell B2", "item:B2"),
        ] {
            assert_eq!(found(&nodes, ask, Purpose::Click).as_deref(), Some(got), "{ask}");
        }
    }

    #[test]
    fn a_loose_match_must_be_the_kind_that_was_asked_for() {
        let nodes = scene(vec![node("btn", "What's new", 0, 0), node("btn", "Add New Tab", 80, 0)]);
        assert_eq!(found(&nodes, "new tab", Purpose::Click).as_deref(), Some("btn:Add New Tab"));
        let only = scene(vec![node("btn", "What's new", 0, 0)]);
        assert_eq!(found(&only, "new tab", Purpose::Click), None);
        let comments = scene(vec![node("btn", "Add comment", 0, 0)]);
        assert_eq!(found(&comments, "comment", Purpose::Click), None);
    }

    #[test]
    fn counts_and_states_after_a_name_do_not_hide_it() {
        let nodes = scene(vec![
            node("btn", "Wi-Fi, Off", 0, 0),
            node("item", "Notifications: 3 new", 80, 0),
            node("btn", "Save (as copy)", 160, 0),
            node("item", "Source Control Input", 240, 0),
            node("tab", "Source Control - 11 pending changes", 320, 0),
        ]);
        assert_eq!(found(&nodes, "wi-fi", Purpose::Click).as_deref(), Some("btn:Wi-Fi, Off"));
        assert_eq!(found(&nodes, "notifications", Purpose::Click).as_deref(), Some("item:Notifications: 3 new"));
        assert_eq!(found(&nodes, "source control", Purpose::Click).as_deref(), Some("tab:Source Control - 11 pending changes"));
        assert_eq!(found(&nodes, "save", Purpose::Click), None);
    }

    #[test]
    fn plurals_never_turn_a_verb_into_a_place() {
        let nodes = scene(vec![node("item", "Downloads", 0, 0), node("btn", "Settings", 80, 0)]);
        assert_eq!(found(&nodes, "download", Purpose::Click), None);
        assert_eq!(found(&nodes, "setting", Purpose::Click).as_deref(), Some("btn:Settings"));
    }

    #[test]
    fn a_button_named_new_tab_beats_the_tab_already_open() {
        let mut open = node("tab", "New tab", 0, 0);
        open.state = Some("selected".into());
        let nodes = scene(vec![open, node("btn", "New Tab", 80, 0)]);
        assert_eq!(found(&nodes, "new tab", Purpose::Click).as_deref(), Some("btn:New Tab"));
        assert_eq!(found(&nodes, "new tab", Purpose::Select).as_deref(), Some("tab:New tab"));
    }

    #[test]
    fn a_heading_never_hides_the_control_it_describes() {
        let mut title = node("text", "Source Control", 0, 0);
        title.actions = vec![UiAction::Invoke];
        let mut open = node("tab", "Source Control (Ctrl+Shift+G G) - 88 pending changes", 200, 0);
        open.state = Some("selected".into());
        let nodes = scene(vec![title, open]);
        assert_eq!(found(&nodes, "source control", Purpose::Click).as_deref(), Some("tab:Source Control (Ctrl+Shift+G G) - 88 pending changes"));
        let heading = scene(vec![node("text", "Source Control", 0, 0)]);
        assert_eq!(found(&heading, "source control", Purpose::Click).as_deref(), Some("text:Source Control"));
    }

    #[test]
    fn other_scripts_match_too() {
        let nodes = scene(vec![node("btn", "భద్రపరచు", 0, 0), node("btn", "रद्द करें", 80, 0)]);
        assert_eq!(found(&nodes, "భద్రపరచు", Purpose::Click).as_deref(), Some("btn:భద్రపరచు"));
        assert_eq!(found(&nodes, "रद्द करें button", Purpose::Click).as_deref(), Some("btn:रद्द करें"));
    }
}
