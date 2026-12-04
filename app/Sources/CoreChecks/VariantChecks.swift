import Foundation
import LiveTipsCore

/// PB-23 (White-label W6): one code base, two build variants. Every host, entitlements key and key id lives in
/// app/variants/<id>.json; the Volya config holds no Pacenote value; the app's sources and the trees bundle.sh copies
/// into the app hold no variant's value; the app reads its values from Info.plist and never falls back to another
/// variant's. `--pb23-rev <rev>` runs the source scan on an older commit (the "before" run).
func variantPB23() {
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let repo = app.deletingLastPathComponent()
    func load(_ id: String) -> BuildVariant? {
        (try? Data(contentsOf: app.appendingPathComponent("variants/\(id).json"))).flatMap { BuildVariant.from(json: $0) }
    }
    guard let pn = load("pacenote"), let vo = load("volya") else {
        expect(false, "PB-23: app/variants/pacenote.json and volya.json load"); return
    }
    func hosts(_ v: BuildVariant) -> Set<String> {
        Set([v.api, v.console, v.site, v.website, v.privacy, v.terms, v.telemetry].compactMap { URL(string: $0)?.host?.lowercased() })
    }
    func tokens(_ v: BuildVariant) -> Set<String> { hosts(v).union(v.entitlementKeys.keys).union(v.entitlementKeys.values) }

    // 1. Both configs are complete; the ids match the files
    for (id, v) in [("pacenote", pn), ("volya", vo)] {
        expect(v.id == id && !v.api.isEmpty && !v.console.isEmpty && !v.entitlementKeys.isEmpty && !v.consoleHost.isEmpty,
               "PB-23: variant \(id) has an id, a server, a console and an entitlements key")
        for u in [v.api, v.console, v.site, v.website, v.privacy, v.terms, v.telemetry, v.source] where !u.isEmpty {
            expect(BuildVariant.link(u) != nil, "PB-23: variant \(id) URL is https with a host: \(u)")
        }
    }
    // 2. No Pacenote host, key id or key in the Volya config (whole hosts: pacenote-volya-api is not pacenote-api)
    let leak = tokens(pn).intersection(tokens(vo))
    expect(leak.isEmpty, "PB-23: the Volya config holds no Pacenote host or entitlements key: \(leak.sorted())")
    let volyaText = (try? String(contentsOf: app.appendingPathComponent("variants/volya.json"), encoding: .utf8)) ?? ""
    for t in tokens(pn) {
        expect(!variantContains(volyaText, t), "PB-23: volya.json does not mention \(t)")
    }
    expect(!vo.entitlementKeys.keys.contains("pn-ent-1") && vo.entitlementKeys["pn-ent-volya-1"] != nil,
           "PB-23: the Volya build checks entitlements with its own key only")

    // 3. The resolver: Info.plist wins; a missing field is empty, never Pacenote's; a bundle never reads the source tree
    let pnJSON = try? Data(contentsOf: app.appendingPathComponent("variants/pacenote.json"))
    let volyaPlist: [String: Any] = ["id": "volya", "api": vo.api, "console": vo.console, "entitlementKeys": vo.entitlementKeys]
    let r = BuildVariant.resolve(plist: volyaPlist, isAppBundle: true, devFile: { pnJSON })
    expect(r.api == vo.api && r.consoleHost == "pacenote-volya-admin.bodco.pm" && r.entitlementKeys == vo.entitlementKeys,
           "PB-23: a Volya Info.plist gives the Volya server, console and key")
    expect(r.site.isEmpty && r.privacy.isEmpty && r.terms.isEmpty && r.website.isEmpty && r.telemetry.isEmpty,
           "PB-23: fields the Volya Info.plist lacks are empty, not Pacenote's")
    expect(tokens(r).isDisjoint(with: tokens(pn)), "PB-23: nothing resolved for Volya is a Pacenote value")
    expect(BuildVariant.resolve(plist: volyaPlist, isAppBundle: false, devFile: { pnJSON }) == r,
           "PB-23: the Info.plist wins over the source tree in an unbundled run too")
    expect(BuildVariant.resolve(plist: nil, isAppBundle: true, devFile: { pnJSON }) == .empty
           && BuildVariant.resolve(plist: ["api": pn.api], isAppBundle: true, devFile: { pnJSON }) == .empty,
           "PB-23: a bundle without PNVariant (or without its id) gets no addresses, never the source tree's Pacenote ones")
    expect(BuildVariant.resolve(plist: nil, isAppBundle: false, devFile: { pnJSON }) == pn
           && BuildVariant.resolve(plist: nil, isAppBundle: false, devFile: { nil }) == .empty,
           "PB-23: an unbundled run (swift run, CoreChecks) reads app/variants/pacenote.json")
    expect(BuildVariant.sourceTreeFile(id: nil).lastPathComponent == "pacenote.json"
           && BuildVariant.sourceTreeFile(id: "volya").lastPathComponent == "volya.json", "PB-23: PN_VARIANT picks the source tree file")
    expect(pn.releasesAPI?.absoluteString == "https://api.github.com/repos/bodco/live-tips/releases/latest" && vo.releasesAPI == nil
           && BuildVariant.from(plist: ["id": "x", "source": "https://example.com/a/b"])?.releasesAPI == nil,
           "PB-23: the manual update check asks the variant's own GitHub repository, Volya has none")
    expect(BuildVariant.link("") == nil && BuildVariant.link("http://example.com") == nil && BuildVariant.link("https://") == nil
           && BuildVariant.link("https://example.com/x") != nil, "PB-23: an empty or non-https link is hidden")

    // 4. The app reads its values through the variant (this run: the source tree's Pacenote file)
    expect(BuildVariant.current == pn, "PB-23: CoreChecks runs as the Pacenote variant")
    expect(PacenoteServer.baseURL(override: nil).absoluteString == pn.api && PacenoteServer.consoleHost == pn.consoleHost
           && Entitlements.builtInKeys == pn.entitlementKeys && Telemetry.workerEndpoint == pn.telemetry,
           "PB-23: server, console, entitlements keys and telemetry come from the variant")
    expect(PacenoteServer.isConsoleURL(URL(string: "https://\(pn.consoleHost)/org/x"))
           && !PacenoteServer.isConsoleURL(URL(string: "https://\(vo.consoleHost)/org/x")), "PB-23: the console tab stays on this variant's console")

    // 5. No variant's host, key id or key is written in the app's sources or in the trees bundle.sh copies into the app
    let args = CommandLine.arguments
    let rev = args.firstIndex(of: "--pb23-rev").flatMap { $0 + 1 < args.count ? args[$0 + 1] : nil }
    let sources = rev.map { MainThreadCallGraph.sources(rev: $0, repo: repo) } ?? MainThreadCallGraph.sources(root: app.appendingPathComponent("Sources"))
    expect(sources.count > 100 && sources.contains { $0.0 == "LiveTipsCore/PacenoteServer.swift" }, "PB-23: the scan sees the app's sources (\(sources.count))")
    var bundled: [(String, String)] = []
    if rev == nil {
        let fm = FileManager.default
        let exts: Set<String> = ["py", "yaml", "yml", "json", "md", "js", "html", "css", "sh", "strings", "txt", "swift", "plist"]
        for dir in ["rules", "spikes/m0/livetips_m0", "recorder/src", "recorder/bin", "recorder/config.json", "skill",
                    "notion-mirror", "app/Resources", "app/Helpers"] {
            let base = repo.appendingPathComponent(dir)
            var isDir: ObjCBool = false
            guard fm.fileExists(atPath: base.path, isDirectory: &isDir) else { continue }
            let files = isDir.boolValue ? ((fm.enumerator(atPath: base.path)?.allObjects as? [String]) ?? []).map { base.appendingPathComponent($0) } : [base]
            for f in files where exts.contains(f.pathExtension) || f.lastPathComponent == "lt" {
                if f.path.contains("__pycache__") || f.path.contains("/generated/") { continue }
                if let t = try? String(contentsOf: f, encoding: .utf8) { bundled.append((String(f.path.dropFirst(repo.path.count + 1)), t)) }
            }
        }
        expect(bundled.count > 20, "PB-23: the scan sees the bundled trees (\(bundled.count) files)")
    }
    let all = tokens(pn).union(tokens(vo))
    var found: [String] = []
    for (path, text) in sources + bundled {
        for t in all where variantContains(text, t) { found.append("\(path): \(t)") }
    }
    if !found.isEmpty, ProcessInfo.processInfo.environment["PB23_LIST"] == "1" { for f in found.sorted() { print("PB23 LEAK \(f)") } }
    expect(found.isEmpty, "PB-23: no variant host or entitlements key is hard-coded in the app (\(found.count): \(found.sorted().prefix(6)))")
}

/// A whole host (pacenote-api.x is not inside pacenote-volya-api.x, and pacenote-api.x.evil.example is another host)
/// or a whole key id or key.
func variantContains(_ text: String, _ token: String) -> Bool {
    let esc = NSRegularExpression.escapedPattern(for: token)
    let pattern = token.contains(".") ? "(?<![\\w.-])" + esc + "(?![\\w-]|\\.\\w)" : "(?<![\\w-])" + esc + "(?![\\w-])"
    guard let re = try? NSRegularExpression(pattern: pattern, options: [.caseInsensitive]) else { return false }
    return re.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) != nil
}
