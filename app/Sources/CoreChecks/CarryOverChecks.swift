import Foundation
import LiveTipsCore

/// PB-278: Prod and Dev have separate bundle ids; Dev has its own support folder, a "Dev" label on Home that comes from
/// the variant file, and a one-time copy of the old Volya settings that never touches the Prod folder.
func carryOverPB278() {
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func load(_ id: String) -> BuildVariant? {
        (try? Data(contentsOf: app.appendingPathComponent("variants/\(id).json"))).flatMap { BuildVariant.from(json: $0) }
    }
    guard let pn = load("pacenote"), let dev = load("volya") else { expect(false, "PB-278: both variant files load"); return }

    // 1. Separate ids, separate folders (the own build's id is the third folder that must stay apart)
    let ownBuild = "io.github.bodco.pacenote"
    expect(!dev.bundleID.isEmpty && dev.bundleID != pn.bundleID, "PB-278: Dev has its own bundle id, different from Prod's")
    let folders = [pn.bundleID, ownBuild, dev.bundleID].map { SupportFolder.name(bundleID: $0) }
    expect(Set(folders).count == 3 && folders[0] == "LiveTips" && folders[1] == "LiveTips-pacenote" && folders[2] == "LiveTips-dev",
           "PB-278: Prod, the own build and Dev each get their own folder (\(folders))")

    // 2. The label: Dev has it, Prod has none; it comes from the variant file, not from an id check
    expect(dev.badge == "Dev" && pn.badge.isEmpty, "PB-278: Dev has the Home label, Prod has none")
    expect(BuildVariant.from(plist: ["id": "volya", "badge": " Dev "])?.badge == "Dev"
           && BuildVariant.from(plist: ["id": "pacenote"])?.badge == "", "PB-278: the badge is read from the Info.plist entry, missing means none")
    expect(dev.carryFromBundleID == pn.bundleID && pn.carryFromBundleID.isEmpty,
           "PB-278: only Dev names an old app to carry settings over from (Prod's id)")

    // 3. The decision
    func decide(id: String = "x.old", custom: Bool = false, same: Bool = false, marker: Bool = false, target: Bool = false,
                source: Bool = true, hosts: [String] = ["a.example"], this: String = "a.example") -> CarryOver.Decision {
        CarryOver.decide(carryFromID: id, customSupportDir: custom, sameFolder: same, markerExists: marker, targetHasSettings: target,
                         sourceHasSettings: source, oldAppHosts: hosts, thisHost: this)
    }
    expect(decide() == .copy, "PB-278: an empty new folder and an old app of this server: copy")
    expect(decide(hosts: ["b.example"]) != .copy, "PB-278: an old folder of the other server (Prod) is never copied")
    expect(decide(hosts: ["a.example", "b.example"]) != .copy, "PB-278: two old app copies, one of the other server: no copy")
    expect(decide(hosts: []) != .copy && decide(hosts: [""]) != .copy, "PB-278: the old app is not there or has no server: no copy")
    expect(decide(id: "") != .copy && decide(custom: true) != .copy && decide(same: true) != .copy
           && decide(marker: true) != .copy && decide(target: true) != .copy && decide(source: false) != .copy && decide(this: "") != .copy,
           "PB-278: no old id, a custom folder, the same folder, done before, settings already there, nothing to copy, no server: no copy")
    // the signing key of the old install's entitlements cache: from the variant files, never a literal in the app
    func token(_ kid: String) -> String {
        let head = (try? JSONSerialization.data(withJSONObject: ["alg": "EdDSA", "kid": kid])) ?? Data()
        let b = head.base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
        return b + ".e30.c2ln"
    }
    func cache(_ kids: [String]) -> Data? { var c = Entitlements.Cache(); c.orgs = kids.map(token); return c.encoded() }
    let devKid = dev.entitlementKeys.keys.sorted().first ?? "", prodKid = pn.entitlementKeys.keys.sorted().first ?? ""
    expect(!devKid.isEmpty && !prodKid.isEmpty && devKid != prodKid, "PB-278: Prod and Dev check entitlements with different keys")
    expect(CarryOver.signingKeyIDs(entitlementsCache: cache([devKid, devKid, prodKid])) == [devKid, prodKid]
           && CarryOver.signingKeyIDs(entitlementsCache: nil).isEmpty && CarryOver.signingKeyIDs(entitlementsCache: Data("x".utf8)).isEmpty,
           "PB-278: the cache's signing key ids are read, a missing or broken cache gives none")
    let devKids = Set(dev.entitlementKeys.keys)
    func decideK(_ kids: [String], hosts: [String]) -> CarryOver.Decision {
        CarryOver.decide(carryFromID: "x.old", customSupportDir: false, sameFolder: false, markerExists: false, targetHasSettings: false,
                         sourceHasSettings: true, cachedKids: kids, thisKids: devKids, oldAppHosts: hosts, thisHost: "a.example")
    }
    expect(decideK([devKid], hosts: []) == .copy, "PB-278: the old app is gone but its cache was signed with Dev's key: copy")
    expect(decideK([prodKid], hosts: ["a.example"]) != .copy && decideK([devKid, prodKid], hosts: []) != .copy,
           "PB-278: a Prod-signed cache stops the copy even when the old app says Dev's server")
    expect(decideK([devKid], hosts: ["b.example"]) != .copy && decideK([], hosts: []) != .copy && decideK([], hosts: ["a.example"]) == .copy,
           "PB-278: any fact for another server stops it; with no key, the old app's server must be this one")
    expect(CarryOver.host("https://Pacenote-Volya-API.example/x") == "pacenote-volya-api.example" && CarryOver.host(nil).isEmpty
           && CarryOver.host("nonsense").isEmpty, "PB-278: the server host is read lowercased, junk is empty")
    // the own build (variant pacenote) never carries over, whatever is on disk
    expect(decide(id: pn.carryFromBundleID) != .copy, "PB-278: a variant without carryFrom never copies")

    // 4. The copy, in a temp folder: copy not move, paths rewritten, runtime skipped, nothing changed at the source
    let fm = FileManager.default
    let root = fm.temporaryDirectory.appendingPathComponent("pb278-\(UUID().uuidString)")
    let old = root.appendingPathComponent("LiveTips"), new = root.appendingPathComponent("LiveTips-dev")
    defer { try? fm.removeItem(at: root) }
    try? fm.createDirectory(at: old.appendingPathComponent("state"), withIntermediateDirectories: true)
    try? fm.createDirectory(at: old.appendingPathComponent("models"), withIntermediateDirectories: true)
    let cfg: [String: Any] = ["appRoot": old.path + "/state", "workRoot": "/Users/example/Work", "name": "Mike", "n": 3]
    try? JSONSerialization.data(withJSONObject: cfg).write(to: old.appendingPathComponent("config.json"))
    try? Data("[]".utf8).write(to: old.appendingPathComponent("projects.json"))
    try? Data("call".utf8).write(to: old.appendingPathComponent("state/call.json"))
    try? Data("big".utf8).write(to: old.appendingPathComponent("models/m.bin"))
    let before = (try? fm.subpathsOfDirectory(atPath: old.path).sorted()) ?? []
    let beforeCfg = fm.contents(atPath: old.appendingPathComponent("config.json").path)
    let r = try? CarryOver.copy(from: old, to: new)
    expect(r?.copied.sorted() == ["config.json", "projects.json", "state"], "PB-278: settings and call data are copied, the runtime and models are not (\(r?.copied ?? []))")
    expect(fm.fileExists(atPath: new.appendingPathComponent("state/call.json").path) && !fm.fileExists(atPath: new.appendingPathComponent("models").path),
           "PB-278: call data is in the new folder, models are not")
    let newCfg = (fm.contents(atPath: new.appendingPathComponent("config.json").path)).flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
    expect((newCfg?["appRoot"] as? String) == new.path + "/state" && (newCfg?["workRoot"] as? String) == "/Users/example/Work"
           && (newCfg?["name"] as? String) == "Mike" && r?.pathsRewritten == 1, "PB-278: a path into the old folder points to the new one, others stay")
    expect(((try? fm.subpathsOfDirectory(atPath: old.path).sorted()) ?? []) == before && fm.contents(atPath: old.appendingPathComponent("config.json").path) == beforeCfg,
           "PB-278: the old folder is untouched (copy, never move)")
    var n = 0
    let kept = CarryOver.rewritePaths("/a/LiveTipsX/y", from: "/a/LiveTips", to: "/b", count: &n) as? String
    expect(kept == "/a/LiveTipsX/y" && n == 0, "PB-278: only a whole path component is rewritten")

    // 5. Review round 1 (B1): with a work folder the data root was <work>/Tools/LiveTips for every build, so a fresh
    //    Dev wrote into Prod's data. Dev opts in to its own folder in the variant file; Prod and the own build do not.
    expect(dev.dataFolder == "LiveTips-dev" && pn.dataFolder.isEmpty, "PB-278 r1: Dev has its own data folder, Prod keeps the default (\(dev.dataFolder))")
    expect(BuildVariant.from(plist: ["id": "volya", "dataFolder": "../x"])?.dataFolder == ""
           && BuildVariant.from(plist: ["id": "volya", "dataFolder": "a/b"])?.dataFolder == "", "PB-278 r1: a data folder with a path in it is ignored")
    var w = AppConfig(); w.workRoot = "/w"
    let prodRoot = w.effectiveAppRoot(appSupport: "/AS/LiveTips", dataFolder: pn.dataFolder.isEmpty ? AppConfig.defaultDataFolder : pn.dataFolder)
    let devRoot = w.effectiveAppRoot(appSupport: "/AS/LiveTips-dev", dataFolder: dev.dataFolder)
    expect(prodRoot == "/w/Tools/LiveTips" && devRoot == "/w/Tools/LiveTips-dev",
           "PB-278 r1: with a work folder Prod and the own build stay in Tools/LiveTips, Dev is in Tools/LiveTips-dev (\(prodRoot), \(devRoot))")
    var x = AppConfig(); x.workRoot = "/w"; x.appRoot = "/custom"
    expect(x.effectiveAppRoot(appSupport: "/AS", dataFolder: "LiveTips-dev") == "/custom"
           && AppConfig().effectiveAppRoot(appSupport: "/AS", dataFolder: "LiveTips-dev") == "/AS", "PB-278 r1: an explicit app folder and no work folder are as before")

    // 6. Review round 1 (B1): the carry-over copies the old data root too when it is outside the support folder
    func layout(_ name: String, appRoot: (URL) -> String?, work: Bool) {
        let base = fm.temporaryDirectory.appendingPathComponent("pb278r1-\(name)-\(UUID().uuidString)")
        defer { try? fm.removeItem(at: base) }
        let o = base.appendingPathComponent("AS/LiveTips"), nw = base.appendingPathComponent("AS/LiveTips-dev")
        let workDir = base.appendingPathComponent("work")
        try? fm.createDirectory(at: o, withIntermediateDirectories: true)
        var c: [String: Any] = ["name": "Emily"]
        if work { c["workRoot"] = workDir.path }
        if let a = appRoot(base) { c["appRoot"] = a }
        try? JSONSerialization.data(withJSONObject: c).write(to: o.appendingPathComponent("config.json"))
        let oldCfg = AppConfig.load(from: o.appendingPathComponent("config.json"))
        let oldRoot = URL(fileURLWithPath: oldCfg.effectiveAppRoot(appSupport: o.path, dataFolder: AppConfig.defaultDataFolder))
        try? fm.createDirectory(at: oldRoot.appendingPathComponent("state"), withIntermediateDirectories: true)
        try? fm.createDirectory(at: oldRoot.appendingPathComponent(".venv"), withIntermediateDirectories: true)
        try? Data("call".utf8).write(to: oldRoot.appendingPathComponent("state/call.json"))
        let before = (try? fm.subpathsOfDirectory(atPath: base.path).sorted()) ?? []
        let data = CarryOver.dataRoots(oldConfig: oldCfg, oldSupport: o.path, dataFolder: "LiveTips-dev")
        let res = try? CarryOver.copy(from: o, to: nw, data: data)
        let newCfg = AppConfig.load(from: nw.appendingPathComponent("config.json"))
        let newRoot = newCfg.effectiveAppRoot(appSupport: nw.path, dataFolder: "LiveTips-dev")
        expect(data != nil && newRoot != oldRoot.path && newRoot == data?.new, "PB-278 r1 \(name): Dev's data root is its own (\(newRoot) vs \(oldRoot.path))")
        expect(fm.fileExists(atPath: newRoot + "/state/call.json") && !fm.fileExists(atPath: newRoot + "/.venv") && res?.failed == [],
               "PB-278 r1 \(name): the call data is in Dev's data root, the runtime is not")
        let after = ((try? fm.subpathsOfDirectory(atPath: base.path).sorted()) ?? []).filter { !$0.hasPrefix("AS/LiveTips-dev") && !$0.contains("LiveTips-dev") }
        expect(after == before, "PB-278 r1 \(name): the old folders are untouched")
    }
    layout("work folder", appRoot: { _ in nil }, work: true)
    layout("app folder outside", appRoot: { $0.appendingPathComponent("code/Tools/LiveTips").path }, work: true)
    layout("app folder with a tilde", appRoot: { b in
        let home = NSHomeDirectory()
        let p = b.appendingPathComponent("code/LiveTips").path
        return p.hasPrefix(home + "/") ? "~" + String(p.dropFirst(home.count)) : p
    }, work: false)
    var tn = 0
    let tilde = CarryOver.rewritePaths("~/x/LiveTips/state", pairs: [(NSHomeDirectory() + "/x/LiveTips", "/new/LiveTips-dev")], count: &tn) as? String
    expect(tilde == "/new/LiveTips-dev/state" && tn == 1, "PB-278 r1: a path written with ~ is found and rewritten (\(tilde ?? "nil"))")
    // no work folder: the data is in the support folder, the support copy carries it (the case of section 4)
    expect(CarryOver.dataRoots(oldConfig: AppConfig(), oldSupport: "/AS/LiveTips", dataFolder: "LiveTips-dev") == nil,
           "PB-278 r1: without a work folder there is no separate data root")
    var inside = AppConfig(); inside.appRoot = "/AS/LiveTips/state"
    expect(CarryOver.dataRoots(oldConfig: inside, oldSupport: "/AS/LiveTips", dataFolder: "LiveTips-dev") == nil, "PB-278 r1: an app folder inside the old folder is carried by the support copy")
}
