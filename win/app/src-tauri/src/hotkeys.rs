//! Global shortcuts of a call (slice 1, rows B9 and B12), the Windows counterpart of HotKeys.swift. The same three
//! actions and letters as the Mac (HELP NOW, pause, microphone), with Ctrl+Alt in place of Control-Option. They are
//! registered only while a call runs, so the rest of the time no other app loses the combination. A shortcut acts the
//! way the Mac menu does (MenuBar.pushTips): it calls the tips page, which then sends its usual message.

/// One shortcut: the accelerator for the plugin, how the tips page shows it, and the page call it makes.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Key {
    pub name: &'static str,
    pub accel: &'static str,
    pub display: &'static str,
    pub js: &'static str,
}

pub const KEYS: [Key; 3] = [
    Key { name: "help", accel: "Ctrl+Alt+H", display: "Ctrl+Alt+H", js: "window.LiveTips && LiveTips.help()" },
    Key { name: "pause", accel: "Ctrl+Alt+P", display: "Ctrl+Alt+P", js: "window.LiveTips && LiveTips.togglePause()" },
    Key { name: "mute", accel: "Ctrl+Alt+M", display: "Ctrl+Alt+M", js: "window.LiveTips && LiveTips.toggleMute()" },
];

/// W15 (B9): the call's shortcuts as Settings has them (settings.rs; the defaults are KEYS).
#[derive(Debug, Clone, PartialEq)]
pub struct Bound {
    pub name: &'static str,
    /// as the plugin takes it ("Win" is "Super" there)
    pub accel: String,
    /// as Settings and the tips page show it
    pub display: String,
    pub js: &'static str,
}

pub fn bound(st: &serde_json::Value) -> Vec<Bound> {
    KEYS.iter()
        .map(|k| {
            let d = crate::settings::hotkey(st, k.name);
            Bound { name: k.name, accel: crate::settings::accel(&d), display: d, js: k.js }
        })
        .collect()
}

/// The page call for a pressed accelerator among the bound keys.
pub fn js_in(pressed: &str, keys: &[Bound]) -> Option<&'static str> {
    let p = norm(pressed);
    keys.iter().find(|k| norm(&k.accel) == p).map(|k| k.js)
}

/// Two actions on one key would make one of them unreachable: the names of the actions whose key repeats.
pub fn clashes(keys: &[Bound]) -> Vec<&'static str> {
    keys.iter().filter(|k| keys.iter().filter(|o| norm(&o.accel) == norm(&k.accel)).count() > 1).map(|k| k.name).collect()
}

pub fn display_json_of(keys: &[Bound]) -> serde_json::Value {
    let mut m = serde_json::Map::new();
    for k in keys {
        m.insert(k.name.into(), k.display.clone().into());
    }
    serde_json::Value::Object(m)
}

/// The page call for a pressed accelerator (the plugin hands it back as a `Shortcut`; its text form is compared).
pub fn js_for(pressed: &str) -> Option<&'static str> {
    let p = norm(pressed);
    KEYS.iter().find(|k| norm(k.accel) == p).map(|k| k.js)
}

/// Accelerators in one form: lower case, modifiers sorted, "control" as "ctrl", "keyh" as "h".
fn norm(s: &str) -> String {
    let mut mods = vec![];
    let mut key = String::new();
    for part in s.split('+').map(|x| x.trim().to_ascii_lowercase()) {
        match part.as_str() {
            "ctrl" | "control" => mods.push("ctrl"),
            "alt" | "option" => mods.push("alt"),
            "shift" => mods.push("shift"),
            "super" | "meta" | "cmd" | "command" | "win" => mods.push("super"),
            k => key = k.strip_prefix("key").filter(|r| r.len() == 1).unwrap_or(k).to_string(),
        }
    }
    mods.sort();
    mods.dedup();
    format!("{}+{key}", mods.join("+"))
}

/// The keys as the tips page shows them (LT_PREFS.keys, the Mac's `prefs["keys"]`).
pub fn display_json() -> serde_json::Value {
    let mut m = serde_json::Map::new();
    for k in KEYS {
        m.insert(k.name.into(), k.display.into());
    }
    serde_json::Value::Object(m)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_plugins_text_form_finds_the_action() {
        assert_eq!(js_for("Ctrl+Alt+H"), Some(KEYS[0].js));
        assert_eq!(js_for("alt+control+KeyP"), Some(KEYS[1].js));
        assert_eq!(js_for("Control+Alt+KeyM"), Some(KEYS[2].js));
        assert_eq!(js_for("Ctrl+Shift+H"), None);
        assert_eq!(js_for("Ctrl+Alt+K"), None);
    }

    #[test]
    fn settings_can_move_a_shortcut_and_the_page_names_it() {
        let b = bound(&serde_json::json!({"hotkeys": {"help": "Ctrl+Shift+J", "mute": "Win+M"}}));
        assert_eq!(js_in("control+shift+KeyJ", &b), Some(KEYS[0].js));
        assert_eq!(js_in("Ctrl+Alt+H", &b), None, "the old key is free again");
        assert_eq!(js_in("super+KeyM", &b), Some(KEYS[2].js));
        assert_eq!(display_json_of(&b)["help"], "Ctrl+Shift+J");
        assert_eq!(display_json_of(&b)["pause"], "Ctrl+Alt+P");
        assert!(clashes(&b).is_empty());
        let same = bound(&serde_json::json!({"hotkeys": {"help": "Ctrl+Alt+P"}}));
        assert_eq!(clashes(&same), vec!["help", "pause"]);
    }

    #[test]
    fn same_actions_as_the_mac() {
        let names: Vec<_> = KEYS.iter().map(|k| k.name).collect();
        assert_eq!(names, ["help", "pause", "mute"]);
        assert_eq!(display_json()["pause"], "Ctrl+Alt+P");
        for k in KEYS {
            assert!(k.js.starts_with("window.LiveTips && LiveTips."));
        }
    }
}
