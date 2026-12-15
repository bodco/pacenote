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
}
