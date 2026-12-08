import Foundation
import LiveTipsCore

/// PB-168: the search index lives under the support folder (`<support>/index/<key>`), never in the project folder.
/// The golden keys are the same as in spikes/m0/tests/test_index_location_pb168.py (recorder/src/semantic.py).
func indexLocationPB168() {
    expect(IndexLocation.key(root: "/nonexistent-pb168/Orbit Project") == "Orbit_Project-f28cb1741e67",
           "PB-168: index key matches the Python golden key")
    expect(IndexLocation.key(root: "/nonexistent-pb168/Проєкт Орбіта") == "_____________-7b5591b64d9b",
           "PB-168: non-ASCII folder name gives the Python golden key")
    let nfd = "/nonexistent-pb168/Проєкт Орбіта".decomposedStringWithCanonicalMapping
    expect(IndexLocation.key(root: nfd) == "_____________-7b5591b64d9b",
           "PB-168: NFD and NFC spellings of one path give one key")
    expect(IndexLocation.key(root: "/nonexistent-pb168/.hidden") == "hidden-8f204dedcdd5",
           "PB-168: leading dots are dropped from the folder name")
    expect(IndexLocation.key(root: "/") == "project-8a5edab28263", "PB-168: the root folder gets the name project")
    expect(IndexLocation.key(root: "/nonexistent-pb168/Orbit Project/") == "Orbit_Project-f28cb1741e67",
           "PB-168: a trailing slash does not change the key")
    expect(IndexLocation.key(root: "/tmp") == "tmp-11fe14a563f7" && IndexLocation.key(root: "/private/tmp") == "tmp-11fe14a563f7",
           "PB-168: a symlinked path resolves like Python (/tmp is /private/tmp)")
    // Same goldens as test_support_dir_follows_env in the Python test
    expect(IndexLocation.support(buildSupport: URL(fileURLWithPath: "/x/sup")) == "/x/sup",
           "PB-168: a demo support folder is used as is")
    let own = URL(fileURLWithPath: "/x/AS/" + SupportFolder.name(bundleID: "io.github.bodco.pacenote"))
    expect(IndexLocation.support(buildSupport: own) == "/x/AS/LiveTips"
           && IndexLocation.support(buildSupport: URL(fileURLWithPath: "/x/AS/LiveTips")) == "/x/AS/LiveTips",
           "PB-168: every build shares the default build's support folder for indexes")

    let fm = FileManager.default
    let tmp = (NSTemporaryDirectory() as NSString).appendingPathComponent("pb168-\(UUID().uuidString)")
    let support = (tmp as NSString).appendingPathComponent("support")
    let root = (tmp as NSString).appendingPathComponent("Orbit")
    try? fm.createDirectory(atPath: root, withIntermediateDirectories: true)
    defer { try? fm.removeItem(atPath: tmp) }
    let dir = IndexLocation.dir(support: support, root: root)
    expect(dir.hasPrefix((support as NSString).appendingPathComponent("index") + "/"), "PB-168: the index folder is under <support>/index")
    expect(!dir.hasPrefix(root + "/"), "PB-168: the index folder is never inside the project folder")
    let legacy = (root as NSString).appendingPathComponent(IndexLocation.legacyFolder)
    try? fm.createDirectory(atPath: legacy, withIntermediateDirectories: true)
    fm.createFile(atPath: (legacy as NSString).appendingPathComponent("manifest.json"), contents: Data("{}".utf8))
    expect(!IndexLocation.exists(support: support, root: root),
           "PB-168: an old .livetips-index alone does not count, so the app builds the new one once")
    try? fm.createDirectory(atPath: dir, withIntermediateDirectories: true)
    fm.createFile(atPath: (dir as NSString).appendingPathComponent("manifest.json"), contents: Data("{}".utf8))
    expect(IndexLocation.exists(support: support, root: root), "PB-168: a manifest in the new folder counts")
}

/// PB-195: a finished call's transcript and summary queue a reindex; tips, state and other service files do not.
func indexWatchPB195() {
    let call = "/w/My workspace/Outstaff clients/live/2026-12-08-outstaff-sync/"
    expect(IndexWatch.liveIndexed(call + "2026-12-08-1000-outstaff-sync.app.md"), "PB-195: a call transcript in a call folder is indexed")
    expect(IndexWatch.liveIndexed(call + "2026-12-08-1000-outstaff-sync.app.notes.md"), "PB-195: the summary of a call is indexed")
    expect(IndexWatch.liveIndexed("/w/P/live/2026-12-08-1000-x.md"), "PB-195: a flat transcript in live/ is indexed")
    expect(!IndexWatch.liveIndexed(call + "2026-12-08-1000-outstaff-sync.app.tips.jsonl"), "PB-195: tips of a call do not queue a reindex")
    expect(!IndexWatch.liveIndexed(call + "2026-12-08-1000-outstaff-sync.app.named.md"), "PB-195: a named copy is not indexed")
    expect(!IndexWatch.liveIndexed(call + "2026-12-08-1000-outstaff-sync.app.clean.md"), "PB-195: a clean copy is not indexed")
    expect(!IndexWatch.liveIndexed("/w/P/docs/plan.md"), "PB-195: a file outside live/ is not a live file")
    expect(IndexWatch.isLive("/w/P/live/x.json") && !IndexWatch.isLive("/w/P/docs/x.json"), "PB-195: live/ is told from other folders")
}
