//! W15 (parity D15): `pacenote://` links on Windows, the Mac's contract (LiveTipsCore/CallLink.swift, StartLink.swift):
//! - `pacenote://call/<id>` opens that call's page; the id is only compared with the known calls, never a path;
//! - `pacenote://start?project=|meeting=[&title=]` opens the call form (never records by itself); any other key, a
//!   repeated key, both or neither target, a control character or a too long value refuses the whole link;
//! - `pacenote://invite/<id>` brings the app forward with a notice (invitations are answered on the Mac for now).
//! The scheme is registered per user (`HKCU\Software\Classes\pacenote`, no admin) and a link reaches the running app
//! through the single-instance plugin.

use std::process::Command;

pub const SCHEME: &str = "pacenote";
const MAX_PROJECT: usize = 200;
const MAX_MEETING: usize = 512;
const MAX_TITLE: usize = 200;
/// A link older than this is dropped (CallLink.pendingMaxAge).
pub const PENDING_MAX_S: u64 = 180;

#[derive(Debug, PartialEq, Clone)]
pub enum Link {
    Call(String),
    Start { project: Option<String>, meeting: Option<String>, title: Option<String> },
    Invite(String),
    /// a pacenote:// link that is none of the above, or a damaged one: a notice, never an action
    Malformed(&'static str),
}

fn pct_decode(s: &str) -> Option<String> {
    // URLComponents (the Mac) keeps "+" as is; only %XX is decoded, a broken one refuses the value
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' {
            if i + 2 >= b.len() {
                return None;
            }
            let h = std::str::from_utf8(&b[i + 1..i + 3]).ok()?;
            out.push(u8::from_str_radix(h, 16).ok()?);
            i += 3;
        } else {
            out.push(b[i]);
            i += 1;
        }
    }
    String::from_utf8(out).ok()
}

fn has_control(s: &str) -> bool {
    s.chars().any(|c| c.is_control())
}

/// The link among the process arguments (Windows passes it as "%1").
pub fn find(args: &[String]) -> Option<String> {
    args.iter().find(|a| a.len() > SCHEME.len() + 3 && a[..SCHEME.len() + 3].eq_ignore_ascii_case("pacenote://")).cloned()
}

pub fn parse(url: &str) -> Option<Link> {
    let u = url.trim();
    if u.len() < SCHEME.len() + 3 || !u[..SCHEME.len() + 3].eq_ignore_ascii_case("pacenote://") {
        return None;
    }
    let rest = &u[SCHEME.len() + 3..];
    if rest.contains('#') || rest.contains('@') {
        return Some(Link::Malformed("damaged"));
    }
    let (hostpath, query) = match rest.split_once('?') {
        Some((a, b)) => (a, Some(b)),
        None => (rest, None),
    };
    let (host, path) = match hostpath.split_once('/') {
        Some((h, p)) => (h.to_ascii_lowercase(), p),
        None => (hostpath.to_ascii_lowercase(), ""),
    };
    if host.contains(':') {
        return Some(Link::Malformed("damaged"));
    }
    match host.as_str() {
        "call" => {
            if query.is_some() || path.is_empty() || path.contains('/') {
                return Some(Link::Malformed("call"));
            }
            match pct_decode(path) {
                Some(id) if !id.is_empty() && !id.contains('/') && !id.contains('\\') && id != "." && id != ".." && !has_control(&id) => Some(Link::Call(id)),
                _ => Some(Link::Malformed("call")),
            }
        }
        "invite" => {
            let id = path.strip_suffix('/').unwrap_or(path);
            let ok = !id.is_empty() && id.len() <= 64 && id.chars().all(|c| c.is_ascii_hexdigit() || c == '-') && query.is_none();
            Some(if ok { Link::Invite(id.to_ascii_lowercase()) } else { Link::Malformed("invite") })
        }
        "start" => Some(parse_start(path, query).unwrap_or(Link::Malformed("start"))),
        _ => Some(Link::Malformed("damaged")),
    }
}

fn parse_start(path: &str, query: Option<&str>) -> Option<Link> {
    if !(path.is_empty() || path == "/") {
        return None;
    }
    let q = query.filter(|q| !q.is_empty())?;
    let (mut project, mut meeting, mut title) = (None, None, None);
    for item in q.split('&') {
        let (k, v) = item.split_once('=')?;
        let k = k.to_ascii_lowercase();
        let v = pct_decode(v)?.trim().to_string();
        if v.is_empty() || has_control(&v) {
            return None;
        }
        let slot = match k.as_str() {
            "project" => &mut project,
            "meeting" => &mut meeting,
            "title" => &mut title,
            _ => return None,
        };
        if slot.is_some() {
            return None;
        }
        *slot = Some(v);
    }
    match (&project, &meeting) {
        (Some(p), None) if p.chars().count() <= MAX_PROJECT && !p.contains('/') && !p.contains('\\') && p != "." && p != ".." => {}
        (None, Some(m)) if m.chars().count() <= MAX_MEETING => {}
        _ => return None,
    }
    if title.as_ref().is_some_and(|t| t.chars().count() > MAX_TITLE) {
        return None;
    }
    Some(Link::Start { project, meeting, title })
}

/// What the main window is told: `{"kind":"call","id"}`, `{"kind":"start","title"}`, or a notice key.
pub fn event(l: &Link) -> serde_json::Value {
    match l {
        Link::Call(id) => serde_json::json!({"kind": "call", "id": id}),
        Link::Start { project, meeting, title } => serde_json::json!({"kind": "start", "project": project, "meeting": meeting, "title": title}),
        Link::Invite(id) => serde_json::json!({"kind": "invite", "id": id}),
        Link::Malformed(what) => serde_json::json!({"kind": "malformed", "what": what}),
    }
}

/// The call key of a call id of the window (`<key>.app.md` -> `<key>`), CallLink.id(ofFile:).
pub fn key_of(id: &str) -> String {
    let n = id.strip_suffix(".md").unwrap_or(id);
    let n = n.strip_suffix(".named").unwrap_or(n);
    n.strip_suffix(".app").unwrap_or(n).to_string()
}

/// The window's call id for a link's call key among the known calls (the newest first in `ids`), None when none.
pub fn resolve<'a>(key: &str, ids: impl IntoIterator<Item = &'a str>) -> Option<String> {
    ids.into_iter().find(|i| key_of(i) == key).map(str::to_string)
}

/// `"<exe>" "%1"`, the open command of the scheme.
pub fn open_command(exe: &str) -> String {
    format!("\"{exe}\" \"%1\"")
}

fn reg(args: &[&str]) -> Result<String, String> {
    let mut c = Command::new("reg.exe");
    c.args(args);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000);
    }
    let o = c.output().map_err(|e| e.to_string())?;
    if o.status.success() {
        Ok(String::from_utf8_lossy(&o.stdout).into_owned())
    } else {
        Err(String::from_utf8_lossy(&o.stderr).trim().to_string())
    }
}

const KEY: &str = r"HKCU\Software\Classes\pacenote";

/// The exe the scheme opens now, if any.
pub fn registered() -> Option<String> {
    let out = reg(&["query", &format!(r"{KEY}\shell\open\command"), "/ve"]).ok()?;
    let line = out.lines().find(|l| l.contains("REG_SZ"))?;
    let v = line.split("REG_SZ").nth(1)?.trim();
    let exe = v.strip_prefix('"')?.split('"').next()?.to_string();
    Some(exe)
}

/// Registers the scheme for this exe when nothing has it or the exe it names is gone; Prod (`claim`) always takes
/// it, so a Dev build installed next to Prod does not keep the links after Prod starts again.
pub fn ensure(exe: &str, product: &str, claim: bool) -> Result<bool, String> {
    let now = registered();
    let stale = now.as_deref().map_or(true, |e| !std::path::Path::new(e).exists());
    if !(claim || stale) || now.as_deref().is_some_and(|e| e.eq_ignore_ascii_case(exe)) {
        return Ok(false);
    }
    reg(&["add", KEY, "/ve", "/t", "REG_SZ", "/d", &format!("URL:{product}"), "/f"])?;
    reg(&["add", KEY, "/v", "URL Protocol", "/t", "REG_SZ", "/d", "", "/f"])?;
    reg(&["add", &format!(r"{KEY}\shell\open\command"), "/ve", "/t", "REG_SZ", "/d", &open_command(exe), "/f"])?;
    Ok(true)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn call_links_take_only_a_plain_id() {
        assert_eq!(parse("pacenote://call/2026-12-04-1000-weekly-sync"), Some(Link::Call("2026-12-04-1000-weekly-sync".into())));
        assert_eq!(parse("PACENOTE://Call/a%20b"), Some(Link::Call("a b".into())));
        for bad in ["pacenote://call/", "pacenote://call/a/b", "pacenote://call/..", "pacenote://call/a%2Fb", "pacenote://call/x?y=1", "pacenote://call/%zz"] {
            assert_eq!(parse(bad), Some(Link::Malformed("call")), "{bad}");
        }
        assert_eq!(parse("https://call/x"), None);
    }

    #[test]
    fn start_links_follow_the_startlink_contract() {
        assert_eq!(
            parse("pacenote://start?project=acme&title=Weekly%20sync"),
            Some(Link::Start { project: Some("acme".into()), meeting: None, title: Some("Weekly sync".into()) })
        );
        assert_eq!(parse("pacenote://start/?meeting=abc123"), Some(Link::Start { project: None, meeting: Some("abc123".into()), title: None }));
        for bad in [
            "pacenote://start",
            "pacenote://start?project=a&meeting=b",
            "pacenote://start?title=x",
            "pacenote://start?project=a&record=1",
            "pacenote://start?project=a&project=b",
            "pacenote://start?project=..",
            "pacenote://start?project=a%2Fb",
            "pacenote://start?project=a%0Ab",
            "pacenote://start/x?project=a",
        ] {
            assert_eq!(parse(bad), Some(Link::Malformed("start")), "{bad}");
        }
        assert_eq!(parse(&format!("pacenote://start?project=a&title={}", "t".repeat(201))), Some(Link::Malformed("start")));
    }

    #[test]
    fn a_call_key_finds_the_newest_call_of_that_key_only() {
        let ids = ["2026-12-04-1000-weekly-sync.app.md", "2026-12-04-1000-weekly-sync-2.app.md"];
        assert_eq!(resolve("2026-12-04-1000-weekly-sync", ids), Some("2026-12-04-1000-weekly-sync.app.md".into()));
        assert_eq!(resolve("2026-12-04-1000-weekly", ids), None);
        assert_eq!(key_of("2026-12-04-1000-x.named.md"), "2026-12-04-1000-x");
    }

    #[test]
    fn invite_and_other_links_never_act() {
        assert_eq!(parse("pacenote://invite/0f8e-AB12/"), Some(Link::Invite("0f8e-ab12".into())));
        assert_eq!(parse("pacenote://invite/x/y"), Some(Link::Malformed("invite")));
        assert_eq!(parse("pacenote://settings"), Some(Link::Malformed("damaged")));
        assert_eq!(parse("pacenote://user@call/x"), Some(Link::Malformed("damaged")));
        assert_eq!(find(&["app.exe".into(), "pacenote://call/x".into()]), Some("pacenote://call/x".into()));
        assert_eq!(find(&["app.exe".into(), "--tray".into()]), None);
        assert_eq!(open_command(r"C:\P\Pacenote.exe"), r#""C:\P\Pacenote.exe" "%1""#);
    }
}
