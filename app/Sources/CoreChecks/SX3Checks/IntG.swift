import Foundation
import LiveTipsCore

// PB-122 (SX3) integration block, row PB-122-int-G: four bugs the GUI test of 17.12 saw on Pacenote Dev 5011 for a call
// of an M2 project whose local files were wiped after the server confirmed them.
// CoreChecks links LiveTipsCore only, so the app-side rules are pinned as source contracts (the sx3IntFSources pattern);
// the Core functions they lean on are asserted directly.
func sx3CheckIntG() async {
    sx3IntGWorkspacePaths()
    sx3IntGHistory()
    sx3IntGSyncRow()
    sx3IntGTranscript()
    sx3IntGRows()
    sx3IntGTexts()
}

private func src(_ name: String) -> String {
    (try? String(contentsOf: intcRepo.appendingPathComponent("app/Sources/LiveTips/" + name), encoding: .utf8)) ?? ""
}

/// The text between two markers ("" when one is missing).
private func between(_ s: String, _ a: String, _ b: String) -> String {
    guard let x = s.range(of: a), let y = s.range(of: b, range: x.upperBound..<s.endIndex) else { return "" }
    return String(s[x.lowerBound..<y.lowerBound])
}

/// BUG F: a path inside the workspace is a workspace call; `workspace-open/` next to it is not.
func sx3IntGWorkspacePaths() {
    let root = WorkspaceService.root(support: "/tmp/pn-support")
    expect(WorkspaceService.relative(root + "/orbit/live/2026-12-17-1354-weekly-sync.app.md", root: root) != nil,
           "SX3 IntG: a file under <support>/workspace/ is a workspace path")
    expect(WorkspaceService.relative("/tmp/pn-support/workspace-open/s1/f0", root: root) == nil,
           "SX3 IntG: <support>/workspace-open/ is not under the workspace")
}

/// BUG F: the disk scan keeps the history record of a call of a project on the server (or under the workspace) when its
/// local file is gone.
func sx3IntGHistory() {
    let data = src("HomeData.swift")
    let scan = between(data, "private nonisolated static func scanDisk", "private func applyScanResult")
    expect(!scan.isEmpty, "SX3 IntG: HomeData.scanDisk is found")
    expect(scan.contains("keepsWithoutFile(") && scan.contains("existing.insert(r.file)"),
           "SX3 IntG F: scanDisk keeps a server call's record although its file is gone")
    // PB-328: the rule itself lives in LiveTipsCore (CallHistoryPlaces.keepsWithoutFile, asserted in PB328Checks)
    let rule = between(data, "static func keepsWithoutFile", "private nonisolated static func scanDisk")
    expect(rule.contains("CallHistoryPlaces.keepsWithoutFile(") && rule.contains("CallSync.mode(of:"),
           "SX3 IntG F: the keep rule asks for a project on the server or a path under <support>/workspace/ (relative, not hasPrefix)")
    let root = WorkspaceService.root(support: "/tmp/pn-support")
    expect(CallHistoryPlaces.keepsWithoutFile(root + "/orbit/live/a/a.app.md", project: "Orbit", places: [], workspaceRoot: root)
           && CallHistoryPlaces.keepsWithoutFile("/p/orbit/live/a.app.md", project: "Orbit", places: [("Orbit", .server)], workspaceRoot: root)
           && !CallHistoryPlaces.keepsWithoutFile("/p/orbit/live/a.app.md", project: "Orbit", places: [("Orbit", .local)], workspaceRoot: root)
           && !CallHistoryPlaces.keepsWithoutFile("/tmp/pn-support/workspace-open/s1/a.app.md", project: "Orbit", places: [], workspaceRoot: root),
           "SX3 IntG F: a workspace path is kept, a project-folder path only while its project is on the server")
}

/// BUG E: no "Not synced yet" and no Sync now for a call whose files are on the server; Sync never runs without local files.
func sx3IntGSyncRow() {
    let svc = src("CallSyncService.swift")
    let status = between(svc, "func status(_ t: String)", "func canDelete(")
    expect(status.contains("filesWiped(t)") && status.contains(".synced("),
           "SX3 IntG E: in M2 and M3 a call with no local files shows the synced state, not waiting")
    let run = between(svc, "    func sync(_ t: String) {", "func status(_ t: String)")
    expect(run.contains("filesWiped(t)"), "SX3 IntG E: Sync never runs for a call whose files are on the server only")
    let fn = between(svc, "func filesWiped(", "func setSkip(")
    expect(fn.contains("manifestSeen") && fn.contains("onServer") && fn.contains("WorkspacePending.shared.entries") && !fn.contains("fileExists"),
           "SX3 IntG E: the wiped test reads the mode and the in-memory manifest, never the disk on the main thread")
    let row = src("ServerSyncRow.swift")
    expect(row.contains("sync.line.syncedNoTime") && row.contains("distantPast"), "SX3 IntG E: a synced call with no known time says Synced without a time")
}

/// BUG H: the Transcript tab of a call with no local file does not mount a scroll view over empty content.
func sx3IntGTranscript() {
    let page = src("CallPage.swift")
    let tab = between(page, "case \"transcript\":", "case \"sales\":")
    expect(tab.contains("transcriptOnDisk") && tab.contains("transcript.fromServer"),
           "SX3 IntG H: with no transcript on disk the tab shows loading from the server or the empty state, not the scroll view")
    expect(tab.contains("reloadToken:"), "SX3 IntG H: the transcript reloads when the server copy lands")
    let view = between(page, "struct TranscriptView: View", "// MARK: speakers (0.26.2)")
    let empty = view.range(of: "if lines.isEmpty"), scroll = view.range(of: "ScrollViewReader { proxy in")
    expect(empty != nil && scroll != nil && empty!.lowerBound < scroll!.lowerBound,
           "SX3 IntG H: a transcript with no lines is plain content, the scroll view is built only for lines")
    expect(view.contains("reloadToken") && view.contains(".onChange(of: reloadToken)"), "SX3 IntG H: TranscriptView reloads on the token")
    expect(page.contains("var transcriptOnDisk") || page.contains("transcriptOnDisk = "), "SX3 IntG H: the page model knows whether the transcript is on disk")
}

/// BUG D: a row of a server call takes its notes state and counts from a record kept while the files were readable.
func sx3IntGRows() {
    let svc = src("CallSyncService.swift")
    let store = between(svc, "final class ServerCallFacts", "// ServerCallFacts end")
    expect(!store.isEmpty, "SX3 IntG D: ServerCallFacts is found")
    expect(store.contains("BackgroundIO.workQueue") && store.contains("BackgroundIO.saveQueue"), "SX3 IntG D: the record is read and saved off the main thread")
    expect(store.contains("func learn(") && store.contains("func known("), "SX3 IntG D: learn and known")
    let past = between(src("HomeWindow.swift"), "static func facts(_ r: CallHistory.Record) -> Facts", "/// The row's context menu")
    let recent = between(src("HomeLayout.swift"), "@MainActor static func facts(_ r: CallHistory.Record)", "var body: some View")
    for (name, text) in [("PastCallRow", past), ("HomeRecentRow", recent)] {
        expect(text.contains("ServerCallFacts.shared.known("), "SX3 IntG D: \(name).facts falls back to the kept record when the local notes are gone")
        expect(!text.contains(".learn("), "SX3 IntG D: \(name).facts (a view body) never writes the record")
    }
    expect(src("HomeWindow.swift").contains("counts(decisions:") , "SX3 IntG D: counts are built from the kept numbers")
    expect(store.contains("var notes = false") && !store.contains("var line") && !store.contains("String?"),
           "SX3 IntG D: the kept record holds a flag and numbers, never a sentence of the notes")
    for (name, text) in [("PastCallRow", past), ("HomeRecentRow", recent)] {
        expect(text.contains("ServerCallFacts.shared.known(r.file)?.notes == true"), "SX3 IntG D: \(name) reads the kept notes flag")
    }
    expect(recent.contains("RecentCard.summary(r.file)") && !recent.contains("OutcomeCache.shared.summary("), "SX3 IntG D: the Recent calls row asks the one summary source")
    expect(store.contains("learnedMeanwhile"), "SX3 IntG D: a learn before the first read does not leave a partial file")
    expect(svc.contains("ServerCallFacts.shared.learnFromDisk(") && src("CallPage.swift").contains("ServerCallFacts.shared.learn("),
           "SX3 IntG D: the record is written after a sync (files readable) and whenever the call page has the files")
}

/// The new texts exist in both languages.
func sx3IntGTexts() {
    let dir = intcRepo.appendingPathComponent("app/Resources/i18n")
    for key in ["sync.line.syncedNoTime", "transcript.fromServer"] {
        for lang in ["en", "uk"] {
            let t = (try? String(contentsOf: dir.appendingPathComponent(lang + ".json"), encoding: .utf8)) ?? ""
            expect(t.contains("\"\(key)\""), "SX3 IntG: \(lang).json has \(key)")
        }
    }
}
