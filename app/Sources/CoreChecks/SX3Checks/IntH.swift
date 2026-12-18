import Foundation
import LiveTipsCore

// PB-122 (SX3) integration block, row PB-122-int-H: three bugs the GUI test of 17.12 saw on Pacenote Dev 5011 for a call
// of an M2 project whose files were uploaded, confirmed and wiped. J: Play handed the decrypted recording to Music, which
// kept a copy. K: opening the call page brought back the neighbouring call of the series too. L: the follow-up panel
// showed an OS error because the wipe removed the call under the draft.
// CoreChecks links LiveTipsCore only, so the app-side rules are pinned as source contracts (the sx3IntFSources pattern);
// the Core functions they lean on are asserted directly. The Python side is in spikes/m0/tests/test_sx3_int_h.py.
func sx3CheckIntH() async {
    sx3IntHPlayback()
    sx3IntHNeighbourCall()
    sx3IntHRestoredCopies()
    sx3IntHFollowUp()
}

private func src(_ name: String) -> String {
    (try? String(contentsOf: intcRepo.appendingPathComponent("app/Sources/" + name), encoding: .utf8)) ?? ""
}

/// BUG J: the recording plays inside Pacenote; Show in Finder is hidden for a server project whose file is gone.
func sx3IntHPlayback() {
    let m4a = "/tmp/pn/orbit/video/2026-12-17-2008-weekly-sync.recording.m4a", mp4 = "/tmp/pn/orbit/video/2026-12-17-2008-weekly-sync.recording.mp4"
    expect(RecordingPlayback.usesDefaultApp == false, "SX3 IntH: a recording is never handed to the default app")
    expect(RecordingPlayback.firstPlayable([m4a, mp4], exists: { $0 == mp4 }) == mp4, "SX3 IntH: Play takes the first part that is on disk")
    expect(RecordingPlayback.firstPlayable([m4a], exists: { _ in false }) == nil, "SX3 IntH: with no file on disk Play does nothing")
    expect(RecordingPlayback.isMedia(m4a) && RecordingPlayback.isMedia(mp4) && RecordingPlayback.isMedia("/x/a.MOV") && !RecordingPlayback.isMedia("/x/notes.md"),
           "SX3 IntH: sound and video play in Pacenote, text files do not count as media")
    expect(RecordingPlayback.showsFinder(onServer: true, onDisk: false) == false, "SX3 IntH: a wiped server call has no Show in Finder")
    expect(RecordingPlayback.showsFinder(onServer: true, onDisk: true) && RecordingPlayback.showsFinder(onServer: false, onDisk: false),
           "SX3 IntH: Show in Finder stays when the file is there, and in a project on this Mac")
    let row = src("LiveTips/RecordingRow.swift"), team = src("LiveTips/TeamTab.swift"), player = src("LiveTips/RecordingPlayer.swift")
    expect(!row.contains("NSWorkspace.shared.open(") && !row.contains("NSWorkspace.shared.openFile"), "SX3 IntH: the recording row never opens a file with the default app")
    expect(row.contains("RecordingPlayerWindow.show(path: p)") && row.contains("RecordingPlayback.showsFinder(onServer:"),
           "SX3 IntH: Play uses Pacenote's player, Show in Finder follows the rule")
    expect(team.contains("kind == \"recording\" || RecordingPlayback.isMedia(f)") && team.contains("RecordingPlayerWindow.show(path: f)"), "SX3 IntH: a colleague's opened recording plays in Pacenote too")
    expect(player.contains("AVPlayer(url:") && player.contains("player.pause()") && player.contains("windowWillClose"), "SX3 IntH: the player stops when its window closes")
}

/// BUG K: calls of one series on one day share the folder `live/<date>-<title>/`; a call page brings back only its own files.
func sx3IntHNeighbourCall() {
    let ws = "/Users/example/Library/Application Support/Pacenote/workspace/orbit"
    let a = ws + "/live/2026-12-17-weekly-sync/2026-12-17-2008-weekly-sync.app.md"
    let b = ws + "/live/2026-12-17-weekly-sync/2026-12-17-2013-weekly-sync.app.md"
    let pa = RemoteOpen.ownPrefixes(transcript: a, projectDir: ws)
    expect(pa == ["live/2026-12-17-weekly-sync/2026-12-17-2008-weekly-sync.", "video/2026-12-17-2008-weekly-sync.recording"], "SX3 IntH: the 20:08 call's paths are its own stem, not the whole folder (\(pa))")
    let items: [RemoteOpen.Item] = [
        .init(objectID: "11111111-1111-1111-1111-111111111111", kind: "transcript", relPath: "live/2026-12-17-weekly-sync/2026-12-17-2008-weekly-sync.app.md"),
        .init(objectID: "22222222-2222-2222-2222-222222222222", kind: "notes", relPath: "live/2026-12-17-weekly-sync/2026-12-17-2008-weekly-sync.app.notes.md"),
        .init(objectID: "33333333-3333-3333-3333-333333333333", kind: "work_archive", relPath: "live/2026-12-17-weekly-sync/2026-12-17-2008-weekly-sync.app.work.zip"),
        .init(objectID: "44444444-4444-4444-4444-444444444444", kind: "recording", relPath: "video/2026-12-17-2008-weekly-sync.recording.m4a"),
        .init(objectID: "55555555-5555-5555-5555-555555555555", kind: "transcript", relPath: "live/2026-12-17-weekly-sync/2026-12-17-2013-weekly-sync.app.md"),
        .init(objectID: "66666666-6666-6666-6666-666666666666", kind: "notes", relPath: "live/2026-12-17-weekly-sync/2026-12-17-2013-weekly-sync.app.notes.md"),
        .init(objectID: "77777777-7777-7777-7777-777777777777", kind: "recording", relPath: "video/2026-12-17-2013-weekly-sync.recording.m4a"),
    ]
    let own = RemoteOpen.Target.own(projectID: "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee", folder: "orbit", prefixes: pa)
    let picked = RemoteOpen.picks(items, target: own).map { String($0.item.objectID.prefix(1)) }
    expect(picked == ["1", "2", "3", "4"], "SX3 IntH: opening the 20:08 call restores its four files and nothing of the 20:13 call (\(picked))")
    let pb = RemoteOpen.ownPrefixes(transcript: b, projectDir: ws)
    let pickedB = RemoteOpen.picks(items, target: .own(projectID: "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee", folder: "orbit", prefixes: pb)).map { String($0.item.objectID.prefix(1)) }
    expect(pickedB == ["5", "6", "7"], "SX3 IntH: and the other way round (\(pickedB))")
    // a stem that is the start of another stem is not that call's file
    let longer = RemoteOpen.Item(objectID: "88888888-8888-8888-8888-888888888888", kind: "transcript", relPath: "live/2026-12-17-weekly-sync/2026-12-17-2008-weekly-sync-2.app.md")
    expect(RemoteOpen.picks([longer], target: own).isEmpty, "SX3 IntH: a call whose stem only starts with this stem is not this call")
}

/// BUG K: restored copies are `downloaded` copies of their page; the upload pass wipes the ones whose page is gone.
func sx3IntHRestoredCopies() {
    let engine = src("LiveTips/CallEngine.swift")
    let pass = engine.range(of: "func workspaceUploadPass").map { String(engine[$0.lowerBound...]) } ?? ""
    expect(pass.contains("RemoteOpen.sweepSync(root: root, runner: openRunner, keep: RemoteOpen.activeSessions())") && pass.contains("RemoteOpen.queue.async"),
           "SX3 IntH: every upload pass wipes the restored copies of pages that are gone, on the queue every open and close use")
    let sweepAt = pass.range(of: "RemoteOpen.sweepSync")?.lowerBound, uploadAt = pass.range(of: ".uploadPending")?.lowerBound
    expect(sweepAt != nil && uploadAt != nil && sweepAt! < uploadAt!, "SX3 IntH: the sweep runs before the pass uploads anything")
    // a restored copy is never a call the pass registers again (its key is open/<session>/..., not a transcript path)
    let key = "open/3f2a/orbit/live/2026-12-17-weekly-sync/2026-12-17-2008-weekly-sync.app.md"
    let entries = [key: WorkspaceService.Entry(state: "downloaded", call: key, preparedAt: 1)]
    expect(WorkspaceService.knownCalls(entries).isEmpty, "SX3 IntH: a restored copy is not registered as a call of the person")
    expect(WorkspaceService.waitingEntries(entries).isEmpty && WorkspaceService.confirmedCalls(entries).isEmpty,
           "SX3 IntH: a restored copy is neither waiting for the server nor a call the pass wipes as confirmed")
    let header = src("LiveTipsCore/RemoteOpen.swift")
    expect(header.contains("RESTORED COPY") && header.contains("never uploaded again"), "SX3 IntH: the decision is written down in RemoteOpen.swift")
}

/// BUG L: no OS message in the follow-up panel, and no wipe of the call under a draft that is being written.
func sx3IntHFollowUp() {
    expect(FollowUpErrors.transcriptMissing == "transcript_missing", "SX3 IntH: the follow-up tool's code for a wiped call")
    let after = src("LiveTips/AfterCall.swift"), engine = src("LiveTips/CallEngine.swift")
    expect(after.contains("code == FollowUpErrors.transcriptMissing ? L(\"followup.wiped\")"), "SX3 IntH: the code becomes a sentence")
    expect(!after.contains("L(\"followup.failed\", [\"err\": r[\"error\"]"), "SX3 IntH: no raw tool error goes to the panel")
    expect(after.components(separatedBy: "CallEngine.followUpInWork.insert(file)").count >= 3
           && after.components(separatedBy: "CallEngine.followUpInWork.remove(self.file)").count == 3,
           "SX3 IntH: a draft and a revision hold the call while they run and let it go when they end")
    expect(after.contains("restoreAndWrite(") && after.contains("OwnCallRestore.restoreText(file: file)") && after.contains("args.append(\"--no-stamp\")")
           && after.contains("if restored == nil {\n                    CallLanguage.writeSidecar"),
           "SX3 IntH: a draft asked after the wipe restores the call's text files, writes it once and leaves nothing in the folder")
    let restore = src("LiveTips/OwnCallRestore.swift")
    expect(restore.contains("$0.item.kind != \"recording\"") && restore.contains("RemoteOpen.close(session: session"),
           "SX3 IntH: the restore brings back text files only and every path out of it closes its session")
    let work = engine.range(of: "func workspaceAfterCallWork").map { String(engine[$0.lowerBound...].prefix(400)) } ?? ""
    expect(work.contains("!Self.followUpInWork.isEmpty"), "SX3 IntH: the upload pass does not run while a draft is being written")
    let dir = intcRepo.appendingPathComponent("app/Resources/i18n")
    for lang in ["en", "uk"] {
        let t = (try? String(contentsOf: dir.appendingPathComponent(lang + ".json"), encoding: .utf8)) ?? ""
        expect(t.contains("\"followup.wiped\""), "SX3 IntH: \(lang).json has followup.wiped")
    }
}
