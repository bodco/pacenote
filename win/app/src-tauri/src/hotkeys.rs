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
            "super" | "meta" | "cmd" | "command" => mods.push("super"),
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
    fn same_actions_as_the_mac() {
        let names: Vec<_> = KEYS.iter().map(|k| k.name).collect();
        assert_eq!(names, ["help", "pause", "mute"]);
        assert_eq!(display_json()["pause"], "Ctrl+Alt+P");
        for k in KEYS {
            assert!(k.js.starts_with("window.LiveTips && LiveTips."));
        }
    }
}
