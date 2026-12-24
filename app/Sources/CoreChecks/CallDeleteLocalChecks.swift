import Foundation
import LiveTipsCore

/// PB-6 T5: the call's local files by key and the move to the Trash of "Delete call…"
/// (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 Local; tests 2, 3 and 11).

/// A file manager whose Trash is a folder of the check: `trashItem` moves the item there (never the real Trash of the
/// Mac that runs the checks), throws for the paths in `failing` (a volume without a Trash), and every `removeItem`
/// is recorded so a check can prove the delete never erases.
final class FakeTrashFileManager: FileManager {
    let trashDir: String
    var failing: Set<String> = []
    var trashed: [String] = []
    var removed: [String] = []
    init(trashDir: String) {
        self.trashDir = trashDir
        super.init()
        try? FileManager.default.createDirectory(atPath: trashDir, withIntermediateDirectories: true)
    }
    override func trashItem(at url: URL, resultingItemURL outResultingURL: AutoreleasingUnsafeMutablePointer<NSURL?>?) throws {
        if failing.contains(url.path) { throw CocoaError(.featureUnsupported) }
        let dst = (trashDir as NSString).appendingPathComponent(UUID().uuidString + "-" + url.lastPathComponent)
        try FileManager.default.moveItem(atPath: url.path, toPath: dst)
        trashed.append(url.path)
    }
    override func removeItem(atPath path: String) throws { removed.append(path); try super.removeItem(atPath: path) }
    override func removeItem(at URL: URL) throws { removed.append(URL.path); try super.removeItem(at: URL) }
}

func callDeleteLocalPB6() {
    let fm = FileManager.default
    let tmp = (NSTemporaryDirectory() as NSString).appendingPathComponent("pb6-t5-\(UUID().uuidString)")
    defer { try? fm.removeItem(atPath: tmp) }
    func j(_ a: String, _ b: String) -> String { (a as NSString).appendingPathComponent(b) }
    func touch(_ p: String, _ text: String = "x") {
        try? fm.createDirectory(atPath: (p as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        fm.createFile(atPath: p, contents: Data(text.utf8))
    }
    func exists(_ p: String) -> Bool { fm.fileExists(atPath: p) }

    /// Selection and the trash run on the delete queue (never on the main thread, 4.6); the checks wait here.
    func off<T>(_ f: @escaping () -> T) -> T? {
        let sem = DispatchSemaphore(value: 0)
        var out: T?
        DeleteStore.queue.async { out = f(); sem.signal() }
        return sem.wait(timeout: .now() + 10) == .success ? out : nil
    }

    // test 2: one shared call folder (two calls the same day with the same slug, a preparation), .work/, a legacy flat
    // file of the same call, another call whose name starts with the same text, and the recordings in video/
    let acme = j(tmp, "acme")
    let live = j(acme, "live"), video = j(acme, "video")
    let folder = j(live, "2026-12-04-weekly-sync"), work = j(folder, ".work")
    let k1 = "2026-12-04-1000-weekly-sync", k2 = "2026-12-04-1500-weekly-sync", prep = "prep-2026-12-04-0900-weekly-sync"
    let t1 = j(folder, k1 + ".app.md")
    let mine = [t1, j(folder, k1 + ".md"), j(folder, k1 + ".app.notes.md"), j(work, k1 + ".app.tips.jsonl"),
                j(work, k1 + ".sync.json"), j(work, k1 + ".app.crm.json"), j(work, k1 + ".app.judge"),
                j(live, k1 + ".app.notion.json"),
                j(video, k1 + ".recording.mp4"), j(video, k1 + ".recording-2.m4a"), j(video, k1 + ".recording.json")]
    let others = [j(folder, k2 + ".app.md"), j(work, k2 + ".app.tips.jsonl"), j(folder, prep + ".sheet.md"),
                  j(work, prep + ".sheet.json"), j(live, "2026-12-04-1000-weekly-sync-2.app.md"),
                  j(video, k2 + ".recording.mp4"), j(video, k1 + "-2.recording.mp4"), j(live, "commitments.jsonl")]
    for p in mine where !p.hasSuffix(".judge") { touch(p, "call one") }
    touch(j(j(work, k1 + ".app.judge"), "judge.summary.json"), "{}")
    for p in others { touch(p) }

    expect(CallDeleteLocal.key(t1) == k1 && CallDeleteLocal.key(j(folder, k1 + ".named.md")) == k1
           && CallDeleteLocal.key(j(live, k1 + ".md")) == k1, "PB-6 T5: the call key of the transcript, its .app and .named forms")
    let sel = off { CallDeleteLocal.select(transcript: t1) } ?? nil
    expect(sel?.key == k1, "PB-6 T5: the selection is for the call's key")
    expect(Set(sel?.files ?? []) == Set(mine), "PB-6 T5: only this call's files are listed (folder, .work/, flat live/, .judge/, video/): \((sel?.files ?? []).map { ($0 as NSString).lastPathComponent })")
    expect(sel?.count == mine.count && (sel?.bytes ?? 0) > 0, "PB-6 T5: the count and size for the sheet")
    expect(sel?.folder == nil, "PB-6 T5: a call folder shared with another call or a preparation is not trashed whole")
    expect(off { CallDeleteLocal.select(transcript: j(folder, k1 + ".named.md")) }??.files.count == mine.count,
           "PB-6 T5: the .named transcript selects the same call")

    let fake = FakeTrashFileManager(trashDir: j(tmp, "Trash"))
    let r1 = off { CallDeleteLocal.trash(files: sel?.files ?? [], callKey: k1, fm: fake) }
    expect(r1 == .deleted, "PB-6 T5: the call's files went to the Trash: \(String(describing: r1))")
    expect(mine.allSatisfy { !exists($0) }, "PB-6 T5: none of this call's files is left")
    expect(others.allSatisfy(exists), "PB-6 T5: the other call, the preparation, the look-alike name and live/ files stay")
    expect(exists(folder) && exists(work) && exists(live) && exists(video), "PB-6 T5: the shared folder, live/ and video/ stay")
    expect(Set(fake.trashed) == Set(mine), "PB-6 T5: each file of a shared folder goes on its own: \(fake.trashed.count)")
    expect(fake.removed.isEmpty, "PB-6 T5: nothing is erased (no removeItem)")
    // test 9 for the local step: a second run finds nothing to move
    let r2 = off { CallDeleteLocal.trash(files: sel?.files ?? [], callKey: k1, fm: fake) }
    expect(r2 == .alreadyGone && fake.trashed.count == mine.count, "PB-6 T5: a second run is already gone and moves nothing")

    // a call folder that holds only this call goes to the Trash as one item; .DS_Store does not make it shared
    let solo = j(live, "2026-12-05-design-review"), soloWork = j(solo, ".work")
    let k3 = "2026-12-05-1100-design-review"
    let t3 = j(solo, k3 + ".app.md")
    let soloFiles = [t3, j(solo, k3 + ".app.notes.md"), j(soloWork, k3 + ".app.tips.jsonl"), j(soloWork, k3 + ".speakers.json")]
    for p in soloFiles { touch(p) }
    touch(j(solo, ".DS_Store")); touch(j(video, k3 + ".recording.mp4"))
    let sel3 = off { CallDeleteLocal.select(transcript: t3) } ?? nil
    expect(sel3?.folder == solo, "PB-6 T5: a call folder with only this call is trashed whole: \(String(describing: sel3?.folder))")
    expect(Set(sel3?.files ?? []) == Set(soloFiles + [j(video, k3 + ".recording.mp4")]), "PB-6 T5: the solo call's files are all listed")
    let fake3 = FakeTrashFileManager(trashDir: j(tmp, "Trash3"))
    let r3 = off { CallDeleteLocal.trash(files: sel3?.files ?? [], callKey: k3, fm: fake3) }
    expect(r3 == .deleted && !exists(solo), "PB-6 T5: the solo call folder is gone")
    expect(Set(fake3.trashed) == [solo, j(video, k3 + ".recording.mp4")], "PB-6 T5: the folder is one item in the Trash, the recording another: \(fake3.trashed)")
    expect(exists(live) && exists(video) && fake3.removed.isEmpty, "PB-6 T5: live/ and video/ stay, nothing erased")

    // the folder is decided again when the step runs: a preparation that arrived after the confirm keeps it
    let late = j(live, "2026-12-06-planning"), k4 = "2026-12-06-0930-planning"
    let lateFiles = [j(late, k4 + ".app.md"), j(j(late, ".work"), k4 + ".app.tips.jsonl")]
    for p in lateFiles { touch(p) }
    let sel4 = off { CallDeleteLocal.select(transcript: lateFiles[0]) } ?? nil
    expect(sel4?.folder == late, "PB-6 T5: at confirm the folder holds only this call")
    let prepLate = j(late, "prep-2026-12-06-1400-planning.sheet.md")
    touch(prepLate)
    let fake4 = FakeTrashFileManager(trashDir: j(tmp, "Trash4"))
    let r4 = off { CallDeleteLocal.trash(files: sel4?.files ?? [], callKey: k4, fm: fake4) }
    expect(r4 == .deleted && exists(late) && exists(prepLate) && lateFiles.allSatisfy { !exists($0) },
           "PB-6 T5: a folder that got another file before the run stays, only this call's files go")
    expect(!fake4.trashed.contains(late), "PB-6 T5: the shared folder itself is never trashed")

    // the flat layout: files directly in live/, never live/ itself
    let flat = j(tmp, "orbit"), flatLive = j(flat, "live")
    let k5 = "2026-11-02-1600-intro-call"
    let flatMine = [j(flatLive, k5 + ".app.md"), j(flatLive, k5 + ".app.tips.jsonl"), j(flatLive, k5 + ".app.judge")]
    touch(flatMine[0]); touch(flatMine[1]); touch(j(flatMine[2], "judge.jsonl"))
    let flatOther = j(flatLive, "2026-11-02-1700-intro-call.app.md")
    touch(flatOther)
    let sel5 = off { CallDeleteLocal.select(transcript: flatMine[0]) } ?? nil
    expect(Set(sel5?.files ?? []) == Set(flatMine) && sel5?.folder == nil, "PB-6 T5: the flat layout selects the call's files only")
    let fake5 = FakeTrashFileManager(trashDir: j(tmp, "Trash5"))
    expect(off { CallDeleteLocal.trash(files: sel5?.files ?? [], callKey: k5, fm: fake5) } == .deleted
           && exists(flatLive) && exists(flatOther) && flatMine.allSatisfy { !exists($0) },
           "PB-6 T5: the flat call goes, live/ and the other call stay")

    // a call with no files: nothing listed, the step is already gone
    let sel6 = off { CallDeleteLocal.select(transcript: j(flatLive, "2026-11-03-1000-none.app.md")) } ?? nil
    expect(sel6 != nil && sel6?.files.isEmpty == true && sel6?.folder == nil, "PB-6 T5: no files, nothing listed")
    expect(off { CallDeleteLocal.trash(files: [], callKey: "2026-11-03-1000-none", fm: fake5) } == .alreadyGone,
           "PB-6 T5: an empty list is already gone")

    // an unmounted disk: the project folder cannot be listed, so the missing files are not "already gone"
    let k7 = "2026-12-10-1000-offsite"
    let unmounted = [j(j(j(tmp, "Volumes-Backup/acme/live"), "2026-12-10-offsite"), k7 + ".app.md"),
                     j(j(tmp, "Volumes-Backup/acme/video"), k7 + ".recording.mp4")]
    expect(off { CallDeleteLocal.trash(files: unmounted, callKey: k7, fm: fake5) } == .failed(CallDeleteLocal.unreachable),
           "PB-6 T5: files on a disk that is not there are failed, never already gone")

    // a transcript outside a project's live/ is the only file taken; a file with the same base name there stays
    let downloads = j(tmp, "Downloads")
    let loose = j(downloads, "interview.md"), lookalike = j(downloads, "interview.pdf")
    touch(loose); touch(lookalike); touch(j(j(tmp, "video"), "interview.recording.mp4"))
    let sel8 = off { CallDeleteLocal.select(transcript: loose) } ?? nil
    expect(sel8?.files == [loose] && sel8?.folder == nil, "PB-6 T5: outside live/ only the transcript itself: \(sel8?.files ?? [])")

    callDeleteLocalTrashFailurePB6(tmp: tmp, off: { f in off(f) })
    callDeleteLocalSidecarsPB6(tmp: tmp)
    callDeleteLocalMainThreadPB6(tmp: tmp)
}

/// Test 11: a `trashItem` error is `failed("cannot move to the Trash")`, the rest still goes, nothing is erased, and
/// Retry with the same list finishes the job. A path in the journal that is not this call's file is never moved.
func callDeleteLocalTrashFailurePB6(tmp: String, off: (@escaping () -> DeleteStepResult) -> DeleteStepResult?) {
    let fm = FileManager.default
    func j(_ a: String, _ b: String) -> String { (a as NSString).appendingPathComponent(b) }
    let live = j(j(tmp, "nova"), "live"), video = j(j(tmp, "nova"), "video")
    let k = "2026-12-07-1000-budget-review"
    let folder = j(live, "2026-12-07-budget-review")
    let files = [j(folder, k + ".app.md"), j(j(folder, ".work"), k + ".app.tips.jsonl"), j(video, k + ".recording.mp4")]
    let other = j(folder, "2026-12-07-1600-budget-review.app.md")   // shared folder: files go one by one
    for p in files + [other] {
        try? fm.createDirectory(atPath: (p as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        fm.createFile(atPath: p, contents: Data("x".utf8))
    }
    let fake = FakeTrashFileManager(trashDir: j(tmp, "TrashFail"))
    fake.failing = [files[2]]   // the recording sits on a volume without a Trash
    let r = off { CallDeleteLocal.trash(files: files, callKey: k, fm: fake) }
    expect(r == .failed(CallDeleteLocal.noTrash), "PB-6 T5: a trashItem error is failed with the no-Trash reason: \(String(describing: r))")
    expect(fm.fileExists(atPath: files[2]) && !fm.fileExists(atPath: files[0]) && !fm.fileExists(atPath: files[1]),
           "PB-6 T5: the failing file stays, the other files still went to the Trash")
    expect(fake.removed.isEmpty, "PB-6 T5: no fallback to removeItem after a trash error")
    fake.failing = []
    expect(off { CallDeleteLocal.trash(files: files, callKey: k, fm: fake) } == .deleted && !fm.fileExists(atPath: files[2]),
           "PB-6 T5: Retry with the journal's list moves what is left")
    expect(fm.fileExists(atPath: other) && fake.removed.isEmpty, "PB-6 T5: the other call stays, nothing erased")

    // a damaged or edited journal: a path that is not this call's file is refused and stays
    let stranger = j(live, "notes-for-emily.md")
    fm.createFile(atPath: stranger, contents: Data("x".utf8))
    let rs = off { CallDeleteLocal.trash(files: [stranger, other], callKey: k, fm: fake) }
    expect(rs == .failed(CallDeleteLocal.notOfCall) && fm.fileExists(atPath: stranger) && fm.fileExists(atPath: other),
           "PB-6 T5: a path of another call or no call is never moved: \(String(describing: rs))")
    expect(off { CallDeleteLocal.trash(files: [live], callKey: k, fm: fake) } == .failed(CallDeleteLocal.notOfCall)
           && fm.fileExists(atPath: live), "PB-6 T5: live/ itself is never moved")

    // the source of the step never erases
    let src = (try? String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("LiveTipsCore/CallDeleteLocal.swift"), encoding: .utf8)) ?? ""
    expect(src.contains("trashItem(") && !src.contains("removeItem") && !src.contains("unlink("),
           "PB-6 T5: the local step uses trashItem only, never removeItem")
}

/// Test 3: every suffix the app passes to `CallLayout.sidecar` is pinned here, and a file at each of them (for the
/// `<key>` and `<key>.app` stems, in a call folder and in the flat layout) is selected. A new suffix or a new caller
/// that builds its suffix in code fails until it is listed and covered.
func callDeleteLocalSidecarsPB6(tmp: String) {
    let fm = FileManager.default
    let sources = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let pinned: Set<String> = [
        ".actions.jsonl", ".brief.md", ".brief.orig.md", ".brief.prev.md", ".cards.json", ".crm-log.json", ".crm.json",
        ".crm.md", ".deck.json", ".digest.md", ".drive.json", ".edits.jsonl", ".facts.json", ".inbox.jsonl", ".meet.md",
        ".named.md", ".notes-owed", ".notes.md", ".notion-blocks.json", ".notion.json", ".outline.json", ".phone-notes.json", ".prep.json", ".quality.json",
        ".sales.json", ".sheet-check.json", ".sheet.json", ".sheet.request.json",
        ".sheet.v\\(max(verMax + 1, curMaxVer + 1)).json", ".slides.json", ".slides.prev.json", ".speakers.json",
        ".sync.json", ".timing.jsonl", ".tips.jsonl", ".verify.json",
    ]
    // callers whose suffix is a variable, by file and site count, with the suffixes they can pass
    let dynamicSites: [String: Int] = [
        "CallEngine.swift": 8,          // the brief, cards, facts, outline, slides, deck, sheet and prompts copy; prep usage (2)
        "CallAnalysisRuns.swift": 1,    // .analysis.json (PB-15, came with main at integration)
        "Freshness.swift": 1,           // .prep-usage.json (CallUsageEvents.prepSuffix, came with main at integration)
        "CallPage.swift": 1,            // json(suffix) of the call page load: literal suffixes of the same list
        "PrepRunner.swift": 6,          // "." + runFiles
        "CallBriefSignal.swift": 1,     // .brief.md, .sheet.json
        "CallLanguage.swift": 1,        // .outlang.json
        "CallQualityEvents.swift": 1,   // .quality.json
        "PromptAdditions.swift": 1,     // .prompts.json
    ]
    let dynamicSuffixes = [".outlang.json", ".prompts.json", ".context.json", ".brief.md", ".cards.json", ".facts.json",
                           ".prep.json", ".brief.orig.md", ".brief.prev.md", ".digest.md", ".outline.json",
                           ".slides.json", ".deck.json", ".sheet.json", ".quality.json", ".analysis.json", ".prep-usage.json"]

    var found: Set<String> = [], dynamic: [String: Int] = [:]
    let lit = try? NSRegularExpression(pattern: #""([^"]*)"\s*$"#)
    // every Swift file of the app and of the local packages, at any depth, except these checks
    let repo = sources.deletingLastPathComponent().deletingLastPathComponent()
    var swiftFiles: [URL] = []
    for r in [sources, repo.appendingPathComponent("Packages")] {
        for case let rel as String in fm.enumerator(atPath: r.path)?.allObjects ?? []
        where rel.hasSuffix(".swift") && !rel.hasPrefix("CoreChecks/") && !rel.contains("/.build/") && !rel.hasPrefix(".build/") {
            swiftFiles.append(r.appendingPathComponent(rel))
        }
    }
    var scanned = 0
    for url in swiftFiles.sorted(by: { $0.path < $1.path }) {
        let n = url.lastPathComponent
        do {
            guard let s = try? String(contentsOf: url, encoding: .utf8) else { continue }
            scanned += 1
            let chars = Array(s.utf16)
            let token = Array("CallLayout.sidecar(".utf16)
            var i = 0
            while i + token.count <= chars.count {
                guard Array(chars[i..<i + token.count]) == token else { i += 1; continue }
                var k = i + token.count, depth = 1
                while k < chars.count && depth > 0 {
                    if chars[k] == 40 { depth += 1 } else if chars[k] == 41 { depth -= 1 }
                    k += 1
                }
                let args = String(utf16CodeUnits: Array(chars[(i + token.count)..<(k - 1)]), count: k - 1 - i - token.count)
                    .trimmingCharacters(in: .whitespacesAndNewlines)
                let ns = args as NSString
                if let m = lit?.firstMatch(in: args, range: NSRange(location: 0, length: ns.length)) {
                    found.insert(ns.substring(with: m.range(at: 1)))
                } else {
                    dynamic[n, default: 0] += 1
                }
                i = k
            }
        }
    }
    expect(scanned > 20, "PB-6 T5: the app sources are readable for the sidecar scan")
    expect(found == pinned, "PB-6 T5: the sidecar suffixes are pinned (a new one must be covered and listed): new \(found.subtracting(pinned).sorted()), gone \(pinned.subtracting(found).sorted())")
    expect(dynamic == dynamicSites, "PB-6 T5: the callers that build a suffix in code are pinned: \(dynamic.sorted { $0.key < $1.key })")

    // every suffix (the interpolated sheet version as a number) is a file of the call in both layouts
    let all = Set(pinned.map { $0.replacingOccurrences(of: "\\(max(verMax + 1, curMaxVer + 1))", with: "3") } + dynamicSuffixes)
    expect(all.allSatisfy { $0.hasPrefix(".") }, "PB-6 T5: every sidecar suffix starts with a dot (the key rule depends on it)")
    func j(_ a: String, _ b: String) -> String { (a as NSString).appendingPathComponent(b) }
    for (layout, k) in [("folder", "2026-12-08-1000-sidecar-check"), ("flat", "2026-12-08-1100-sidecar-flat")] {
        let live = j(j(tmp, "sidecars-" + layout), "live")
        let dir = layout == "folder" ? j(live, "2026-12-08-sidecar-check") : live
        let transcript = j(dir, k + ".app.md")
        var made: Set<String> = []
        for stem in [j(dir, k), j(dir, k + ".app")] {
            for sfx in all {
                let p = CallLayout.sidecar(stem, sfx)
                try? fm.createDirectory(atPath: (p as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
                fm.createFile(atPath: p, contents: Data("x".utf8))
                made.insert(p)
            }
        }
        made.insert(transcript); fm.createFile(atPath: transcript, contents: Data("x".utf8))
        let sem = DispatchSemaphore(value: 0)
        var sel: CallLocalFiles?
        DeleteStore.queue.async { sel = CallDeleteLocal.select(transcript: transcript); sem.signal() }
        _ = sem.wait(timeout: .now() + 10)
        let missed = made.subtracting(sel?.files ?? [])
        expect(missed.isEmpty, "PB-6 T5: every sidecar is selected in the \(layout) layout, missed \(missed.map { ($0 as NSString).lastPathComponent }.sorted())")
    }
}

/// Test 12 for T5 (4.6): selection and the trash never run on the main thread, and the guard sees the trash call.
func callDeleteLocalMainThreadPB6(tmp: String) {
    let fm = FileManager.default
    let dir = (tmp as NSString).appendingPathComponent("main/live/2026-12-09-main-thread")
    let k = "2026-12-09-1000-main-thread"
    let t = (dir as NSString).appendingPathComponent(k + ".app.md")
    try? fm.createDirectory(atPath: dir, withIntermediateDirectories: true)
    fm.createFile(atPath: t, contents: Data("x".utf8))
    let fake = FakeTrashFileManager(trashDir: (tmp as NSString).appendingPathComponent("TrashMain"))
    expect(Thread.isMainThread && CallDeleteLocal.select(transcript: t, fm: fake) == nil, "PB-6 T5: no selection on the main thread")
    expect(CallDeleteLocal.trash(files: [t], callKey: k, fm: fake).isFailed && fake.trashed.isEmpty && fm.fileExists(atPath: t),
           "PB-6 T5: no trash on the main thread")

    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let tree = MainThreadCallGraph.sources(root: src)
    let decls = MainThreadCallGraph.index(sources: tree)
    func label(_ d: MainThreadCallGraph.Decl) -> String { (d.owner.isEmpty ? "" : d.owner + ".") + d.name }
    let mv = decls.filter { label($0) == "CallDeleteLocal.moveToTrash" && !$0.nested }
    expect(!mv.isEmpty && mv.allSatisfy { MainThreadCallGraph.touchesDisk($0) != nil },
           "PB-6 T5: the main-thread guard sees trashItem as file access")
    let entries: Set<String> = ["CallDeleteLocal.select", "CallDeleteLocal.trash"]
    for name in entries { expect(decls.contains { label($0) == name && !$0.nested }, "PB-6 T5: the guard indexes \(name)") }
    for h in MainThreadCallGraph.hits(sources: tree, roots: entries) {
        expect(false, "PB-6 T5: \(h.root) touches the file system on the main thread: \(h.path)")
    }
    let core = tree.filter { $0.0.hasSuffix("/CallDeleteLocal.swift") }
    expect(core.count == 1, "PB-6 T5: CallDeleteLocal.swift is in the guard's tree")
    func roots(_ code: String) -> Set<String> {
        Set(MainThreadCallGraph.hits(sources: core + [("LiveTips/HomeLocalFixture.swift", code)]).map { String($0.root.split(separator: " ").first ?? "") })
    }
    expect(roots("@MainActor final class HomeLocalA {\n    func go(_ m: FileManager) { try? CallDeleteLocal.moveToTrash(\"/x\", fm: m) }\n}") == ["HomeLocalA.go"],
           "PB-6 T5: a trash on the main thread of a surface is caught")
    expect(roots("@MainActor final class HomeLocalB {\n    func go(_ m: FileManager) { _ = CallDeleteLocal.trash(files: [], callKey: \"k\", fm: m) }\n}").isEmpty,
           "PB-6 T5: the step's entry point refuses on the main thread before any file access")
}
