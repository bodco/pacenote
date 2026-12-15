import Foundation
import LiveTipsCore

// PB-122 (SX3): the CoreChecks of app-T7 migration UI and cloud-folder detection (spec 8.2, 4.6; breakdown 2.5, 3.1).
// Failing first: a folder under a cloud path is reported synced and never offered for local delete. The home folder is
// a placeholder (`/Users/example`); the attribute probe is a table, so nothing here reads this Mac's folders, except the
// last check, which uses a fresh temporary folder.
func sx3CheckT7() async {
    sx3T7CloudPathsNeverDelete()
    sx3T7Attribute()
    sx3T7FailClosed()
    sx3T7Screen()
    sx3T7Live()
}

private let t7Home = "/Users/example"
private func t7Plain(_ path: String) -> CloudFolder.Attribute { .none }

private let t7Dry = MigrationDryRun(files: 120, bytes: 2_400_000_000, recordingBytes: 2_100_000_000,
                                    excluded: [MigrationExcludedRule(rule: "aws-logs/", files: 3, bytes: 3_000), MigrationExcludedRule(rule: "*.zip", files: 1, bytes: 60_000_000)],
                                    removeFiles: 80, removeBytes: 2_200_000_000)
private let t7Plan = MigrationDeletePlan(confirmCount: 80, confirmBytes: 2_200_000_000, planId: "plan-1")

/// The row's failing-first check: every known cloud path is synced, and neither the dry run nor the delete step offers a
/// local delete there, in M2 (and never in M3).
func sx3T7CloudPathsNeverDelete() {
    let cloud: [(String, CloudFolder.Kind)] = [
        ("/Users/example/Library/CloudStorage/GoogleDrive-mike@example.com/My Drive/Pacenote/Orbit", .googleDrive),
        ("/Users/example/Library/CloudStorage/GoogleDrive-mike@example.com/Shared drives/Pacenote Team/Northwind Sales", .googleDrive),
        ("/Users/example/Library/CloudStorage/OneDrive-Personal/Projects/Orbit", .oneDrive),
        ("/Users/example/Library/CloudStorage/Dropbox/Orbit", .dropbox),
        ("/Users/example/Library/CloudStorage/Box-Box/Orbit", .fileProvider),
        ("/Users/example/Library/Mobile Documents/com~apple~CloudDocs/Orbit", .iCloud),
        ("/Volumes/GoogleDrive/My Drive/Orbit", .googleDrive),
        ("/Volumes/GoogleDrive-emily@example.com/Shared drives/Orbit", .googleDrive),
        ("/Users/example/Google Drive/Orbit", .googleDrive),
        ("/Users/example/Dropbox/Orbit", .dropbox),
        ("/Users/example/OneDrive - Northwind/Orbit", .oneDrive),
        ("/Users/example/library/cloudstorage/googledrive-mike@example.com/My Drive/Orbit", .googleDrive),   // case-insensitive volume
        ("/Users/example/Library/CloudStorage/GoogleDrive-mike@example.com/My Drive/Orbit/../Beta/", .googleDrive),
    ]
    for (path, kind) in cloud {
        let v = CloudFolder.verdict(path: path, resolved: path, home: t7Home, attribute: t7Plain)
        expect(v == .synced(kind), "SX3 T7: \(path) is synced (\(kind.rawValue)), got \(v)")
        expect(!v.mayDeleteLocally, "SX3 T7: no local delete under \(path)")
        let s = StorageMigrationScreen(project: "Orbit", target: .server, folder: v, dryRun: t7Dry)
        expect(s.removeAfter == nil && s.deleteOffer(t7Plan) == nil && !s.removesLocally,
               "SX3 T7: M2 under \(path) never offers a local delete")
        expect(s.confirmation?.key != "storage.toServer.m", "SX3 T7: M2 under \(path) never shows the removal text")
        expect(s.cloudNotice == MigrationText("storage.migrate.cloudFolder"), "SX3 T7: M2 under \(path) tells the person once")
    }
    // a link: the project folder looks plain, its real path is in Drive
    let link = CloudFolder.verdict(path: "/Users/example/Projects/Orbit",
                                   resolved: "/Users/example/Library/CloudStorage/GoogleDrive-mike@example.com/My Drive/Orbit",
                                   home: t7Home, attribute: t7Plain)
    expect(link == .synced(.googleDrive), "SX3 T7: a link into a cloud folder is synced")
    // a file of a plain project folder that sits in a synced subfolder (by its real path) keeps the whole verdict synced
    let root = CloudFolder.verdict(path: "/Users/example/Projects/Orbit", resolved: "/Users/example/Projects/Orbit", home: t7Home, attribute: t7Plain)
    let file = CloudFolder.verdict(path: "/Users/example/Projects/Orbit/live/a.txt", resolved: "/Users/example/Dropbox/a.txt", home: t7Home, attribute: t7Plain)
    expect(CloudFolder.combine([root, file]) == .synced(.dropbox), "SX3 T7: a synced file makes the folder answer synced")

    // plain local folders: not synced, and M2 offers the delete there
    for path in ["/Users/example/Projects/Orbit", "/Users/example/Documents/Pacenote/Orbit", "/Users/example/Library/Application Support/Pacenote/Orbit",
                 "/Users/example/Library/CloudStorageNotes/Orbit", "/Users/example/My Drives/Orbit", "/Volumes/Work/Orbit",
                 "/Users/example/Library/CloudStorage"] {
        let v = CloudFolder.verdict(path: path, resolved: path, home: t7Home, attribute: t7Plain)
        expect(v == .notSynced && v.mayDeleteLocally, "SX3 T7: \(path) is a plain local folder, got \(v)")
    }
    let plain = StorageMigrationScreen(project: "Orbit", target: .server, folder: .notSynced, dryRun: t7Dry)
    expect(plain.removeAfter == MigrationText("storage.migrate.removeAfter", ["n": "80", "size": StorageMigrationScreen.size(2_200_000_000)]),
           "SX3 T7: M2 in a plain folder lists the count and size that will be removed")
    expect(plain.deleteOffer(t7Plan) == MigrationDeleteOffer(count: 80, bytes: 2_200_000_000, planId: "plan-1"), "SX3 T7: M2 in a plain folder offers the one confirmation")
    expect(plain.cloudNotice == nil, "SX3 T7: no synced notice for a plain folder")
    // M3 never removes, wherever the folder is
    for v in [CloudFolder.Verdict.notSynced, .synced(.iCloud), .unknown] {
        let m3 = StorageMigrationScreen(project: "Orbit", target: .serverCopy, folder: v, dryRun: t7Dry)
        expect(m3.removeAfter == nil && m3.deleteOffer(t7Plan) == nil, "SX3 T7: M3 never offers a local delete (\(v))")
    }
}

/// The File Provider attribute and the iCloud flag: a folder at an ordinary path (iCloud Desktop and Documents, a
/// provider mounted elsewhere) is synced when it or a folder above it carries them.
func sx3T7Attribute() {
    let desktop = "/Users/example/Desktop"
    let icloud = CloudFolder.verdict(path: desktop + "/Orbit", resolved: desktop + "/Orbit", home: t7Home) { $0 == desktop ? .ubiquitous : .none }
    expect(icloud == .synced(.iCloud) && !icloud.mayDeleteLocally, "SX3 T7: a folder inside iCloud Desktop and Documents is synced")
    let fp = CloudFolder.verdict(path: "/Volumes/Sync/Team/Orbit", resolved: "/Volumes/Sync/Team/Orbit", home: t7Home) { $0 == "/Volumes/Sync" ? .fileProvider : .none }
    expect(fp == .synced(.fileProvider), "SX3 T7: a File Provider attribute above the folder makes it synced")
    var asked: [String] = []
    _ = CloudFolder.verdict(path: "/Users/example/Projects/Orbit", resolved: "/Users/example/Projects/Orbit", home: t7Home) { asked.append($0); return .none }
    expect(asked.contains("/Users/example/Projects/Orbit") && asked.contains("/Users/example/Projects") && !asked.contains("/"),
           "SX3 T7: the folder and every folder above it are asked, not the root")
    let s = StorageMigrationScreen(project: "Orbit", target: .server, folder: fp, dryRun: t7Dry)
    expect(s.deleteOffer(t7Plan) == nil && s.removeAfter == nil, "SX3 T7: a File Provider folder never gets the delete offer")
}

/// Unknown is never plain: an unreadable folder, a path that cannot be resolved or a relative path.
func sx3T7FailClosed() {
    let p = "/Users/example/Projects/Orbit"
    let unreadable = CloudFolder.verdict(path: p, resolved: p, home: t7Home) { $0 == p ? .unreadable : .none }
    expect(unreadable == .unknown && !unreadable.mayDeleteLocally, "SX3 T7: an unreadable attribute is unknown, no delete")
    expect(CloudFolder.verdict(path: p, resolved: nil, home: t7Home, attribute: t7Plain) == .unknown, "SX3 T7: no real path is unknown")
    expect(CloudFolder.verdict(path: "Projects/Orbit", resolved: "Projects/Orbit", home: t7Home, attribute: t7Plain) == .unknown
           && CloudFolder.verdict(path: "", resolved: "", home: t7Home, attribute: t7Plain) == .unknown, "SX3 T7: a relative or empty path is unknown")
    // a positive find wins over an unreadable folder further up
    let mixed = CloudFolder.verdict(path: "/Users/example/Dropbox/Orbit", resolved: nil, home: t7Home) { _ in .unreadable }
    expect(mixed == .synced(.dropbox), "SX3 T7: a known cloud path is synced even when the attribute cannot be read")
    expect(CloudFolder.combine([]) == .unknown && CloudFolder.combine([.notSynced, .unknown]) == .unknown
           && CloudFolder.combine([.notSynced, .notSynced]) == .notSynced && CloudFolder.combine([.unknown, .synced(.iCloud)]) == .synced(.iCloud),
           "SX3 T7: combine: synced wins, then unknown, plain only when all are plain")
    let s = StorageMigrationScreen(project: "Orbit", target: .server, folder: .unknown, dryRun: t7Dry)
    expect(s.removeAfter == nil && s.deleteOffer(t7Plan) == nil && s.confirmation == nil && s.cloudNotice == nil,
           "SX3 T7: an unknown folder: no delete, no removal text, and it is not called synced")
}

/// The dry run, the two confirmation texts, progress and the pause states.
func sx3T7Screen() {
    let m2 = StorageMigrationScreen(project: "Orbit", target: .server, folder: .notSynced, dryRun: t7Dry)
    let size = StorageMigrationScreen.size
    expect(m2.title.key == "storage.migrate.dryRun.title" && m2.subtitle.key == "storage.migrate.dryRun.sub", "SX3 T7: the dry-run title and line")
    expect(m2.summary == MigrationText("storage.migrate.summary", ["size": size(2_400_000_000), "rec": size(2_100_000_000), "n": "120"]),
           "SX3 T7: the summary has the size, the recordings and the count")
    expect(m2.excluded == MigrationText("storage.migrate.excluded", ["n": "4", "size": size(60_003_000)]), "SX3 T7: the excluded files of all rules")
    expect(StorageMigrationScreen(project: "Orbit", target: .server, folder: .notSynced, dryRun: MigrationDryRun(files: 1, bytes: 1, recordingBytes: 0)).excluded == nil,
           "SX3 T7: no excluded line when no rule leaves anything out")
    expect(!size(0).lowercased().contains("zero"), "SX3 T7: zero bytes reads as a number")
    // the two confirmation texts (4.6): M2 in a plain folder and M3
    expect(m2.confirmation == MigrationText("storage.toServer.m", ["n": "120", "size": size(2_400_000_000)]), "SX3 T7: M2 asks with storage.toServer.m")
    let m3 = StorageMigrationScreen(project: "Orbit", target: .serverCopy, folder: .notSynced, dryRun: t7Dry)
    expect(m3.confirmation == MigrationText("storage.toCopy.m", ["n": "120", "size": size(2_400_000_000)]), "SX3 T7: M3 asks with storage.toCopy.m")
    let m3cloud = StorageMigrationScreen(project: "Orbit", target: .serverCopy, folder: .synced(.googleDrive), dryRun: t7Dry)
    expect(m3cloud.confirmation?.key == "storage.toCopy.m" && m3cloud.cloudNotice == MigrationText("storage.m3.syncedFolder"),
           "SX3 T7: M3 in Drive: the copy text and the shared-copy notice")
    expect(StorageMigrationScreen(project: "Orbit", target: .local, folder: .notSynced, dryRun: t7Dry).confirmation == nil
           && !StorageMigrationScreen(project: "Orbit", target: .local, folder: .notSynced, dryRun: t7Dry).canStart, "SX3 T7: nothing to confirm for M1")
    // the delete step follows the engine plan: no plan id, a blocker or nothing to remove offers nothing
    expect(m2.deleteOffer(MigrationDeletePlan(confirmCount: 80, confirmBytes: 1, planId: nil)) == nil
           && m2.deleteOffer(MigrationDeletePlan(confirmCount: 80, confirmBytes: 1, planId: "")) == nil
           && m2.deleteOffer(MigrationDeletePlan(confirmCount: 0, confirmBytes: 0, planId: "p")) == nil
           && m2.deleteOffer(MigrationDeletePlan(confirmCount: 80, confirmBytes: 1, planId: "p", blockers: ["not_flipped"])) == nil,
           "SX3 T7: no delete offer without a plan id, with a blocker or with nothing to remove")
    expect(StorageMigrationScreen(project: "Orbit", target: .server, folder: .notSynced,
                                  dryRun: MigrationDryRun(files: 2, bytes: 2, recordingBytes: 0, removeFiles: 0)).removeAfter == nil,
           "SX3 T7: no removal line when nothing would be removed")

    // start, progress, pause states, resume
    expect(m2.canStart && m2.progress == nil && m2.fraction == 0, "SX3 T7: the dry run can start and shows no progress")
    expect(!StorageMigrationScreen(project: "Orbit", target: .server, folder: .notSynced, dryRun: MigrationDryRun(files: 0, bytes: 0, recordingBytes: 0)).canStart,
           "SX3 T7: nothing to move, no start")
    var run = m2
    run.phase = .running(done: 30, total: 120, fraction: 0.4)
    expect(run.progress == MigrationText("storage.migrate.progress", ["done": "30", "n": "120"]) && abs(run.fraction - 0.4) < 1e-9 && !run.canStart && !run.canResume,
           "SX3 T7: running shows moved of total")
    run.phase = .running(done: 1, total: 1, fraction: 7)
    expect(run.fraction == 1, "SX3 T7: the fraction is capped")
    for (word, key, resumable) in [("call", "storage.migrate.paused.call", false), ("battery", "storage.migrate.paused.battery", true),
                                   ("metered", "storage.migrate.paused.metered", true), ("weird", "storage.migrate.paused.call", false)] {
        run.phase = .paused(reason: word, done: 30, total: 120)
        expect(run.progress?.key == key && run.canResume == resumable && run.pausedProgress == MigrationText("storage.migrate.progress", ["done": "30", "n": "120"]),
               "SX3 T7: paused (\(word)) shows \(key), resume \(resumable)")
        expect(abs(run.fraction - 0.25) < 1e-9, "SX3 T7: a pause keeps the bar where it was")
    }
    run.phase = .done
    expect(run.progress == nil && run.fraction == 1 && !run.canResume, "SX3 T7: done")
    run.phase = .failed("exited 9")
    expect(run.progress == nil && !run.canStart, "SX3 T7: failed shows no progress line")
    // every key the screen can show exists (app-T1 owns them)
    var keys = ["storage.migrate.dryRun.title", "storage.migrate.dryRun.sub", "storage.migrate.summary", "storage.migrate.excluded",
                "storage.migrate.removeAfter", "storage.migrate.cloudFolder", "storage.m3.syncedFolder", "storage.toServer.m", "storage.toCopy.m",
                "storage.migrate.start", "storage.migrate.progress", "storage.migrate.resume"]
    keys += StorageMigrationScreen.pauseReasons.map { "storage.migrate.paused." + $0 }
    let i18n = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("Resources/i18n")
    for lang in ["en", "uk"] {
        let d = (try? Data(contentsOf: i18n.appendingPathComponent(lang + ".json"))).flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
        let missing = keys.filter { (d[$0] as? String)?.isEmpty != false }
        expect(missing.isEmpty, "SX3 T7: the migration keys exist in \(lang).json (missing: \(missing))")
    }
}

/// The live probe on a fresh temporary folder: plain, a link to it resolves, and a missing folder is unknown.
func sx3T7Live() {
    let fm = FileManager.default
    let base = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("sx3-t7-\(UUID().uuidString)")
    let dir = base.appendingPathComponent("Orbit")
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: base) }
    let file = dir.appendingPathComponent("notes.md")
    try? Data("x".utf8).write(to: file)
    let v = CloudFolder.live(folder: dir.path, file: file.path, home: t7Home)
    expect(v == .notSynced, "SX3 T7: a fresh temporary folder is plain (got \(v))")
    expect(CloudFolder.live(folder: base.appendingPathComponent("missing").path, home: t7Home) == .unknown, "SX3 T7: a missing folder is unknown")
    let link = base.appendingPathComponent("link")
    try? fm.createSymbolicLink(at: link, withDestinationURL: dir)
    expect(CloudFolder.realPath(link.path) == CloudFolder.realPath(dir.path) && CloudFolder.realPath(dir.path) != nil, "SX3 T7: a link resolves to its folder")
}
