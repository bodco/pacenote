import Foundation
import LiveTipsCore

/// PB-167: the Notion mirror is built into Pacenote (schedule, pause during calls and preparations, moving a mirror in,
/// Check, the run's own result and its problems in plain words).
func notionMirrorBuiltinPB167() {
    typealias B = NotionMirrorBuiltin
    // busy: the same reasons as PB-166 (without battery) and the AI usage probe
    expect(!B.busy(callRunning: false, engineState: "idle", preparation: false, meetingSheet: false), "PB-167: idle is not busy")
    expect(B.busy(callRunning: true, engineState: "idle", preparation: false, meetingSheet: false), "PB-167: a call is busy")
    for s in ["recording", "standby", "loading_model"] {
        expect(B.busy(callRunning: false, engineState: s, preparation: false, meetingSheet: false), "PB-167: engine \(s) is busy")
    }
    expect(B.busy(callRunning: false, engineState: "idle", preparation: true, meetingSheet: false), "PB-167: a preparation is busy")
    expect(B.busy(callRunning: false, engineState: "idle", preparation: false, meetingSheet: true), "PB-167: a Meeting Sheet build is busy")

    // schedule: every 2 hours from 7:00 to 21:59, from the built-in run's own last result
    let t0 = Date(timeIntervalSince1970: 1_800_000_000)
    expect(B.due(now: t0, lastFinished: nil, hour: 9), "PB-167: never ran, due")
    expect(!B.due(now: t0, lastFinished: nil, hour: 6) && !B.due(now: t0, lastFinished: nil, hour: 22), "PB-167: not at night")
    expect(B.due(now: t0, lastFinished: nil, hour: 7) && B.due(now: t0, lastFinished: nil, hour: 21), "PB-167: 7 and 21 are inside")
    expect(!B.due(now: t0, lastFinished: t0.addingTimeInterval(-3600), hour: 12), "PB-167: 1 hour after, not due")
    expect(B.due(now: t0, lastFinished: t0.addingTimeInterval(-2 * 3600), hour: 12), "PB-167: 2 hours after, due")
    expect(B.due(now: t0, lastFinished: t0.addingTimeInterval(600), hour: 12), "PB-167: a clock moved back runs again")

    // pause: SIGSTOP on busy, SIGCONT when free, nothing otherwise
    expect(B.signal(paused: false, busy: true) == .stop, "PB-167: busy stops a running mirror")
    expect(B.signal(paused: true, busy: false) == .cont, "PB-167: free continues it")
    expect(B.signal(paused: true, busy: true) == nil && B.signal(paused: false, busy: false) == nil, "PB-167: no change, no signal")

    // moving a mirror in: databases, folders and options kept, the token from the app, the app's work folder
    let ext: [String: Any] = [
        "work_root": "/Users/example/work", "secrets_file": "/Users/example/work/Secrets/secrets.env", "token_env": "EXAMPLE_NOTION_TOKEN",
        "configs_dir": "/Users/example/work/Skills/src/projects", "projects_ds": "p-1",
        "databases": ["tasks": "t-1", "meetings": "m-1", "_workspaces": "w-1", "risks": "t-1"],
        "project_folders": ["a": "/Users/example/work/Alpha"], "workspace_folders": ["b": "Beta"],
        "transcript_dbs": ["meetings"], "full_every_days": 7]
    let imp = B.imported(ext, workRoot: "/Users/example/work")
    expect((imp["secrets_file"] as? String) == "" && (imp["token_env"] as? String) == "", "PB-167: no secrets file, the app's connection")
    expect((imp["managed_by"] as? String) == B.managedBy && (imp["work_root"] as? String) == "/Users/example/work", "PB-167: managed, app work folder")
    expect((imp["databases"] as? [String: String]) == (ext["databases"] as? [String: String])
           && (imp["project_folders"] as? [String: String]) == ["a": "/Users/example/work/Alpha"]
           && (imp["workspace_folders"] as? [String: String]) == ["b": "Beta"]
           && (imp["configs_dir"] as? String) == "/Users/example/work/Skills/src/projects"
           && (imp["transcript_dbs"] as? [String]) == ["meetings"] && (imp["full_every_days"] as? Int) == 7,
           "PB-167: the same databases, folders and options as mirror.config.json")
    expect(!B.workRootDiffers(["work_root": "~/work"], appWorkRoot: NSHomeDirectory() + "/work/"), "PB-167: ~ and a trailing / are the same folder")
    expect(B.workRootDiffers(["work_root": "/Volumes/Other/work"], appWorkRoot: "~/work"), "PB-167: another folder is refused")
    expect(!B.workRootDiffers([:], appWorkRoot: "~/work"), "PB-167: a config without a folder takes the app's")

    // Check: every data source of the config, once, internal keys skipped
    let ds = B.dataSources(ext)
    // risks and tasks share t-1: checked once, under the first name
    expect(ds.map { $0.name } == ["projects", "meetings", "risks"], "PB-167: Projects first, then the databases by name, internal keys skipped")
    expect(Set(ds.map { $0.id }).count == ds.count && !ds.map { $0.id }.contains("w-1"), "PB-167: each id once, _workspaces not checked")
    let pn: [String: Any] = ["mode": "pacenote", "projects_ds": "p-1", "pacenote": ["databases": ["meetings": "pm-1", "tasks": " "]]]
    expect(B.dataSources(pn).map { $0.id } == ["pm-1"], "PB-167: Pacenote mode checks Pacenote's databases")
    // the run also reads Workspaces and Inbox linked from the Projects schema (mirror.py linked_databases)
    let schema: [String: Any] = ["properties": [
        "Workspace": ["type": "relation", "relation": ["data_source_id": "ws-1"]],
        "Project inbox": ["type": "relation", "relation": ["data_source_id": "in-1"]],
        "Tasks": ["type": "relation", "relation": ["data_source_id": "t-1"]],
        "Owner": ["type": "people", "people": [:]]]]
    var ctCfg = ext; ctCfg["relation_workspace"] = "Workspace"; ctCfg["databases"] = ["tasks": "t-1"]
    expect(B.linkedSources(ctCfg, projectsSchema: schema).map { "\($0.name)=\($0.id)" } == ["inbox=in-1", "workspaces=ws-1"],
           "PB-167: Check adds the linked Inbox and Workspaces, not configured ids again")
    ctCfg["databases"] = ["tasks": "t-1", "inbox": "own-in", "_workspaces": "own-ws"]
    expect(B.linkedSources(ctCfg, projectsSchema: schema).isEmpty, "PB-167: configured inbox and _workspaces win, as in mirror.py")
    expect(B.linkedSources(ctCfg, projectsSchema: [:]).isEmpty, "PB-167: no schema, nothing linked")
    expect(B.preflight([("projects", 200), ("tasks", 200)]) == .ok && B.preflight([]) == .ok, "PB-167: all seen, ok")
    expect(B.preflight([("projects", 200), ("tasks", 401)]) == .auth, "PB-167: refused connection")
    expect(B.preflight([("projects", 200), ("tasks", 404), ("risks", 403)]) == .notVisible(["tasks", "risks"]), "PB-167: hidden databases named")
    expect(B.preflight([("projects", 0), ("tasks", 0)]) == .offline, "PB-167: no answer at all, offline")
    expect(B.preflight([("projects", 200), ("tasks", 502)]) == .other(502), "PB-167: another error")

    // the run's own result: the shared status of an earlier run (or the old job) is not this run's
    let started = t0, ended = t0.addingTimeInterval(120)
    let fresh = MirrorStatus(result: "OK", lastRunUTC: t0.addingTimeInterval(1), pages: 4472, mode: "incremental")
    var r = B.outcome(exit: 0, output: "done", status: fresh, startedAt: started, finishedAt: ended)
    expect(r.result == "OK" && r.pages == 4472 && r.finishedAt == ended && r.health(now: ended) == "ok", "PB-167: OK run with pages")
    let partial = MirrorStatus(result: "PARTIAL (2 errors)", lastRunUTC: t0.addingTimeInterval(1), pages: 10, errors: ["tasks: HTTP 403: x", "risks: HTTP 404: y"])
    r = B.outcome(exit: 2, output: "", status: partial, startedAt: started, finishedAt: ended)
    expect(r.result == "PARTIAL" && r.errors.count == 2 && r.health(now: ended) == "partial", "PB-167: partial run keeps its errors")
    let old = MirrorStatus(result: "OK", lastRunUTC: t0.addingTimeInterval(-86_400), pages: 4472)
    r = B.outcome(exit: 1, output: "start\nNo Notion token: set NOTION_TOKEN\n", status: old, startedAt: started, finishedAt: ended)
    expect(r.result == "FAILED" && r.errors == ["No Notion token: set NOTION_TOKEN"], "PB-167: a status from before the run is not this run's")
    r = B.outcome(exit: 0, output: "2026-12-02T10:00:00+02:00 another run is in progress, exit\n", status: old, startedAt: started, finishedAt: ended)
    expect(r.result == "SKIPPED" && r.health(now: ended) == "skipped", "PB-167: a held lock is not a success")
    r = B.outcome(exit: 1, output: "", status: fresh, startedAt: started, finishedAt: ended)
    expect(r.result == "FAILED", "PB-167: OK status with a crash exit is a failure")
    let back = (try? JSONSerialization.data(withJSONObject: B.LastRun(result: "OK", finishedAt: ended, pages: 3, errors: ["e"], mode: "full").json))
    expect(B.LastRun.decode(back) == B.LastRun(result: "OK", finishedAt: ended, pages: 3, errors: ["e"], mode: "full"), "PB-167: last-run.json round trip")
    expect(B.LastRun.decode(Data("{}".utf8)) == nil && B.LastRun.decode(nil) == nil, "PB-167: no last run")
    expect(B.LastRun(result: "OK", finishedAt: t0).health(now: t0.addingTimeInterval(25 * 3600)) == "stale", "PB-167: older than a day is stale")

    // MIRROR_STATUS.md errors
    let st = MirrorStatus.parse("# Notion mirror status\n\n- result: PARTIAL (2 errors)\n- last_run_utc: 2026-12-02T08:00:00.000Z\n- error: tasks: HTTP 403: a\n- error: risks 1a2b3c4d: write failed: [Errno 13] Permission denied\n")
    expect(st.errors == ["tasks: HTTP 403: a", "risks 1a2b3c4d: write failed: [Errno 13] Permission denied"], "PB-167: status errors parsed in order")

    // plain words for the error lines mirror.py writes
    let cases: [(String, B.Plain)] = [
        ("tasks: HTTP 403: {\"code\":\"restricted_resource\"}", B.Plain("nmb.err.noAccess", ["db": "tasks"])),
        ("meetings 1a2b3c4d: HTTP 404: not found", B.Plain("nmb.err.noAccess", ["db": "meetings"])),
        ("No Projects database visible to this integration: share the page with it", B.Plain("nmb.err.noAccess", ["db": "projects"])),
        ("tasks: HTTP 401: unauthorized", B.Plain("nmb.err.auth")),
        ("tasks: HTTP 429: rate limited", B.Plain("nmb.err.rate")),
        ("tasks: HTTP 502: bad gateway", B.Plain("nmb.err.notion")),
        ("tasks: HTTP 0: <urlopen error [Errno 8] nodename nor servname provided>", B.Plain("nmb.err.offline")),
        ("tasks 1a2b3c4d: write failed: [Errno 1] Operation not permitted", B.Plain("nmb.err.disk")),
        ("tasks 1a2b3c4d: path collision with 9f8e7d6c", B.Plain("nmb.err.collision", ["db": "tasks"])),
        ("No Notion token: set NOTION_TOKEN or secrets_file + token_env in the config", B.Plain("nmb.err.noToken")),
        ("mirror.config.json missing or invalid", B.Plain("nmb.err.config")),
        ("orphan check: odd", B.Plain("nmb.err.other", ["text": "orphan check: odd"])),
        // a run that never started (round 3): the path or message is not read as an HTTP code or a disk error
        (B.noPythonLine + "/Users/example/old/http 404/.venv/bin/python", B.Plain("nmb.err.python", ["path": "/Users/example/old/http 404/.venv/bin/python"])),
        (B.noScriptLine, B.Plain("nm.noMirror")),
        (B.cannotStartLine + "Permission denied", B.Plain("nmb.err.start", ["text": "Permission denied"])),
    ]
    for (raw, want) in cases { expect(B.plain(raw) == want, "PB-167: plain words for \(raw.prefix(40))") }

    // round 3: a run that never started is a FAILED last run with its reason in plain words, not silence
    let t1 = Date(timeIntervalSince1970: 1_800_000_000)
    let reasons: [(B.NotStarted, String)] = [
        (.noToken, "nmb.err.noToken"), (.noConfig, "nmb.err.config"), (.noScript, "nm.noMirror"),
        (.noPython("/Users/example/moved/.venv/bin/python"), "nmb.err.python"), (.cannotStart("The file does not exist."), "nmb.err.start"),
    ]
    for (why, key) in reasons {
        let r = B.notStarted(why, at: t1)
        expect(r.result == "FAILED" && r.health(now: t1) == "failed" && r.finishedAt == t1, "PB-167: \(why) is a failed run")
        expect(B.plainErrors(r.errors).map(\.key) == [key], "PB-167: \(why) shows as \(key)")
        let back = B.LastRun.decode(try? JSONSerialization.data(withJSONObject: r.json))
        expect(back == r, "PB-167: \(why) survives last-run.json")
        // the schedule tries again 2 hours later, not every 10 minutes
        expect(!B.due(now: t1.addingTimeInterval(600), lastFinished: back?.finishedAt, hour: 12)
               && B.due(now: t1.addingTimeInterval(2 * 3600), lastFinished: back?.finishedAt, hour: 12), "PB-167: \(why) retries after 2 hours")
    }
    let pe = B.plainErrors(["tasks: HTTP 401: a", "risks: HTTP 401: b", "x: HTTP 429: c", "y: HTTP 502: d", "z: HTTP 0: e"])
    expect(pe.map(\.key) == ["nmb.err.auth", "nmb.err.rate", "nmb.err.notion"], "PB-167: distinct problems, at most 3")

    // every key the row and Check can show is in the catalog, in both languages
    let i18n = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("Resources/i18n")
    for lang in ["en", "uk"] {
        let cat = (try? Data(contentsOf: i18n.appendingPathComponent("\(lang).json")))
            .flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
        let keys = Set(cases.map { $0.1.key }).union(["nmb.runNow", "nmb.moveIn", "nmb.moveInPick", "nmb.running", "nmb.paused", "nmb.waiting",
                                                  "nmb.notRunYet", "nmb.updated", "nmb.updatedPages", "nmb.partial", "nmb.skipped", "nmb.caption",
                                                  "nmb.check.ok", "nmb.check.hidden", "nmb.check.other", "nmb.check.nothing",
                                                  "nmb.move.done", "nmb.move.otherFolder", "nmb.move.noConfig", "nmb.err.offline"])
        expect(keys.allSatisfy { cat[$0] != nil }, "PB-167: \(lang) has every mirror key: \(keys.filter { cat[$0] == nil }.sorted())")
    }

    // wiring: the bundled script runs from the app at background priority, from the built-in config; no tool folder copy
    let src = (try? String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("LiveTips/NotionMirror.swift"), encoding: .utf8)) ?? ""
    expect(src.contains("p.qualityOfService = .background"), "PB-167: the mirror runs at background priority")
    expect(src.contains("env[\"NOTION_MIRROR_CONFIG\"] = Self.builtinConfig"), "PB-167: the run uses the built-in config")
    expect(src.contains("p.arguments = [script] + args") && !src.contains("copyItem(atPath: (src as NSString)"), "PB-167: the script runs from the bundle, never copied out")
    expect(src.contains("kill(p.processIdentifier, s == .stop ? SIGSTOP : SIGCONT)"), "PB-167: busy pauses a running mirror")
    expect(src.components(separatedBy: "launch(").count == 3, "PB-167: one launch call site, so every run passes the busy gate in run()")
    expect(src.contains("var isRunning: Bool { starting || (running?.isRunning ?? false) }") && src.contains("starting = true\n        NotionAuth.ensureFresh"),
           "PB-167: a second run cannot start while the first waits for its token check")
    expect(src.contains("queue += NotionMirrorBuiltin.linkedSources(cfg, projectsSchema: r)"), "PB-167: Check reads the linked databases too")
    // round 3: every path where a run does not start writes its reason (source check: the paths need the app)
    for s in ["fail(.noToken, L(\"nm.tokenFirst\"), done)", "self?.fail(.noToken, L(\"nm.tokenFirst\"), done)", "fail(.noConfig,",
              "fail(.noScript,", "fail(.noPython(python),", "fail(.cannotStart(error.localizedDescription),",
              "FileManager.default.isExecutableFile(atPath: python)", "NotionMirrorBuiltin.notStarted(why, at: Date()).json"] {
        expect(src.contains(s), "PB-167: a run that does not start is recorded: \(s)")
    }
    expect(!src.contains("done?(false, L(\"nm.noMirror\"))") && !src.contains("done?(false, error.localizedDescription)"),
           "PB-167: no silent pre-launch failure left")
}
