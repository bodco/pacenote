import Foundation
import LiveTipsCore

// PB-308: the call page's Organization line tells the truth for a project kept on the server: what a lead can open follows
// the organization's policies, the Meeting Sheet follows share_meeting_sheets, tips are never visible; M1 keeps its text.

func sx3CheckPB308() async {
    func org(transcripts: Bool, recordings: Bool, sheets: Bool) -> PacenoteServer.Org {
        var o = PacenoteServer.Org(id: "o1", name: "Northwind", kind: "team", role: "member", plan: "enterprise")
        o.storagePolicy = OrgStoragePolicy(["share_transcripts": transcripts, "share_recordings": recordings])
        o.shareMeetingSheets = sheets
        o.visibleTo = ["team_lead"]
        return o
    }
    let on = org(transcripts: true, recordings: true, sheets: true)
    let off = org(transcripts: false, recordings: false, sheets: false)

    expect(PacenoteServer.callLineSubKeys(on, mode: .local) == ["org.line.visibleSub"]
           && PacenoteServer.callLineSubKeys(off, mode: .local) == ["org.line.visibleSub"],
           "PB-308: a project kept on this Mac keeps the old line whatever the policies say")

    let onKeys = PacenoteServer.callLineSubKeys(on, mode: .server)
    let offKeys = PacenoteServer.callLineSubKeys(off, mode: .server)
    expect(onKeys == ["org.line.srv.notesSheet", "org.line.srv.openBoth", "org.line.srv.logged", "org.line.srv.tips"],
           "PB-308: server, both policies and sheets on: transcript and recording, logged, sheet, no tips (\(onKeys))")
    expect(offKeys == ["org.line.srv.notes", "org.line.srv.openNone", "org.line.srv.tips"],
           "PB-308: server, both policies and sheets off: no transcript or recording, no sheet, no log line (\(offKeys))")
    expect(PacenoteServer.callLineSubKeys(on, mode: .serverCopy) == onKeys && PacenoteServer.callLineSubKeys(off, mode: .serverCopy) == offKeys,
           "PB-308: a server project with a copy on this Mac reads like a server project")
    expect(PacenoteServer.callLineSubKeys(org(transcripts: true, recordings: false, sheets: true), mode: .server)
           == ["org.line.srv.notesSheet", "org.line.srv.openTranscript", "org.line.srv.logged", "org.line.srv.tips"]
           && PacenoteServer.callLineSubKeys(org(transcripts: false, recordings: true, sheets: false), mode: .server)
           == ["org.line.srv.notes", "org.line.srv.openRecording", "org.line.srv.logged", "org.line.srv.tips"],
           "PB-308: one policy on names only that one")

    // wiring and strings
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: app.appendingPathComponent(f), encoding: .utf8)) ?? "" }
    let view = src("Sources/LiveTips/OrgViews.swift"), en = src("Resources/i18n/en.json"), uk = src("Resources/i18n/uk.json")
    expect(view.contains("PacenoteServer.callLineSubKeys(org, mode: sync.onServer(file) ? .server : .local)") && !view.contains("L(\"org.line.visibleSub\")"),
           "PB-308: the call page reads the line from callLineSubKeys")
    let all = ["org.line.visibleSub", "org.line.srv.notes", "org.line.srv.notesSheet", "org.line.srv.openBoth", "org.line.srv.openTranscript",
               "org.line.srv.openRecording", "org.line.srv.openNone", "org.line.srv.logged", "org.line.srv.tips"]
    expect(all.allSatisfy { en.contains("\"\($0)\":") && uk.contains("\"\($0)\":") }, "PB-308: every key of the line is in en and uk")
}
