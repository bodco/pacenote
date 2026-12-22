//! Export of a Meeting Sheet (parity C12): Markdown, PDF, Word, Google Doc and Copy as rich text, as the Mac's
//! SheetExportView. The text is the core's (`python -m livetips_m0.sheet_export`, the Mac's SheetExport); the shell
//! asks where to save (the Windows Save dialog), prints the PDF and hands a Word file to the core's Google Doc upload.
//!
//! PDF: the Mac renders the sheet's HTML with WebKit's createPDF, no print dialog. Windows does the same with the
//! system's Microsoft Edge (the engine WebView2 runs on, on every Windows 10 and 11 PC) in headless mode:
//! `--print-to-pdf` of the HTML file, A4 from the page's own `@page`, no header or footer, a throwaway profile folder.
//! The HTML and the profile live in `<data>\tmp` and are removed after.

use serde_json::{json, Value};
use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};
use tauri::{AppHandle, Manager, State};

pub const FORMATS: &[&str] = &["md", "docx", "pdf", "copy", "gdoc"];

/// The core's arguments for one render (`out` None: the text comes back on stdout).
pub fn render_args(sheet: &str, format: &str, sources: &str, template: &str, blocks: &[String], out: Option<&Path>, sources_title: &str) -> Vec<OsString> {
    let core_fmt = match format {
        "pdf" => "html",
        "gdoc" => "docx",
        f => f,
    };
    let mut a: Vec<OsString> = vec!["render".into(), "--sheet".into(), sheet.into(), "--format".into(), core_fmt.into()];
    a.extend(["--sources".into(), if sources == "inline" { "inline" } else { "footnotes" }.into()]);
    let t = if ["colleague", "pick"].contains(&template) { template } else { "all" };
    a.extend(["--template".into(), t.into()]);
    if t == "pick" {
        let ids: Vec<&str> = blocks.iter().map(|s| s.as_str()).filter(|s| plain_id(s)).collect();
        a.extend(["--blocks".into(), ids.join(",").into()]);
    }
    a.extend(["--sources-title".into(), sources_title.into()]);
    if let Some(o) = out {
        a.extend(["--out".into(), o.as_os_str().to_owned()]);
    }
    a
}

/// A block id as the sheet makes them (`b-overview`, `b-verbatim-aa11`): letters, digits, `-` and `_`.
pub fn plain_id(s: &str) -> bool {
    !s.is_empty() && s.len() <= 80 && s.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
}

/// Where the system's Edge is: the usual install folders (Program Files (x86) on most PCs).
pub fn edge(env: &dyn Fn(&str) -> Option<String>) -> Option<PathBuf> {
    ["ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"]
        .iter()
        .filter_map(|k| env(k))
        .map(|d| PathBuf::from(d).join("Microsoft").join("Edge").join("Application").join("msedge.exe"))
        .find(|p| p.is_file())
}

/// Edge's arguments for one PDF: headless, its own profile folder, no first-run pages, no header or footer.
pub fn pdf_args(html: &Path, pdf: &Path, profile: &Path) -> Vec<OsString> {
    let url = format!("file:///{}", html.display().to_string().replace('\\', "/").replace(' ', "%20").replace('#', "%23"));
    let mut a: Vec<OsString> = ["--headless", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
        "--no-pdf-header-footer", "--run-all-compositor-stages-before-draw"]
        .iter().map(|s| OsString::from(*s)).collect();
    let mut p = OsString::from("--user-data-dir=");
    p.push(profile);
    a.push(p);
    let mut o = OsString::from("--print-to-pdf=");
    o.push(pdf);
    a.push(o);
    a.push(url.into());
    a
}

/// Prints `html` to `pdf` with Edge and waits up to a minute. A PDF that is there and not empty is the proof.
pub fn print_pdf(edge: &Path, html: &Path, pdf: &Path, profile: &Path) -> Result<(), String> {
    let _ = std::fs::remove_file(pdf);
    let mut c = std::process::Command::new(edge);
    c.args(pdf_args(html, pdf, profile)).stdin(std::process::Stdio::null()).stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let mut child = c.spawn().map_err(|e| format!("Edge: {e}"))?;
    let _ = crate::job::adopt(&child);
    // The first msedge.exe may hand the page to a child process and exit before the file is written: wait for the
    // file to be there with the same size twice, while the launcher runs or for 20 s after it ended.
    let start = Instant::now();
    let mut ended: Option<Instant> = None;
    let mut last = 0u64;
    loop {
        if ended.is_none() {
            if let Ok(Some(_)) = child.try_wait() {
                ended = Some(Instant::now());
            }
        }
        let size = std::fs::metadata(pdf).map(|m| m.len()).unwrap_or(0);
        if size > 0 && size == last && ended.is_some() {
            return Ok(());
        }
        last = size;
        if start.elapsed() > Duration::from_secs(60) || ended.is_some_and(|e| e.elapsed() > Duration::from_secs(20)) {
            let _ = child.kill();
            return Err(if size > 0 { "sheet_export_pdf_timeout" } else { "sheet_export_pdf_failed" }.into());
        }
        std::thread::sleep(Duration::from_millis(250));
    }
}

fn tmp_dir(data: &Path) -> Result<PathBuf, String> {
    let d = data.join("tmp").join(format!("sheet-{}-{}", std::process::id(), crate::gcal::now_s()));
    std::fs::create_dir_all(&d).map_err(|e| e.to_string())?;
    Ok(d)
}

/// The core's command for one render: `python -m livetips_m0.sheet_export <args>` (`core_cmd` adds the package).
pub fn export_cmd(python: &Path, root: &Path, data: &Path, args: &[OsString]) -> std::process::Command {
    crate::sheet::core_cmd(python, root, data, "sheet_export", args)
}

fn run(core: &crate::sidecar::Core, data: &Path, args: Vec<OsString>) -> Result<Value, String> {
    let c = export_cmd(&core.python, &core.root, data, &args);
    let v = crate::one_shot(c)?;
    if v["ok"].as_bool() == Some(true) { Ok(v) } else { Err(format!("sheet_export_{}", v["error"].as_str().unwrap_or("failed"))) }
}

/// One export. `req`: {sheet, format: md|docx|pdf|copy|gdoc, sources: footnotes|inline, template: all|colleague|pick,
/// blocks: [ids], title}. Answers {ok, path?, link?, text?, html?, cancelled?}.
#[tauri::command]
pub async fn pn_sheet_export(app: AppHandle, bundled: State<'_, crate::Bundled>, req: Value) -> Result<Value, String> {
    let format = req["format"].as_str().unwrap_or("").to_string();
    if !FORMATS.contains(&format.as_str()) {
        return Err("Unknown format".into());
    }
    let (core, data) = crate::core_and_data(&bundled)?;
    let sheet = req["sheet"].as_str().unwrap_or("").to_string();
    if !crate::sheet::valid_in(&sheet, &crate::project_roots(&data), true) {
        return Err("The sheet is not in a project's calls folder".into());
    }
    let sources = req["sources"].as_str().unwrap_or("footnotes").to_string();
    let template = req["template"].as_str().unwrap_or("all").to_string();
    let blocks: Vec<String> = req["blocks"].as_array().map(|a| a.iter().filter_map(|v| v.as_str().map(String::from)).collect()).unwrap_or_default();
    let title = req["title"].as_str().unwrap_or("Meeting Sheet").to_string();
    let stitle = if crate::ui_lang() == "uk" { "\u{0414}\u{0436}\u{0435}\u{0440}\u{0435}\u{043b}\u{0430}" } else { "Sources" };
    let fmt = format.clone();
    let args = move |out: Option<&Path>| render_args(&sheet, &fmt, &sources, &template, &blocks, out, stitle);
    match format.as_str() {
        "copy" => crate::off_main(move || run(&core, &data, args(None))).await,
        "md" | "docx" | "pdf" => {
            let name = format!("{}.{format}", crate::export_name(&title));
            let Some(path) = crate::save_dialog(app.get_webview_window("main").as_ref(), &name, &format) else {
                return Ok(json!({"ok": true, "cancelled": true}));
            };
            if format != "pdf" {
                return crate::off_main(move || run(&core, &data, args(Some(&path)))).await;
            }
            crate::off_main(move || {
                let edge = edge(&|k| std::env::var(k).ok()).ok_or("sheet_export_no_edge")?;
                let dir = tmp_dir(&data)?;
                let html = dir.join("sheet.html");
                let r = run(&core, &data, args(Some(&html))).and_then(|_| print_pdf(&edge, &html, &path, &dir.join("profile")));
                let _ = std::fs::remove_dir_all(&dir);
                r.map(|_| json!({"ok": true, "path": path}))
            })
            .await
        }
        _ => crate::off_main(move || {
            let dir = tmp_dir(&data)?;
            let docx = dir.join("sheet.docx");
            let r = run(&core, &data, args(Some(&docx))).and_then(|_| crate::drive::google_doc(&core, &data, &docx, &title));
            let _ = std::fs::remove_dir_all(&dir);
            r
        })
        .await,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn render_args_map_formats_and_keep_only_plain_block_ids() {
        let a = render_args("C:\\p\\live\\prep-x.sheet.json", "pdf", "inline", "pick", &["b-overview".into(), "b x;rm".into(), "b-verbatim-aa11".into()], Some(Path::new("C:\\t\\s.html")), "Sources");
        let s: Vec<String> = a.iter().map(|x| x.to_string_lossy().into_owned()).collect();
        assert_eq!(&s[..5], ["render", "--sheet", "C:\\p\\live\\prep-x.sheet.json", "--format", "html"]);
        assert!(s.windows(2).any(|w| w[0] == "--blocks" && w[1] == "b-overview,b-verbatim-aa11"));
        assert!(s.windows(2).any(|w| w[0] == "--sources" && w[1] == "inline"));
        assert!(s.windows(2).any(|w| w[0] == "--out" && w[1] == "C:\\t\\s.html"));
        let g: Vec<String> = render_args("s", "gdoc", "x", "weird", &[], None, "S").iter().map(|x| x.to_string_lossy().into_owned()).collect();
        assert!(g.contains(&"docx".to_string()) && g.contains(&"footnotes".to_string()) && g.contains(&"all".to_string()) && !g.contains(&"--blocks".to_string()));
    }

    #[test]
    fn pdf_args_are_headless_with_their_own_profile() {
        let a: Vec<String> = pdf_args(Path::new("C:\\Users\\Mike Smith\\tmp\\sheet.html"), Path::new("C:\\out\\s.pdf"), Path::new("C:\\tmp\\profile"))
            .iter().map(|x| x.to_string_lossy().into_owned()).collect();
        assert!(a.contains(&"--headless".to_string()) && a.contains(&"--no-pdf-header-footer".to_string()));
        assert!(a.contains(&"--user-data-dir=C:\\tmp\\profile".to_string()) && a.contains(&"--print-to-pdf=C:\\out\\s.pdf".to_string()));
        assert_eq!(a.last().unwrap(), "file:///C:/Users/Mike%20Smith/tmp/sheet.html");
    }

    #[test]
    fn edge_is_found_in_the_install_folders_only() {
        let d = std::env::temp_dir().join(format!("pn-edge-{}", std::process::id()));
        let exe = d.join("Microsoft").join("Edge").join("Application");
        std::fs::create_dir_all(&exe).unwrap();
        std::fs::write(exe.join("msedge.exe"), b"x").unwrap();
        let ds = d.display().to_string();
        assert_eq!(edge(&|k| (k == "ProgramFiles").then(|| ds.clone())), Some(exe.join("msedge.exe")));
        assert_eq!(edge(&|_| None), None);
        let _ = std::fs::remove_dir_all(&d);
        assert!(plain_id("b-verbatim-aa11") && !plain_id("") && !plain_id("a,b") && !plain_id("../x"));
    }

    /// The real Edge prints a real page (run with `cargo test -- --ignored` on a PC with Edge).
    #[test]
    #[ignore]
    fn edge_prints_a_pdf() {
        let e = edge(&|k| std::env::var(k).ok()).expect("Edge");
        let d = std::env::temp_dir().join(format!("pn-pdf-{}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        std::fs::write(d.join("s.html"), "<!DOCTYPE html><html><head><meta charset=utf-8><style>@page{size:A4}</style></head><body><h1>Meeting Sheet: Emily Parker</h1></body></html>").unwrap();
        print_pdf(&e, &d.join("s.html"), &d.join("s.pdf"), &d.join("profile")).unwrap();
        assert!(std::fs::read(d.join("s.pdf")).unwrap().starts_with(b"%PDF"));
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn export_runs_the_core_module_once_prefixed() {
        let c = export_cmd(Path::new("py"), Path::new("C:\\core"), Path::new("C:\\data"), &["render".into()]);
        let a: Vec<String> = c.get_args().map(|x| x.to_string_lossy().into_owned()).collect();
        assert_eq!(&a[..3], ["-m", "livetips_m0.sheet_export", "render"]);
    }
}
