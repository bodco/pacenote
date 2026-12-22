//! W15 (parity E5): the Pacenote browser on Windows, the Mac's LiveTips/PacenoteBrowser.swift. A window of its own
//! (`browser`) with a WebView2 in private mode: the session lives only while the window is open, Pacenote never
//! signs in for the person and keeps no password. Only http(s) pages open; a link that asks for a new window opens
//! in this one. Prepare's "Add this page to sources" captures the page shown, by the plan the core makes
//! (`livetips_m0.sheet.browser`: one page, or a LinkedIn profile and the detail pages ticked): load, scroll to the
//! end, open "see more", read the main content, with a 3 to 6 s pause between pages. The core writes the capture
//! (contacts removed) and Prepare adds it as a stored web page source.
use serde_json::{json, Value};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager, WebviewUrl, WebviewWindowBuilder};

pub const LABEL: &str = "browser";
pub static CANCEL: AtomicBool = AtomicBool::new(false);

/// Only an http(s) address with a host opens in the window.
pub fn allowed(u: &tauri::Url) -> bool {
    (u.scheme() == "https" || u.scheme() == "http") && u.host_str().is_some_and(|h| !h.is_empty())
}

pub fn open(app: &AppHandle, url: &str, title: &str) -> Result<(), String> {
    let u: tauri::Url = url.parse().map_err(|_| "bad_address".to_string())?;
    if !allowed(&u) {
        return Err("bad_address".into());
    }
    if let Some(w) = app.get_webview_window(LABEL) {
        w.navigate(u).map_err(|e| e.to_string())?;
        let _ = w.unminimize();
        let _ = w.set_focus();
        return Ok(());
    }
    let h = app.clone();
    WebviewWindowBuilder::new(app, LABEL, WebviewUrl::External(u))
        .title(title)
        .inner_size(1120.0, 800.0)
        .min_inner_size(640.0, 420.0)
        .incognito(true)
        .on_navigation(allowed)
        .on_new_window(move |u, _| {
            if allowed(&u) {
                if let Some(w) = h.get_webview_window(LABEL) {
                    let _ = w.navigate(u);
                }
            }
            tauri::webview::NewWindowResponse::Deny
        })
        .build()
        .map(|_| ())
        .map_err(|e| e.to_string())
}

/// The address the window shows now (None: closed or not a web page).
pub fn current(app: &AppHandle) -> Option<String> {
    let u = app.get_webview_window(LABEL)?.url().ok()?;
    allowed(&u).then(|| u.to_string())
}

/// ExecuteScript's answer is the script's value as JSON: a string comes back quoted.
pub fn script_value(raw: &str) -> Value {
    match serde_json::from_str::<Value>(raw) {
        Ok(Value::String(s)) => serde_json::from_str(&s).unwrap_or(Value::String(s)),
        Ok(v) => v,
        Err(_) => Value::Null,
    }
}

/// Runs `js` in the browser window and returns its value (WebView2 ExecuteScript; Tauri's eval returns nothing).
pub async fn eval(app: &AppHandle, js: &str) -> Result<Value, String> {
    let w = app.get_webview_window(LABEL).ok_or("closed")?;
    let (tx, rx) = std::sync::mpsc::channel::<Result<String, String>>();
    let js = js.to_string();
    w.with_webview(move |pw| {
        #[cfg(windows)]
        {
            use webview2_com::ExecuteScriptCompletedHandler;
            use windows::core::HSTRING;
            let err = tx.clone();
            let run = || -> windows::core::Result<()> {
                let core = unsafe { pw.controller().CoreWebView2()? };
                let h = ExecuteScriptCompletedHandler::create(Box::new(move |e, r| {
                    let _ = tx.send(e.map(|_| r).map_err(|e| e.to_string()));
                    Ok(())
                }));
                unsafe { core.ExecuteScript(&HSTRING::from(js.as_str()), &h) }
            };
            if let Err(e) = run() {
                let _ = err.send(Err(e.to_string()));
            }
        }
        #[cfg(not(windows))]
        {
            let _ = (&pw, &js);
            let _ = tx.send(Err("not on this system".into()));
        }
    })
    .map_err(|e| e.to_string())?;
    let raw = tauri::async_runtime::spawn_blocking(move || rx.recv_timeout(Duration::from_secs(30)).map_err(|_| "timeout".to_string()))
        .await
        .map_err(|e| e.to_string())???;
    Ok(script_value(&raw))
}

const SCROLL_JS: &str = "(function(){var e=document.scrollingElement||document.documentElement;window.scrollBy(0,Math.max(400,window.innerHeight*0.9));return JSON.stringify([e.scrollHeight, Math.ceil(window.scrollY+window.innerHeight)]);})()";

/// Clicks "see more", "show more", "show all" buttons (not links: other pages come only from the plan).
const EXPAND_JS: &str = r#"(function(){var n=0;var rx=/^(\u2026\s*|\.\.\.\s*)?(see more|show more|show all|read more|see all|more)$/i;
document.querySelectorAll('button,[role=button],summary').forEach(function(b){
  var t=((b.innerText||'')+'').trim()||(b.getAttribute('aria-label')||'').trim();
  if(!t||t.length>48)return; var low=t.toLowerCase();
  var ok=rx.test(t)||/^(see|show) (more|all)\b/i.test(t)||/(\u2026|\.\.\.)\s*(see )?more$/i.test(t);
  if(!ok)return; if(low==='more'||low==='show all filters')return;
  if(/connect|follow|message|sign|join|apply|download|subscribe/i.test(t))return;
  if(b.closest('a[href],form,nav,header,[role=dialog]'))return;
  if(b.getAttribute('aria-expanded')==='true')return;
  try{b.click();n++;}catch(e){}
});return String(n);})()"#;

/// The main content, cleaned: no scripts, media, forms, hidden duplicates, mailto/tel links; few attributes.
const EXTRACT_JS: &str = r#"(function(){
  var root=document.querySelector('main')||document.querySelector('[role=main]')||document.body;
  var clone=root.cloneNode(true);
  clone.querySelectorAll('script,style,noscript,template,svg,iframe,canvas,video,audio,img,picture,source,input,textarea,select,.visually-hidden,[hidden],a[href^="mailto:"],a[href^="tel:"]').forEach(function(e){e.remove();});
  var keep={href:1,id:1,role:1,'aria-label':1,'data-view-name':1,datetime:1};
  clone.querySelectorAll('*').forEach(function(e){
    Array.prototype.slice.call(e.attributes).forEach(function(a){
      if(a.name==='class'){var c=a.value.split(/\s+/).filter(function(x){return /^(pv-|artdeco-card|text-body|ad-banner)/.test(x);}).join(' ');
        if(c)e.setAttribute('class',c);else e.removeAttribute('class');}
      else if(!keep[a.name])e.removeAttribute(a.name);
    });
    if(e.hasAttribute('href')){try{e.setAttribute('href',new URL(e.getAttribute('href'),location.href).href);}catch(x){}}
  });
  var signed=!!document.querySelector('.global-nav,#global-nav,[data-test-global-nav]');
  return JSON.stringify({url:location.href,title:document.title,html:'<main>'+clone.innerHTML+'</main>',
    text:(root.innerText||'').replace(/\n{3,}/g,'\n\n'),signedIn:signed});
})()"#;

fn cancelled() -> Result<(), String> {
    if CANCEL.load(Ordering::SeqCst) {
        Err("cancelled".into())
    } else {
        Ok(())
    }
}

async fn sleep_ms(ms: u64) {
    tauri::async_runtime::spawn_blocking(move || std::thread::sleep(Duration::from_millis(ms))).await.ok();
}

async fn wait_loaded(app: &AppHandle) {
    sleep_ms(400).await;
    for _ in 0..300 {
        if cancelled().is_err() {
            return;
        }
        if eval(app, "document.readyState").await.ok().and_then(|v| v.as_str().map(str::to_string)).as_deref() == Some("complete") {
            break;
        }
        sleep_ms(100).await;
    }
    sleep_ms(1200).await; // single-page apps render after load
}

async fn scroll_to_end(app: &AppHandle) {
    let (mut last, mut still) = (-1i64, 0);
    for _ in 0..40 {
        if cancelled().is_err() {
            return;
        }
        let v = eval(app, SCROLL_JS).await.unwrap_or(Value::Null);
        let h = v[0].as_i64().unwrap_or(0);
        let bottom = v[1].as_i64().unwrap_or(0);
        sleep_ms(650).await;
        if bottom >= h - 4 {
            still = if h == last { still + 1 } else { 0 };
            if still >= 2 {
                return;
            }
        }
        last = h;
    }
}

/// A 0..1 value from the clock for the pause between pages (no random crate needed for a human pace).
fn unit() -> f64 {
    let n = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.subsec_nanos()).unwrap_or(0);
    f64::from(n % 1000) / 999.0
}

/// Reads every step of `plan` ({steps: [{url, section}]}) in the window; progress as `pn://browser`.
pub async fn capture(app: &AppHandle, plan: &Value) -> Result<Value, String> {
    CANCEL.store(false, Ordering::SeqCst);
    let steps = plan["steps"].as_array().cloned().unwrap_or_default();
    let total = steps.len();
    let mut parts = vec![];
    let mut signed = false;
    for (i, step) in steps.iter().enumerate() {
        cancelled()?;
        let url = step["url"].as_str().unwrap_or("");
        if i > 0 {
            let secs = (3.0 + 3.0 * unit()).round() as u64;
            for s in (1..=secs).rev() {
                let _ = app.emit("pn://browser", json!({"phase": "pausing", "s": s, "n": i + 1, "total": total}));
                sleep_ms(1000).await;
                cancelled()?;
            }
        }
        let _ = app.emit("pn://browser", json!({"phase": "loading", "n": i + 1, "total": total}));
        let here = current(app).unwrap_or_default();
        if !same(&here, url) {
            let u: tauri::Url = url.parse().map_err(|_| "bad_address".to_string())?;
            if !allowed(&u) {
                return Err("bad_address".into());
            }
            app.get_webview_window(LABEL).ok_or("closed")?.navigate(u).map_err(|e| e.to_string())?;
            wait_loaded(app).await;
        }
        cancelled()?;
        let _ = app.emit("pn://browser", json!({"phase": "scrolling", "n": i + 1, "total": total}));
        scroll_to_end(app).await;
        let _ = app.emit("pn://browser", json!({"phase": "expanding", "n": i + 1, "total": total}));
        for _ in 0..3 {
            let n: i64 = eval(app, EXPAND_JS).await.ok().and_then(|v| v.as_i64().or_else(|| v.as_str().and_then(|s| s.parse().ok()))).unwrap_or(0);
            if n == 0 {
                break;
            }
            sleep_ms(900).await;
            scroll_to_end(app).await;
        }
        cancelled()?;
        let _ = app.emit("pn://browser", json!({"phase": "reading", "n": i + 1, "total": total}));
        let o = eval(app, EXTRACT_JS).await?;
        if !o.is_object() {
            return Err("read".into());
        }
        signed = signed || o["signedIn"].as_bool().unwrap_or(false);
        parts.push(json!({"url": o["url"].as_str().unwrap_or(url), "title": o["title"], "html": o["html"], "text": o["text"], "section": step["section"]}));
        let _ = eval(app, "window.scrollTo(0, 0); ''").await;
    }
    Ok(json!({"start": plan["start"], "kind": plan["kind"], "parts": parts, "signed_in": signed}))
}

/// BrowserModel.same: the same page when host (without www.) and path match.
pub fn same(a: &str, b: &str) -> bool {
    let k = |u: &str| -> Option<String> {
        let p: tauri::Url = u.parse().ok()?;
        let h = p.host_str().unwrap_or("").to_lowercase().replace("www.", "");
        Some((h + p.path()).trim_end_matches('/').to_string())
    };
    matches!((k(a), k(b)), (Some(x), Some(y)) if x == y)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_web_pages_open_and_script_values_are_unquoted() {
        for (u, ok) in [("https://lumenfield.example/a", true), ("http://x.example", true), ("file:///C:/x", false), ("javascript:alert(1)", false), ("tauri://localhost", false)] {
            assert_eq!(u.parse::<tauri::Url>().map(|u| allowed(&u)).unwrap_or(false), ok, "{u}");
        }
        assert_eq!(script_value(r#""complete""#), json!("complete"));
        assert_eq!(script_value(r#""[1200,800]""#), json!([1200, 800]));
        assert_eq!(script_value(r#""{\"url\":\"https://a.example\"}""#)["url"], "https://a.example");
        assert_eq!(script_value("null"), Value::Null);
        assert!(same("https://www.linkedin.com/in/x/", "https://linkedin.com/in/x") && !same("", "https://a.example"));
        assert!(EXTRACT_JS.contains("mailto:") && EXPAND_JS.contains("subscribe"));
        let u = unit();
        assert!((0.0..=1.0).contains(&u));
    }
}
