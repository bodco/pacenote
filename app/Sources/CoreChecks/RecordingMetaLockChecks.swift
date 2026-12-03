import Foundation
import LiveTipsCore

/// PB-164 (review round 8, finding 2): a rename and the Drive upload's stamp change the same <stem>.recording.json.
/// Both go through one locked read, change and save (RecordingMeta.updateExisting), so neither writes back a snapshot
/// older than the other's change, and a missing or unreadable state is never replaced.
func recordingMetaLockPB164() {
    let fm = FileManager.default
    let dir = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb164-recmeta-\(UUID().uuidString)")
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: dir) }
    func fresh(_ name: String, parts n: Int = 1) -> String {
        let p = dir.appendingPathComponent(name + ".recording.json").path
        var m = RecordingMeta(); m.title = "Weekly sync"; m.project = "Northwind"
        for i in 0..<n {
            var part = RecordingMeta.Part(file: "a.recording-\(i).mp4", kind: "video", started: Date(timeIntervalSince1970: 1_800_000_000 + Double(i)))
            part.seconds = 60
            m.parts.append(part)
        }
        m.save(p)
        return p
    }

    // 1. The review's order: the rename read its snapshot, the upload stamped the part, then the rename saved.
    do {
        let p = fresh("stale")
        let stale = RecordingMeta.load(p)!                     // what the old rename held
        let stamped = RecordingMeta.updateExisting(p) { m in
            m.stampDrive(file: "a.recording-0.mp4", id: "drive-1", link: "https://drive.example/1", account: "mike@example.com",
                         folder: "folder-1", kind: "my_drive")
        }
        expect(stamped?.parts.first?.driveID == "drive-1", "PB-164 r8: the Drive stamp is saved")
        // the old way (a whole snapshot saved back) drops the stamp: this is the bug the locked path closes
        var old = stale; old.title = "Renamed"
        let oldPath = fresh("stale-old")
        RecordingMeta.updateExisting(oldPath) { m in m.stampDrive(file: "a.recording-0.mp4", id: "drive-1", link: "", account: "", folder: "", kind: "") }
        old.save(oldPath)
        expect(RecordingMeta.load(oldPath)?.parts.first?.driveID == "", "PB-164 r8: a stale snapshot saved back loses the stamp (the test sees the bug)")
        // the locked rename reads inside the lock: title and stamp both survive
        let renamed = RecordingMeta.updateExisting(p) { m in guard m.title != "Renamed" else { return false }; m.title = "Renamed"; return true }
        let back = RecordingMeta.load(p)
        expect(renamed?.title == "Renamed" && back?.title == "Renamed", "PB-164 r8: the rename is saved")
        expect(back?.parts.first?.driveID == "drive-1" && back?.parts.first?.driveLink == "https://drive.example/1"
               && back?.parts.first?.driveFolderID == "folder-1", "PB-164 r8: the rename keeps the upload's Drive stamp")
        expect(RecordingMeta.updateExisting(p) { m in m.title != "Renamed" } == nil, "PB-164 r8: no change writes nothing")
    }

    // 2. At the same time from two threads: every stamp and the last rename survive (fails without the lock).
    do {
        let n = 40
        let p = fresh("race", parts: n)
        let g = DispatchGroup()
        DispatchQueue.global().async(group: g) {
            for i in 0..<n {
                RecordingMeta.updateExisting(p) { m in
                    m.stampDrive(file: "a.recording-\(i).mp4", id: "id-\(i)", link: "", account: "", folder: "", kind: "")
                }
            }
        }
        DispatchQueue.global().async(group: g) {
            for k in 0..<n { RecordingMeta.updateExisting(p) { m in m.title = "Title \(k)"; return true } }
        }
        g.wait()
        let back = RecordingMeta.load(p)
        expect(back?.parts.filter { !$0.driveID.isEmpty }.count == n, "PB-164 r8: all \(n) Drive stamps survive concurrent renames")
        expect(back?.title == "Title \(n - 1)", "PB-164 r8: the last rename survives concurrent stamps")
    }

    // 3. A missing or unreadable state is never replaced (no empty meta written over it).
    do {
        let missing = dir.appendingPathComponent("missing.recording.json").path
        expect(RecordingMeta.updateExisting(missing) { m in m.title = "x"; return true } == nil && !fm.fileExists(atPath: missing)
               && !fm.fileExists(atPath: missing + ".lock"), "PB-164 r8: a missing state is not created by a rename or a stamp, nor its lock")
        let bad = dir.appendingPathComponent("bad.recording.json").path
        try? Data("{ half".utf8).write(to: URL(fileURLWithPath: bad))
        expect(RecordingMeta.updateExisting(bad) { m in m.title = "x"; return true } == nil
               && (try? String(contentsOfFile: bad, encoding: .utf8)) == "{ half", "PB-164 r8: an unreadable state is left as it is")
    }

    // 4. The app's writers of the state use the locked path only (the round 7 code saved whole snapshots).
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    for f in ["DriveRecordings.swift", "CallReassignService.swift"] {
        let text = (try? String(contentsOf: src.appendingPathComponent(f), encoding: .utf8)) ?? ""
        expect(!text.isEmpty, "PB-164 r8: \(f) is read")
        let snapshotSave = text.range(of: #"\bm[!?]?\.save\((mp|meta|RecordingFiles)"#, options: .regularExpression) != nil
        expect(!snapshotSave, "PB-164 r8: \(f) changes the recording state only through RecordingMeta.updateExisting")
    }
    let drive = (try? String(contentsOf: src.appendingPathComponent("DriveRecordings.swift"), encoding: .utf8)) ?? ""
    expect(drive.components(separatedBy: "RecordingMeta.updateExisting(").count - 1 >= 4,
           "PB-164 r8: the Drive stamp, the error, the folder reset and the rename all use the locked path")
}

/// PB-164 (review round 8, finding 3): the call page switch line the owner's measurement reads (tools/stall_report.py
/// --switches). From the click (the screen change) when the page appears within 5 s of it, else from the appearance.
func switchTimingPB164() {
    expect(SwitchTiming.ms(changed: 100.0, appeared: 100.05, shown: 100.12) == 120, "PB-164 r8: a switch counts from the click")
    expect(SwitchTiming.ms(changed: 10.0, appeared: 100.0, shown: 100.03) == 30, "PB-164 r8: an old screen change is not counted")
    expect(SwitchTiming.ms(changed: 100.0, appeared: 100.0, shown: 99.0) == 0, "PB-164 r8: never negative")
    let line = SwitchTiming.line(ms: 84, cached: false)
    expect(line == "call page: switch 84 ms" && SwitchTiming.parse(line) == 84, "PB-164 r8: the switch line and its number")
    expect(SwitchTiming.parse(SwitchTiming.line(ms: 3, cached: true)) == 3, "PB-164 r8: a cached switch keeps its number")
    // the report tool reads the same shape (its pattern in tools/stall_report.py)
    let tool = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("tools/stall_report.py")
    let py = (try? String(contentsOf: tool, encoding: .utf8)) ?? ""
    expect(py.contains("call page: switch (\\d+) ms") && py.contains("SWITCH_MS = 200") && py.contains("REST_MS = 250"),
           "PB-164 r8: stall_report.py reads the switch line with the 200 ms and 250 ms limits")
}
