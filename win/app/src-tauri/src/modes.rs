//! Sales and presentation calls (W14, slice 7: B17-B20), the Windows side of Sales.swift, Deck.swift, Talk.swift,
//! Rehearsal.swift and SlideSync.swift. The shell only runs the core's one-shots (`livetips_m0.deck`, `talk`,
//! `rehearse`, `answer_cards`, `sales`) and passes their JSON on; the PowerPoint follow is `pnmedia ppt-follow`.
//!
//! A deck read before the call lives in <data>/decks/<id>/ (deck.json, the slide pictures NN.png, and the talk
//! `talk.slides.json` that Start call, Your talk and Rehearse work on); the call takes it as its own at its start
//! (`deck adopt`), as the Mac's adoptPrep does.

use serde_json::{json, Value};
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;

pub const DECK_TYPES: &[&str] = &["pptx", "md", "txt"];

fn one_shot(python: &Path, core: &Path, data: &Path, module: &str) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", module]).current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    c.env("PYTHONDONTWRITEBYTECODE", "1");
    c
}

fn no_key(mut c: Command) -> Command {
    c.env_remove("CLAUDE_API").env_remove("ANTHROPIC_API_KEY");
    c
}

pub fn decks_dir(data: &Path) -> PathBuf {
    data.join("decks")
}

/// The talk of a deck read before the call: <data>/decks/<id>/talk (talk.slides.json next to deck.json).
pub fn talk_base(data: &Path, id: &str) -> Result<PathBuf, String> {
    if id.is_empty() || id.len() > 64 || !id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_') {
        return Err("Unknown deck".into());
    }
    Ok(decks_dir(data).join(id).join("talk"))
}

pub fn deck_read(python: &Path, core: &Path, data: &Path, file: &Path) -> Command {
    let mut c = no_key(one_shot(python, core, data, "livetips_m0.deck"));
    c.arg("read").arg("--file").arg(file).arg("--decks").arg(decks_dir(data));
    c
}

/// The plain talk of a deck: even times over the minutes, the owner lines ("5-9 Mike") and the speakers.
pub fn deck_talk(python: &Path, core: &Path, data: &Path, id: &str, minutes: u32, qa: u32, owners: &[String], speakers: &[String]) -> Result<Command, String> {
    let base = talk_base(data, id)?;
    let deck = base.with_file_name("deck.json");
    let mut c = no_key(one_shot(python, core, data, "livetips_m0.deck"));
    c.arg("talk").arg("--deck").arg(deck).arg("--stem").arg(&base)
        .args(["--minutes", &minutes.clamp(1, 600).to_string(), "--qa", &qa.min(120).to_string()]);
    for o in owners.iter().filter(|o| !o.trim().is_empty()).take(50) {
        c.args(["--owners", o.trim()]);
    }
    for s in speakers.iter().filter(|s| !s.trim().is_empty()).take(20) {
        c.args(["--speaker", s.trim()]);
    }
    Ok(c)
}

pub fn deck_adopt(python: &Path, core: &Path, data: &Path, base: &Path, md: &str) -> Command {
    let mut c = no_key(one_shot(python, core, data, "livetips_m0.deck"));
    c.arg("adopt").arg("--base").arg(base).args(["--md", md]);
    c
}

/// talk show | edit | result | apply on a deck's talk; the last rehearsal lives in <data>/rehearsals.
pub fn talk(python: &Path, core: &Path, data: &Path, id: &str, cmd: &str, extra: &[(&str, String)]) -> Result<Command, String> {
    let base = talk_base(data, id)?;
    if !matches!(cmd, "show" | "edit" | "result" | "apply") {
        return Err("unknown talk command".into());
    }
    let mut c = no_key(one_shot(python, core, data, "livetips_m0.talk"));
    c.arg(cmd).arg("--base").arg(&base);
    if cmd == "show" || cmd == "result" {
        c.arg("--support").arg(data);
    }
    for (k, v) in extra {
        c.arg(k).arg(v);
    }
    Ok(c)
}

/// The rehearsal's hard questions and the score of the written answers (Claude, the key or Claude Code).
pub fn rehearse(python: &Path, core: &Path, data: &Path, id: &str, cmd: &str, lang: &str, answers: Option<&Path>, who: &str, key: Option<&str>) -> Result<Command, String> {
    let base = talk_base(data, id)?;
    let mut c = one_shot(python, core, data, "livetips_m0.rehearse");
    c.arg(if cmd == "score" { "score" } else { "questions" }).arg("--base").arg(&base)
        .args(["--lang", if lang == "uk" { "uk" } else { "en" }]);
    if let Some(a) = answers {
        c.arg("--answers").arg(a);
    }
    if !who.trim().is_empty() {
        c.args(["--who", who.trim()]);
    }
    crate::tips::ai_env(&mut c, key);
    c.env_remove("ANTHROPIC_API_KEY")
        .env("LT_AI_JOB", "prep")
        .env("LT_AI_AUTO", "0")
        .env("LT_AI_STAGE", "rehearsal")
        .env("LT_AI_STATE", data.join("state").join("ai-state.json"));
    Ok(c)
}

/// answer_cards list | save | add (the project's pacenote/answer-cards.md), sales-fix | sales of a call.
pub fn cards(python: &Path, core: &Path, data: &Path, cmd: &str, extra: &[(&str, String)]) -> Result<Command, String> {
    if !matches!(cmd, "list" | "save" | "add" | "sales-fix" | "sales") {
        return Err("unknown cards command".into());
    }
    let mut c = no_key(one_shot(python, core, data, "livetips_m0.answer_cards"));
    c.arg(cmd);
    for (k, v) in extra {
        c.arg(k).arg(v);
    }
    Ok(c)
}

pub fn sales_methods(python: &Path, core: &Path, data: &Path, lang: &str) -> Command {
    let mut c = no_key(one_shot(python, core, data, "livetips_m0.sales"));
    c.args(["--methods", "--lang", if lang == "uk" { "uk" } else { "en" }]);
    c
}

/// The last JSON value a one-shot printed, a list as well as an object (the methods list).
pub fn any_json(stdout: &str) -> Result<Value, String> {
    stdout.lines().rev().find_map(|l| serde_json::from_str::<Value>(l.trim()).ok().filter(|v| v.is_object() || v.is_array()))
        .ok_or_else(|| "no answer from the engine".into())
}

/// The slide pictures of a .pptx through PowerPoint (NN.png into the deck's folder), when PowerPoint is installed.
/// Without PowerPoint the talk works the same, with titles in place of pictures.
pub fn thumbs(data: &Path, file: &Path, dir: &Path) -> bool {
    let exe = crate::rec::pnmedia(data);
    if !exe.exists() || !file.extension().is_some_and(|e| e.eq_ignore_ascii_case("pptx")) {
        return false;
    }
    let mut c = Command::new(exe);
    c.arg("ppt-thumbs").arg("--file").arg(file).arg("--out").arg(dir).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000);
    }
    crate::rec::run_json(c).is_ok()
}

/// `LiveTips.setThumbs({n: data URL})` from a deck.json's folder (SlideSync.pushThumbs), None without pictures.
pub fn thumbs_js(deck_json: &Path) -> Option<String> {
    let d: Value = serde_json::from_slice(&std::fs::read(deck_json).ok()?).ok()?;
    let dir = PathBuf::from(d["dir"].as_str()?);
    let mut map = serde_json::Map::new();
    for s in d["slides"].as_array()? {
        let Some(n) = s["n"].as_u64() else { continue };
        if let Ok(png) = std::fs::read(dir.join(format!("{n:02}.png"))) {
            map.insert(n.to_string(), json!(format!("data:image/png;base64,{}", b64(&png))));
        }
    }
    (!map.is_empty()).then(|| format!("window.LiveTips && LiveTips.setThumbs({})", Value::Object(map)))
}

pub fn b64(d: &[u8]) -> String {
    const A: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut s = String::with_capacity(d.len().div_ceil(3) * 4);
    for c in d.chunks(3) {
        let n = (c[0] as u32) << 16 | (*c.get(1).unwrap_or(&0) as u32) << 8 | *c.get(2).unwrap_or(&0) as u32;
        s.push(A[(n >> 18) as usize & 63] as char);
        s.push(A[(n >> 12) as usize & 63] as char);
        s.push(if c.len() > 1 { A[(n >> 6) as usize & 63] as char } else { '=' });
        s.push(if c.len() > 2 { A[n as usize & 63] as char } else { '=' });
    }
    s
}

/// The show's slide number to the deck's (deck.json `src`: PowerPoint counts the hidden slides, the deck does not).
/// None: a hidden slide, ignored. An empty map keeps the number.
pub fn deck_number(map: &[(u64, u64)], show: u64) -> Option<u64> {
    if map.is_empty() {
        return Some(show);
    }
    map.iter().find(|(src, _)| *src == show).map(|(_, n)| *n)
}

pub fn src_map(deck_json: &Path) -> Vec<(u64, u64)> {
    let Some(d) = std::fs::read(deck_json).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()) else { return vec![] };
    d["slides"].as_array().map(|a| a.iter().filter_map(|s| {
        let n = s["n"].as_u64()?;
        Some((s["src"].as_u64().unwrap_or(n), n))
    }).collect()).unwrap_or_default()
}

/// The PowerPoint follow of a presentation call (SlideSync.pollSlides): `pnmedia ppt-follow` gives the slide shown
/// on every change; the page moves and tells the recorder (inbox `slide = <n>|powerpoint`, sent by the page).
pub struct Follow {
    child: Option<Child>,
    pub stopped: Arc<AtomicBool>,
}

impl Follow {
    pub fn start(data: &Path, deck_json: PathBuf, push: Arc<dyn Fn(String) + Send + Sync>) -> Option<Follow> {
        let exe = crate::rec::pnmedia(data);
        if !exe.exists() {
            return None;
        }
        let mut c = Command::new(exe);
        c.arg("ppt-follow").stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            c.creation_flags(0x0800_0000);
        }
        let mut child = c.spawn().ok()?;
        let _ = crate::job::adopt(&child);
        let out = child.stdout.take()?;
        let stopped = Arc::new(AtomicBool::new(false));
        let st = stopped.clone();
        std::thread::spawn(move || {
            let mut showing = false;
            let mut map = src_map(&deck_json);
            for line in BufReader::new(out).lines() {
                let Ok(l) = line else { break };
                let n = serde_json::from_str::<Value>(&l).ok().and_then(|v| v["n"].as_u64()).unwrap_or(0);
                if st.load(Ordering::SeqCst) {
                    continue;
                }
                if map.is_empty() {
                    map = src_map(&deck_json); // the deck may come during the call
                }
                if n == 0 {
                    if showing {
                        showing = false;
                        push("window.LiveTips && LiveTips.setFollow(null)".into());
                    }
                    continue;
                }
                if let Some(d) = deck_number(&map, n) {
                    showing = true;
                    push(format!("window.LiveTips && LiveTips.setFollow({{app: 'PowerPoint', n: {d}}})"));
                }
            }
        });
        Some(Follow { child: Some(child), stopped })
    }

    pub fn end(&mut self) {
        if let Some(mut c) = self.child.take() {
            drop(c.stdin.take()); // its stdin closes: it ends by itself
            let t = std::time::Instant::now();
            while t.elapsed() < std::time::Duration::from_secs(3) && matches!(c.try_wait(), Ok(None)) {
                std::thread::sleep(std::time::Duration::from_millis(50));
            }
            let _ = c.kill();
            let _ = c.wait();
        }
    }
}

impl Drop for Follow {
    fn drop(&mut self) {
        self.end();
    }
}

/// The Windows open-file dialog for a deck (.pptx, .md, .txt), on the calling thread. None when cancelled.
#[cfg(windows)]
pub fn pick_deck(title: &str) -> Option<PathBuf> {
    use windows_sys::Win32::UI::Controls::Dialogs::{GetOpenFileNameW, OFN_EXPLORER, OFN_FILEMUSTEXIST, OFN_NOCHANGEDIR, OFN_PATHMUSTEXIST, OPENFILENAMEW};
    let w = |s: &str| s.encode_utf16().collect::<Vec<u16>>();
    let mut filter = w("Presentations (*.pptx, *.md, *.txt)");
    filter.push(0);
    filter.extend(w("*.pptx;*.md;*.txt"));
    filter.extend([0, 0]);
    let mut t = w(title);
    t.push(0);
    let mut buf = vec![0u16; 4096];
    let mut o: OPENFILENAMEW = unsafe { std::mem::zeroed() };
    o.lStructSize = std::mem::size_of::<OPENFILENAMEW>() as u32;
    o.lpstrFilter = filter.as_ptr();
    o.lpstrFile = buf.as_mut_ptr();
    o.nMaxFile = buf.len() as u32;
    o.lpstrTitle = t.as_ptr();
    o.Flags = OFN_EXPLORER | OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR;
    if unsafe { GetOpenFileNameW(&mut o) } == 0 {
        return None;
    }
    let len = buf.iter().position(|c| *c == 0).unwrap_or(0);
    Some(PathBuf::from(String::from_utf16_lossy(&buf[..len])))
}

#[cfg(not(windows))]
pub fn pick_deck(_title: &str) -> Option<PathBuf> {
    None
}

/// Minutes left of the planned call, for a deck attached during the call (SlideSync.minutesLeft): at least 5.
pub fn minutes_left(planned: Option<u64>, elapsed_s: u64) -> u32 {
    let p = planned.unwrap_or(25);
    (p.saturating_sub(elapsed_s / 60)).max(5) as u32
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(c: &Command) -> Vec<String> {
        c.get_args().map(|a| a.to_string_lossy().into_owned()).collect()
    }

    #[test]
    fn a_deck_id_never_leaves_the_decks_folder() {
        let d = Path::new("C:/data");
        assert_eq!(talk_base(d, "a1b2").unwrap(), Path::new("C:/data/decks/a1b2/talk"));
        assert!(talk_base(d, "../x").is_err());
        assert!(talk_base(d, "").is_err());
        assert!(talk_base(d, "a/b").is_err());
    }

    #[test]
    fn the_core_gets_the_mac_arguments() {
        let (py, core, data) = (Path::new("py"), Path::new("C:/core"), Path::new("C:/data"));
        let c = deck_talk(py, core, data, "abc", 20, 5, &["5-9 Mike".into(), " ".into()], &["Mike".into()]).unwrap();
        let a = args(&c);
        assert_eq!(&a[..3], ["-m", "livetips_m0.deck", "talk"]);
        assert!(a.windows(2).any(|w| w == ["--owners", "5-9 Mike"]) && a.windows(2).any(|w| w == ["--speaker", "Mike"]));
        assert_eq!(a.iter().filter(|x| *x == "--owners").count(), 1);
        let t = talk(py, core, data, "abc", "edit", &[("--n", "3".into()), ("--set", "{\"sec\":90}".into())]).unwrap();
        assert!(args(&t).contains(&"--set".to_string()) && !args(&t).contains(&"--support".to_string()));
        assert!(talk(py, core, data, "abc", "rm", &[]).is_err());
        assert!(cards(py, core, data, "drop", &[]).is_err());
        let r = rehearse(py, core, data, "abc", "questions", "uk", None, "Emily", None).unwrap();
        let e: Vec<_> = r.get_envs().map(|(k, v)| (k.to_string_lossy().into_owned(), v.map(|v| v.to_string_lossy().into_owned()))).collect();
        assert!(e.contains(&("LT_AI_ROUTE".into(), Some("code".into()))));
        assert!(args(&r).windows(2).any(|w| w == ["--lang", "uk"]));
    }

    #[test]
    fn hidden_slides_are_left_out_of_the_follow() {
        let map = vec![(1, 1), (3, 2), (4, 3)]; // slide 2 of the file is hidden
        assert_eq!(deck_number(&map, 3), Some(2));
        assert_eq!(deck_number(&map, 2), None);
        assert_eq!(deck_number(&[], 7), Some(7));
        assert_eq!(minutes_left(Some(30), 600), 20);
        assert_eq!(minutes_left(None, 3600), 5);
    }

    #[test]
    fn thumbs_and_maps_come_from_deck_json() {
        let d = std::env::temp_dir().join(format!("pn-modes-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        std::fs::write(d.join("01.png"), [137u8, 80, 78, 71]).unwrap();
        let dj = d.join("deck.json");
        std::fs::write(&dj, json!({"dir": d.display().to_string(), "slides": [{"n": 1, "src": 1}, {"n": 2, "src": 3}]}).to_string()).unwrap();
        let js = thumbs_js(&dj).unwrap();
        assert!(js.contains("\"1\":\"data:image/png;base64,iVBORw==\"") && !js.contains("\"2\""));
        assert_eq!(src_map(&dj), [(1, 1), (3, 2)]);
        assert_eq!(any_json("noise\n[{\"id\":\"bant\"}]\n").unwrap()[0]["id"], "bant");
        assert!(any_json("Traceback").is_err());
        let _ = std::fs::remove_dir_all(&d);
    }
}
