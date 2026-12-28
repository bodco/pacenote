//! The build line (Prod or Dev), baked in from line.gen.json (scripts/line-config.mjs). Every value that differs
//! between the lines comes from here, so the rest of the shell never names a line.

use serde::{Deserialize, Serialize};
use std::path::PathBuf;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct Line {
    pub line: String,
    pub variant: String,
    pub identifier: String,
    pub product_name: String,
    pub data_folder: String,
    pub credential_target: String,
    pub api: String,
    pub console: String,
    /// G7: the variant's Worker for the weekly schema 1 batch when the server is down; empty: the server only.
    #[serde(default)]
    pub telemetry: String,
    pub updates: String,
    pub support: String,
    /// W15 (E8, PB-278): the variant's label on Home ("Dev"), empty for Prod.
    #[serde(default)]
    pub badge: String,
    /// W4 step 8: the updater's public key; empty when this build does not update itself.
    #[serde(default)]
    pub updater_pubkey: String,
    /// W12 (slice 5): kid -> raw Ed25519 public key of the variant's signed entitlements (app/variants > entitlementKeys).
    #[serde(default)]
    pub entitlement_keys: std::collections::BTreeMap<String, String>,
    /// PB-449: the style a fresh install opens in (app/variants > defaultStyle: Daybook for Dev, Broadsheet for Prod).
    #[serde(default = "broadsheet")]
    pub default_style: String,
}

fn broadsheet() -> String {
    "broadsheet".into()
}

const BAKED: &str = include_str!("../line.gen.json");

pub fn current() -> Line {
    serde_json::from_str(BAKED).expect("line.gen.json is written by scripts/line-config.mjs")
}

/// The support folder of this line (LT_SUPPORT_DIR for the core): `%APPDATA%\<dataFolder>`, or the folder the data
/// was moved to (H10, `datafolder::resolve` over its `location.json`). Two lines, two folders.
pub fn data_dir(line: &Line, appdata: Option<PathBuf>) -> Result<PathBuf, String> {
    Ok(crate::datafolder::resolve(&default_dir(line, appdata)?))
}

/// `%APPDATA%\<dataFolder>`: where the data is unless it was moved, and where `location.json` is kept.
pub fn default_dir(line: &Line, appdata: Option<PathBuf>) -> Result<PathBuf, String> {
    let base = appdata.ok_or("APPDATA is not set")?;
    if line.data_folder.is_empty() || line.data_folder.contains(['\\', '/', ':']) {
        return Err(format!("bad data folder: {:?}", line.data_folder));
    }
    Ok(base.join(&line.data_folder))
}

pub fn appdata() -> Option<PathBuf> {
    std::env::var_os("APPDATA").map(PathBuf::from)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn line(folder: &str) -> Line {
        Line {
            line: "dev".into(),
            variant: "volya".into(),
            identifier: "io.github.bodco.pacenote.dev".into(),
            product_name: "Pacenote Dev".into(),
            data_folder: folder.into(),
            credential_target: "Pacenote Dev".into(),
            api: String::new(),
            console: String::new(),
            telemetry: String::new(),
            updates: String::new(),
            support: String::new(),
            badge: "Dev".into(),
            updater_pubkey: String::new(),
            entitlement_keys: Default::default(),
            default_style: "daybook".into(),
        }
    }

    #[test]
    fn an_older_baked_line_without_a_default_style_is_broadsheet() {
        let mut v = serde_json::to_value(line("LiveTips-dev")).unwrap();
        assert_eq!(v["defaultStyle"], "daybook");
        v.as_object_mut().unwrap().remove("defaultStyle");
        let l: Line = serde_json::from_value(v).unwrap();
        assert_eq!(l.default_style, "broadsheet");
    }

    #[test]
    fn the_baked_line_parses_and_names_its_own_folder() {
        let l = current();
        assert!(!l.identifier.is_empty() && !l.data_folder.is_empty());
        assert!(l.line == "prod" || l.line == "dev");
    }

    #[test]
    fn data_dir_is_under_appdata() {
        let d = data_dir(&line("LiveTips-dev"), Some(PathBuf::from(r"C:\Users\Mike\AppData\Roaming"))).unwrap();
        assert_eq!(d, PathBuf::from(r"C:\Users\Mike\AppData\Roaming\LiveTips-dev"));
    }

    #[test]
    fn data_dir_follows_the_moved_folder() {
        let base = std::env::temp_dir().join(format!("pn-h10-line-{}", std::process::id()));
        let moved = base.join("Moved");
        std::fs::create_dir_all(base.join("LiveTips-dev")).unwrap();
        std::fs::create_dir_all(&moved).unwrap();
        std::fs::write(base.join("LiveTips-dev").join("location.json"), serde_json::json!({"root": moved.display().to_string()}).to_string()).unwrap();
        assert_eq!(data_dir(&line("LiveTips-dev"), Some(base.clone())).unwrap(), moved);
        assert_eq!(default_dir(&line("LiveTips-dev"), Some(base.clone())).unwrap(), base.join("LiveTips-dev"));
        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn data_dir_refuses_a_path_or_no_appdata() {
        assert!(data_dir(&line(r"..\x"), Some(PathBuf::from("C:\\"))).is_err());
        assert!(data_dir(&line(""), Some(PathBuf::from("C:\\"))).is_err());
        assert!(data_dir(&line("LiveTips"), None).is_err());
    }
}
