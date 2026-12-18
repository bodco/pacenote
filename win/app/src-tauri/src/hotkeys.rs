//! Global shortcuts of a call (slice 1, rows B9 and B12), the Windows counterpart of HotKeys.swift. The same three
//! actions as the Mac (HELP NOW, pause, microphone), by default with Ctrl+Alt in place of Control-Option. They are
//! registered only while a call runs, so the rest of the time no other app loses the combination. A shortcut acts the
//! way the Mac menu does (MenuBar.pushTips): it calls the tips page, which then sends its usual message.
//!
//! The person can change them in Settings (B9): they are kept in `<data>\state\shortcuts.json`, checked (a modifier
//! and one key, no two actions on one combination, not held by another app) and registered again during a call.

use serde::Serialize;
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::str::FromStr;
use tauri_plugin_global_shortcut::{Modifiers, Shortcut};

/// One action: its name (the page's `LT_PREFS.keys` name), the default accelerator and the page call it makes.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Key {
    pub name: &'static str,
    pub accel: &'static str,
    pub js: &'static str,
}

pub const KEYS: [Key; 3] = [
    Key { name: "help", accel: "Ctrl+Alt+H", js: "window.LiveTips && LiveTips.help()" },
    Key { name: "pause", accel: "Ctrl+Alt+P", js: "window.LiveTips && LiveTips.togglePause()" },
    Key { name: "mute", accel: "Ctrl+Alt+M", js: "window.LiveTips && LiveTips.toggleMute()" },
];

/// The person's shortcuts, in the order of KEYS, each in the display form ("Ctrl+Alt+H").
#[derive(Debug, Clone, PartialEq)]
pub struct Keys(pub [String; 3]);

impl Default for Keys {
    fn default() -> Self {
        Keys(KEYS.map(|k| k.accel.to_string()))
    }
}

/// Why a shortcut was refused; the window shows it in the person's language by `code`.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Refusal {
    pub code: &'static str,
    /// The other action that has this combination already (code "same").
    pub other: Option<&'static str>,
}

impl Refusal {
    fn new(code: &'static str) -> Self {
        Refusal { code, other: None }
    }
}

/// One row of Settings: the action, its shortcut and its default.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Row {
    pub name: &'static str,
    pub accel: String,
    pub default: &'static str,
}

impl Keys {
    pub fn get(&self, name: &str) -> Option<&str> {
        KEYS.iter().position(|k| k.name == name).map(|i| self.0[i].as_str())
    }

    pub fn rows(&self) -> Vec<Row> {
        KEYS.iter().zip(&self.0).map(|(k, a)| Row { name: k.name, accel: a.clone(), default: k.accel }).collect()
    }

    /// The same keys with `name` on `accel` (in the display form), or why not.
    pub fn with(&self, name: &str, accel: &str) -> Result<Keys, Refusal> {
        let i = KEYS.iter().position(|k| k.name == name).ok_or(Refusal::new("unknown"))?;
        let accel = canonical(accel)?;
        let id = parse(&accel).map(|s| s.id()).map_err(|_| Refusal::new("invalid"))?;
        for (j, other) in self.0.iter().enumerate() {
            if j != i && parse(other).map(|s| s.id()).ok() == Some(id) {
                return Err(Refusal { code: "same", other: Some(KEYS[j].name) });
            }
        }
        let mut next = self.clone();
        next.0[i] = accel;
        Ok(next)
    }

    /// The page call for a pressed shortcut (the plugin hands it back as a `Shortcut`).
    pub fn js_for(&self, pressed: &Shortcut) -> Option<&'static str> {
        let id = pressed.id();
        self.0.iter().position(|a| parse(a).map(|s| s.id()).ok() == Some(id)).map(|i| KEYS[i].js)
    }

    /// The keys as the tips page shows them (LT_PREFS.keys, the Mac's `prefs["keys"]`, and LiveTips.setKeys).
    pub fn display_json(&self) -> Value {
        let mut m = serde_json::Map::new();
        for (k, a) in KEYS.iter().zip(&self.0) {
            m.insert(k.name.into(), a.clone().into());
        }
        Value::Object(m)
    }
}

/// A shortcut in the display form: modifiers as Ctrl, Alt, Shift, Win in this order, then the key ("H", "5", "F7").
/// It needs Ctrl, Alt or Win (Shift alone would take a letter from every text field) and exactly one other key.
pub fn canonical(s: &str) -> Result<String, Refusal> {
    let parsed = parse(s.trim()).map_err(|_| Refusal::new("invalid"))?;
    if !parsed.mods.intersects(Modifiers::CONTROL | Modifiers::ALT | Modifiers::SUPER) {
        return Err(Refusal::new("modifier"));
    }
    let mut out = vec![];
    for (m, n) in [(Modifiers::CONTROL, "Ctrl"), (Modifiers::ALT, "Alt"), (Modifiers::SHIFT, "Shift"), (Modifiers::SUPER, "Win")] {
        if parsed.mods.contains(m) {
            out.push(n.to_string());
        }
    }
    let code = parsed.key.to_string();
    let key = code
        .strip_prefix("Key")
        .or_else(|| code.strip_prefix("Digit"))
        .filter(|r| r.len() == 1)
        .map(str::to_string)
        .unwrap_or(code.clone());
    out.push(key);
    let display = out.join("+");
    // The display form must read back as the same combination.
    let back = parse(&display).map_err(|_| Refusal::new("invalid"))?;
    if back.id() != parsed.id() {
        return Err(Refusal::new("invalid"));
    }
    Ok(display)
}

/// The accelerator for the plugin (it knows Win as Super).
pub fn plugin_accel(display: &str) -> String {
    display.split('+').map(|p| if p.trim().eq_ignore_ascii_case("win") { "Super" } else { p }).collect::<Vec<_>>().join("+")
}

/// A shortcut in the display form (or the plugin's) as the plugin's type.
pub fn parse(display: &str) -> Result<Shortcut, String> {
    Shortcut::from_str(&plugin_accel(display)).map_err(|e| e.to_string())
}

pub fn file(data: &Path) -> PathBuf {
    data.join("state").join("shortcuts.json")
}

/// The saved shortcuts; a missing file, an unknown action or a bad or doubled combination keeps the default.
pub fn load(data: &Path) -> Keys {
    let saved: Value = fs::read(file(data)).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    let mut keys = Keys::default();
    for k in KEYS {
        if let Some(a) = saved.get(k.name).and_then(|v| v.as_str()) {
            if let Ok(next) = keys.with(k.name, a) {
                keys = next;
            }
        }
    }
    keys
}

pub fn save(data: &Path, keys: &Keys) -> Result<(), String> {
    let p = file(data);
    if let Some(d) = p.parent() {
        fs::create_dir_all(d).map_err(|e| e.to_string())?;
    }
    let body = serde_json::to_vec_pretty(&keys.display_json()).map_err(|e| e.to_string())?;
    fs::write(&p, body).map_err(|e| format!("{}: {e}", p.display()))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sc(s: &str) -> Shortcut {
        Shortcut::from_str(s).unwrap()
    }

    #[test]
    fn the_plugins_text_form_finds_the_action() {
        let k = Keys::default();
        assert_eq!(k.js_for(&sc("Ctrl+Alt+H")), Some(KEYS[0].js));
        assert_eq!(k.js_for(&sc("alt+control+KeyP")), Some(KEYS[1].js));
        assert_eq!(k.js_for(&sc(&sc("Control+Alt+KeyM").into_string())), Some(KEYS[2].js));
        assert_eq!(k.js_for(&sc("Ctrl+Shift+H")), None);
        assert_eq!(k.js_for(&sc("Ctrl+Alt+K")), None);
    }

    #[test]
    fn same_actions_as_the_mac() {
        let names: Vec<_> = KEYS.iter().map(|k| k.name).collect();
        assert_eq!(names, ["help", "pause", "mute"]);
        assert_eq!(Keys::default().display_json()["pause"], "Ctrl+Alt+P");
        for k in KEYS {
            assert!(k.js.starts_with("window.LiveTips && LiveTips."));
            assert_eq!(canonical(k.accel).as_deref(), Ok(k.accel));
        }
    }

    #[test]
    fn a_shortcut_needs_a_modifier_and_one_key() {
        assert_eq!(canonical("alt+control+KeyJ").as_deref(), Ok("Ctrl+Alt+J"));
        assert_eq!(canonical("Shift+Ctrl+Digit5").as_deref(), Ok("Ctrl+Shift+5"));
        assert_eq!(canonical("Super+Alt+F7").as_deref(), Ok("Alt+Win+F7"));
        assert_eq!(canonical("Ctrl+ArrowUp").as_deref(), Ok("Ctrl+ArrowUp"));
        assert_eq!(canonical("H"), Err(Refusal::new("modifier")));
        assert_eq!(canonical("Shift+H"), Err(Refusal::new("modifier")));
        assert_eq!(canonical("Ctrl+Alt"), Err(Refusal::new("invalid")));
        assert_eq!(canonical("Ctrl+H+J"), Err(Refusal::new("invalid")));
        assert_eq!(canonical(""), Err(Refusal::new("invalid")));
        assert_eq!(plugin_accel("Alt+Win+F7"), "Alt+Super+F7");
        assert!(Shortcut::from_str(&plugin_accel("Alt+Win+F7")).is_ok());
    }

    #[test]
    fn two_actions_never_share_a_combination() {
        let k = Keys::default();
        assert_eq!(k.with("pause", "alt+ctrl+h"), Err(Refusal { code: "same", other: Some("help") }));
        assert_eq!(k.with("help", "Ctrl+Alt+H").map(|k| k.0[0].clone()).as_deref(), Ok("Ctrl+Alt+H"), "its own key again is fine");
        assert_eq!(k.with("record", "Ctrl+Alt+R"), Err(Refusal::new("unknown")));
        let n = k.with("help", "Ctrl+Shift+F9").unwrap();
        assert_eq!(n.get("help"), Some("Ctrl+Shift+F9"));
        assert_eq!(n.js_for(&sc("shift+control+F9")), Some(KEYS[0].js));
        assert_eq!(n.js_for(&sc("Ctrl+Alt+H")), None, "the old combination is free again");
        assert_eq!(n.rows()[0], Row { name: "help", accel: "Ctrl+Shift+F9".into(), default: "Ctrl+Alt+H" });
    }

    #[test]
    fn saved_in_the_lines_folder_and_read_back() {
        let d = std::env::temp_dir().join(format!("pn-keys-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        assert_eq!(load(&d), Keys::default(), "no file: the defaults");
        let k = Keys::default().with("mute", "Ctrl+Alt+F8").unwrap();
        save(&d, &k).unwrap();
        assert_eq!(load(&d), k);
        assert!(file(&d).ends_with("state/shortcuts.json") || file(&d).ends_with(r"state\shortcuts.json"));
        // a file changed by hand: a bad entry and a doubled one keep their defaults
        fs::write(file(&d), r#"{"help": "Ctrl+Alt+P", "pause": "nonsense", "mute": "Alt+Win+K", "x": "Ctrl+Q"}"#).unwrap();
        assert_eq!(load(&d), Keys(["Ctrl+Alt+H".into(), "Ctrl+Alt+P".into(), "Alt+Win+K".into()]));
        fs::write(file(&d), "not json").unwrap();
        assert_eq!(load(&d), Keys::default());
        let _ = fs::remove_dir_all(&d);
    }
}
