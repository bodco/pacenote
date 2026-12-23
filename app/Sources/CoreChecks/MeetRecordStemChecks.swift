import Foundation
import LiveTipsCore

/// The call page's Google Meet record names the voices from the call's own transcript. The stem has to come from the
/// transcript: the path of .meet.md is in .work/ for a call in a folder, and there is no transcript there.
func meetRecordStem() {
    let fm = FileManager.default
    let tmp = NSTemporaryDirectory() + "pn-meet-stem-\(UUID().uuidString)"
    defer { try? fm.removeItem(atPath: tmp) }
    let name = "2026-12-22-1000-weekly-sync.app"
    let md = "[10:00:01] Them [S1] (en): hi\n[10:00:05] Me (en): hello\n"
    for (layout, dir) in [("folder", tmp + "/a/live/2026-12-22-weekly-sync"), ("flat", tmp + "/b/live")] {
        let file = dir + "/" + name + ".md", work = layout == "folder" ? dir + "/.work" : dir
        try? fm.createDirectory(atPath: work, withIntermediateDirectories: true)
        try? md.write(toFile: file, atomically: true, encoding: .utf8)
        // what MeetAfterCall.apply reads and writes for this stem
        let stem = CallSync.stem(file)
        let text = (try? String(contentsOfFile: stem + ".md", encoding: .utf8)) ?? ""
        expect(MeetSpeakers.match(lines: MeetSpeakers.lines(text), spoken: [], participants: ["Mike Brown"], named: [:], me: ["Emily Clark"]) == ["S1": "Mike Brown"],
               "meet record: the voice is named from the transcript (\(layout))")
        expect(CallLayout.sidecar(stem, ".meet.md") == work + "/" + name + ".meet.md"
               && CallLayout.sidecar(stem, ".speakers.json") == work + "/" + name + ".speakers.json", "meet record: the sidecars' place (\(layout))")
    }

    // The app target is not linked into CoreChecks: pin that the click passes the transcript's stem.
    let page = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips/CallPage.swift")
    let src = (try? String(contentsOf: page, encoding: .utf8)) ?? ""
    let calls = src.components(separatedBy: "MeetAfterCall.apply(").dropFirst()
    expect(calls.count == 1 && calls.allSatisfy { $0.hasPrefix("stem: stem,") } && src.contains("let stem = CallSync.stem(file), out = CallLayout.sidecar(stem, \".meet.md\")"),
           "meet record: the call page passes the transcript's stem, not one cut from the .meet.md path")
}
