//! The AI side of the shell (parity B2, B3, F6, F7, F9): the OpenAI and Gemini keys in Credential Manager
//! (`<credentialTarget>/openai_api`, `<credentialTarget>/gemini_api`, next to the Claude key's `claude_api`), the
//! core's `livetips_m0.ai_setup` (routes per job, what is connected, health, model lists, Check now) and its plan in
//! `<data>/state/ai-plan.json`, which every AI child gets through `tips::ai_env`: the job's route, the switch, the chain
//! and the models. The keys go into a child's environment only, never into an argument, a file or a log.

use serde_json::Value;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

/// The providers with a key of their own besides Claude: (id, credential suffix, the child's variable).
pub const PROVIDERS: [(&str, &str, &str); 2] = [("openai", "openai_api", "OPENAI_API_KEY"), ("gemini", "gemini_api", "GEMINI_API_KEY")];

pub fn target(identifier: &str, provider: &str) -> Option<String> {
    PROVIDERS.iter().find(|p| p.0 == provider).map(|p| format!("{identifier}/{}", p.1))
}

/// An OpenAI or Gemini key as people paste it: trimmed, one line, the provider's form. The message names no part of it.
pub fn clean_key(provider: &str, raw: &str) -> Result<String, String> {
    let k: String = raw.trim().trim_matches('"').trim().to_string();
    if k.is_empty() {
        return Err("Paste the key".into());
    }
    let shaped = match provider {
        "openai" => k.starts_with("sk-") && k.len() >= 20,
        "gemini" => k.starts_with("AIza") && k.len() >= 30,
        _ => false,
    };
    if k.chars().any(|c| c.is_whitespace() || c.is_control()) || !shaped {
        return Err(if provider == "gemini" { "This does not look like a Gemini API key (it starts with AIza)" } else { "This does not look like an OpenAI API key (it starts with sk-)" }.into());
    }
    Ok(k)
}

/// The OpenAI and Gemini keys saved for this line, as (variable, value), for a child's environment.
pub fn provider_keys(identifier: &str) -> Vec<(&'static str, String)> {
    let mut out = vec![];
    #[cfg(windows)]
    for (id, _, var) in PROVIDERS {
        if let Some(t) = target(identifier, id) {
            if let Ok(Some(k)) = crate::secret::get(&t) {
                out.push((var, k));
            }
        }
    }
    #[cfg(not(windows))]
    let _ = identifier;
    out
}

pub fn plan_path(data: &Path) -> PathBuf {
    data.join("state").join("ai-plan.json")
}

/// The plan the core wrote, if any.
pub fn read_plan(data: &Path) -> Option<Value> {
    serde_json::from_slice(&std::fs::read(plan_path(data)).ok()?).ok()
}

/// What a child of `job` gets from the plan: the job's own entry, else the after-the-call one (the Mac's
/// AIRoutes.route: every job but prep and tips follows after the call). Only LT_ names, only strings.
pub fn job_env(plan: &Value, job: &str) -> Vec<(String, String)> {
    let jobs = &plan["jobs"];
    let e = if jobs.get(job).is_some() { &jobs[job] } else { &jobs["after"] };
    let mut out: Vec<(String, String)> = e.as_object().map(|o| o.iter()
        .filter(|(k, v)| k.starts_with("LT_") && v.is_string())
        .map(|(k, v)| (k.clone(), v.as_str().unwrap_or("").to_string())).collect()).unwrap_or_default();
    for (var, id) in [("LT_CLAUDE_CLI", "code"), ("LT_CODEX_CLI", "codex")] {
        if let Some(p) = plan["clis"][id].as_str().filter(|p| !p.is_empty()) {
            out.push((var.into(), p.into()));
        }
    }
    out
}

/// The route of `job` in the plan when it can run on this machine now (its key saved, its tool found), else the
/// W12 default (`tips::ai_route`: the Claude key, else Claude Code). A plan from before a key was removed never sends a
/// job to an AI that is not there.
pub fn route_for(plan: Option<&Value>, job: &str, key: Option<&str>, keys: &[(&str, String)]) -> String {
    let fallback = crate::tips::ai_route(key).to_string();
    let Some(plan) = plan else { return fallback };
    let env = job_env(plan, job);
    let Some(r) = env.iter().find(|(k, _)| k == "LT_AI_ROUTE").map(|(_, v)| v.clone()) else { return fallback };
    let has = |var: &str| keys.iter().any(|(k, v)| *k == var && !v.is_empty());
    let cli = |id: &str| plan["clis"][id].as_str().is_some_and(|p| !p.is_empty());
    let ok = match r.as_str() {
        "api" => key.is_some_and(|k| !k.is_empty()),
        "openai" => has("OPENAI_API_KEY"),
        "gemini" => has("GEMINI_API_KEY"),
        "code" => cli("code"),
        "codex" => cli("codex"),
        "local" => job != "tips",
        _ => false,
    };
    if ok { r } else { fallback }
}

/// The plan on a child of `job`: its LT_ entries (route, switch, chain, models, CLIs), the route checked by
/// `route_for`, the Claude key whenever there is one (the chain may step to it), the OpenAI and Gemini keys.
pub fn apply(c: &mut Command, key: Option<&str>, job: &str, plan: &Value, keys: &[(&str, String)]) {
    for (k, v) in job_env(plan, job) {
        c.env(k, v);
    }
    c.env("LT_AI_ROUTE", route_for(Some(plan), job, key, keys));
    match key.filter(|k| !k.is_empty()) {
        Some(k) => c.env("CLAUDE_API", k),
        None => c.env_remove("CLAUDE_API"),
    };
    for (_, _, var) in PROVIDERS {
        c.env_remove(var);
    }
    for (var, k) in keys {
        c.env(var, k);
    }
}

/// The tips engine's `ai` block (sidecar-config.json) from the plan: routes, switch, chain and models of Settings > AI.
pub fn merge_sidecar(cfg: &mut Value, plan: &Value) {
    if plan["sidecar"].is_object() {
        cfg["ai"] = plan["sidecar"].clone();
    }
}

/// Whether the key a route needs is there (prepfail's has_key: the Claude key, or the OpenAI or Gemini one).
pub fn has_key_for(route: &str, key: Option<&str>, keys: &[(&str, String)]) -> bool {
    let var = match route {
        "openai" => "OPENAI_API_KEY",
        "gemini" => "GEMINI_API_KEY",
        _ => return key.is_some_and(|k| !k.is_empty()),
    };
    keys.iter().any(|(k, v)| *k == var && !v.is_empty())
}

/// F8 (SpendWatch.notify): the notice of a provider at its alert share or at its monthly limit, in the window's language.
pub fn spend_text(row: &Value, uk: bool) -> String {
    let name = match row["provider"].as_str().unwrap_or("") {
        "openai" => "OpenAI",
        "gemini" => "Gemini",
        _ => "Claude",
    };
    let spent = format!("{:.2}", row["spent"].as_f64().unwrap_or(0.0));
    let cap = format!("{:.0}", row["monthlyUSD"].as_f64().unwrap_or(0.0));
    let pct = format!("{:.0}", row["alertPercent"].as_f64().unwrap_or(80.0));
    match (row["level"].as_str() == Some("capped"), uk) {
        (true, false) => format!("{name}: the monthly limit of ${cap} is reached (${spent}). Pacenote stops using this key until next month or a higher limit in Settings > Spending."),
        (true, true) => format!("{name}: місячний ліміт ${cap} вичерпано (${spent}). Pacenote не користується цим ключем до наступного місяця або вищого ліміту в Налаштування > Витрати."),
        (false, false) => format!("{name}: {pct}% of the monthly limit is used (${spent} of ${cap})."),
        (false, true) => format!("{name}: використано {pct}% місячного ліміту (${spent} з ${cap})."),
    }
}

/// The env value a command already has, as the shell set it (LT_SUPPORT_DIR, LT_AI_JOB).
pub fn env_of(c: &Command, name: &str) -> Option<String> {
    c.get_envs().find(|(k, _)| *k == name).and_then(|(_, v)| v.map(|v| v.to_string_lossy().into_owned()))
}

/// `python -m livetips_m0.ai_setup --data <data>`, one JSON request on stdin; the Claude, OpenAI and Gemini keys in
/// the child's environment only (absent when there is none).
pub fn command(python: &Path, core: &Path, data: &Path, keys: &[(&str, String)]) -> Command {
    let mut c = Command::new(python);
    c.args(["-m", "livetips_m0.ai_setup", "--data"]).arg(data).current_dir(core.join("spikes").join("m0"));
    crate::sidecar::core_env(&mut c, data);
    for v in ["CLAUDE_API", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"] {
        c.env_remove(v);
    }
    for (var, k) in keys {
        c.env(var, k);
    }
    c.env("PYTHONDONTWRITEBYTECODE", "1").env("LT_AI_STATE", data.join("state").join("ai-state.json"));
    c.stdin(Stdio::piped());
    c
}

/// The ops the window may ask for.
pub const OPS: [&str; 6] = ["plan", "status", "set", "catalog", "ping", "alerts"];

/// The request as the core gets it: a known op, only the fields that op reads.
pub fn request(page: &Value) -> Result<Value, String> {
    let op = page["op"].as_str().filter(|o| OPS.contains(o)).ok_or("unknown AI request")?;
    let mut out = serde_json::json!({"op": op});
    for k in ["patch", "provider", "force", "route"] {
        if let Some(v) = page.get(k) {
            out[k] = v.clone();
        }
    }
    Ok(out)
}

/// The account sign-in in a console window of its own, as the Mac's CLILogin runs it (`claude auth login`,
/// `codex login` with the ChatGPT account): the person follows the link and the code there.
pub fn signin_args(kind: &str) -> Option<Vec<&'static str>> {
    match kind {
        "code" => Some(vec!["auth", "login"]),
        "codex" => Some(vec!["-c", "forced_login_method=\"chatgpt\"", "login"]),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn provider_keys_are_checked_without_echoing_them() {
        assert_eq!(target("io.x", "openai").as_deref(), Some("io.x/openai_api"));
        assert_eq!(target("io.x", "gemini").as_deref(), Some("io.x/gemini_api"));
        assert!(target("io.x", "claude").is_none());
        let k = format!("sk-proj-{}", "x".repeat(30));
        assert_eq!(clean_key("openai", &format!(" \"{k}\"\r\n")).unwrap(), k);
        let g = format!("AIza{}", "y".repeat(35));
        assert_eq!(clean_key("gemini", &g).unwrap(), g);
        let e = clean_key("gemini", "my secret words").unwrap_err();
        assert!(!e.contains("secret") && e.contains("AIza"));
        assert!(clean_key("openai", &g).is_err() && clean_key("openai", "").is_err());
    }

    #[test]
    fn a_child_gets_its_jobs_plan_and_no_key_from_it() {
        let plan = json!({"jobs": {"prep": {"LT_AI_ROUTE": "codex", "LT_AI_AUTO": "1", "OPENAI_API_KEY": "nope", "LT_X": 3},
                                   "after": {"LT_AI_ROUTE": "code"}},
                          "clis": {"code": "C:/bin/claude.exe", "codex": ""}});
        let e = job_env(&plan, "prep");
        assert!(e.contains(&("LT_AI_ROUTE".into(), "codex".into())) && e.contains(&("LT_AI_AUTO".into(), "1".into())));
        assert!(!e.iter().any(|(k, _)| k == "OPENAI_API_KEY" || k == "LT_X"), "only LT_ strings");
        assert!(e.contains(&("LT_CLAUDE_CLI".into(), "C:/bin/claude.exe".into())) && !e.iter().any(|(k, _)| k == "LT_CODEX_CLI"));
        assert!(job_env(&plan, "followup").contains(&("LT_AI_ROUTE".into(), "code".into())), "other jobs follow after the call");
    }

    #[test]
    fn a_planned_route_runs_only_where_its_ai_is_and_the_child_gets_the_keys() {
        let plan = json!({"jobs": {"prep": {"LT_AI_ROUTE": "openai", "LT_AI_CHAIN": "[\"openai\",\"code\"]"},
                                   "tips": {"LT_AI_ROUTE": "local"}, "after": {"LT_AI_ROUTE": "codex"}},
                          "clis": {"code": "C:/bin/claude.exe", "codex": "C:/bin/codex.cmd"}});
        let keys = vec![("OPENAI_API_KEY", "sk-test".to_string())];
        assert_eq!(route_for(Some(&plan), "prep", None, &keys), "openai");
        assert_eq!(route_for(Some(&plan), "prep", Some("k"), &[]), "api", "no OpenAI key: back to the Claude key");
        assert_eq!(route_for(Some(&plan), "tips", None, &[]), "code", "live tips never on the local model");
        assert_eq!(route_for(Some(&plan), "after", None, &[]), "codex");
        assert_eq!(route_for(None, "prep", None, &keys), "code");
        let mut c = Command::new("py.exe");
        c.env("GEMINI_API_KEY", "stale");
        apply(&mut c, Some("k-test"), "prep", &plan, &keys);
        assert_eq!(env_of(&c, "LT_AI_ROUTE").as_deref(), Some("openai"));
        assert_eq!(env_of(&c, "OPENAI_API_KEY").as_deref(), Some("sk-test"));
        assert_eq!(env_of(&c, "CLAUDE_API").as_deref(), Some("k-test"));
        assert!(c.get_envs().any(|(k, v)| k == "GEMINI_API_KEY" && v.is_none()), "a key removed in Settings is not passed on");
        assert_eq!(env_of(&c, "LT_CODEX_CLI").as_deref(), Some("C:/bin/codex.cmd"));
    }

    #[test]
    fn the_tips_engine_gets_the_planned_block_and_prep_knows_its_key() {
        let mut cfg = json!({"ai": {"routes": {"tips": "api"}, "auto": false}, "x": 1});
        merge_sidecar(&mut cfg, &json!({}));
        assert_eq!(cfg["ai"]["auto"], json!(false));
        merge_sidecar(&mut cfg, &json!({"sidecar": {"routes": {"tips": "openai"}, "auto": true, "chain": ["openai"]}}));
        assert_eq!((cfg["ai"]["routes"]["tips"].as_str(), cfg["ai"]["auto"].as_bool(), cfg["x"].as_i64()), (Some("openai"), Some(true), Some(1)));
        let keys = vec![("GEMINI_API_KEY", "g".to_string())];
        assert!(has_key_for("gemini", None, &keys) && !has_key_for("openai", Some("k"), &keys));
        assert!(has_key_for("api", Some("k"), &[]) && !has_key_for("code", None, &keys));
    }

    #[test]
    fn a_spending_alert_names_the_provider_and_the_numbers() {
        let alert = json!({"provider": "openai", "level": "alert", "spent": 8.0, "monthlyUSD": 10.0, "alertPercent": 80.0});
        assert_eq!(spend_text(&alert, false), "OpenAI: 80% of the monthly limit is used ($8.00 of $10).");
        let cap = json!({"provider": "claude", "level": "capped", "spent": 10.5, "monthlyUSD": 10.0, "alertPercent": 80.0});
        assert!(spend_text(&cap, false).starts_with("Claude: the monthly limit of $10 is reached ($10.50)."));
        assert!(spend_text(&cap, true).contains("ліміт $10 вичерпано"));
        assert!(!spend_text(&cap, true).contains('\u{2014}'));
    }

    #[test]
    fn the_request_keeps_known_ops_and_fields_and_the_command_keeps_keys_in_the_environment() {
        assert!(request(&json!({"op": "rm"})).is_err());
        assert_eq!(request(&json!({"op": "set", "patch": {"prep": "api"}, "path": "x"})).unwrap(), json!({"op": "set", "patch": {"prep": "api"}}));
        let c = command(Path::new("py.exe"), Path::new("C:/core"), Path::new("C:/data"), &[("OPENAI_API_KEY", "sk-test".into())]);
        let args: Vec<String> = c.get_args().map(|a| a.to_string_lossy().into_owned()).collect();
        assert_eq!(&args[..3], ["-m", "livetips_m0.ai_setup", "--data"]);
        assert!(!args.iter().any(|a| a.contains("sk-test")));
        assert_eq!(env_of(&c, "OPENAI_API_KEY").as_deref(), Some("sk-test"));
        assert!(c.get_envs().any(|(k, v)| k == "CLAUDE_API" && v.is_none()));
        assert_eq!(signin_args("codex").unwrap().last(), Some(&"login"));
        assert!(signin_args("api").is_none());
    }
}
