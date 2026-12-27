import Foundation
import LiveTipsCore

/// PB-205 independent QA: edge cases of the shared system check that the developer fixture does not cover.
func systemCheckQAPB205() {
    typealias S = SystemCheck
    func p(_ err: String, signal: Int32? = 6) -> S.Probe { S.Probe(signal: signal, stderr: err) }

    // dyld wording variants for a binary built on a newer macOS than the user's
    let variant = S.classify(p("dyld: Library not loaded: x\n  Reason: built for newer macOS version (15.0) than being linked (14.4)"))
    expect(variant == .newerMacOS(needed: nil) || variant == .newerMacOS(needed: "15.0"), "PB-205 QA: 'built for newer macOS version' is a newer macOS")
    expect(S.classify(p("Referenced from: audiocap (built for macOS 15.0 which is newer than running OS)")) == .newerMacOS(needed: "15.0"),
           "PB-205 QA: the needed version is the one after 'built for macOS'")
    // empty and exit-only probes are not guessed
    expect(S.classify(S.Probe()) == .other, "PB-205 QA: an empty probe is other")
    expect(S.classify(S.Probe(exitCode: 1, stderr: "usage: audiocap")) == .other, "PB-205 QA: a usage text is other")
    expect(S.classify(S.Probe(startErrno: 2)) == .other, "PB-205 QA: ENOENT is other, not a permission")
    expect(S.classify(p("Operation not permitted", signal: nil)) == .permission, "PB-205 QA: 'operation not permitted' is a permission")

    // minimum macOS: a patch version keeps its third part; a cut header and a Java class file do not crash
    func le(_ v: UInt32) -> [UInt8] { [UInt8(v & 0xff), UInt8((v >> 8) & 0xff), UInt8((v >> 16) & 0xff), UInt8(v >> 24)] }
    let v: UInt32 = 14 << 16 | 4 << 8 | 1
    let bytes = le(0xFEEDFACF) + le(0x0100000C) + le(0) + le(2) + le(1) + le(24) + le(0) + le(0) + le(0x32) + le(24) + le(1) + le(v) + le(0) + le(0)
    expect(S.minos(ofMachO: Data(bytes)) == ["14.4.1"], "PB-205 QA: minos keeps the patch version")
    expect(S.minos(ofMachO: Data([0xCA, 0xFE, 0xBA, 0xBE, 0x00, 0x00, 0x00, 0x34])).isEmpty, "PB-205 QA: a Java class file is not a fat Mach-O")
    expect(S.minos(ofMachO: Data([0xCA, 0xFE])).isEmpty, "PB-205 QA: two bytes do not crash")
    let lying = le(0xFEEDFACF) + le(0) + le(0) + le(2) + le(4000) + le(0) + le(0) + le(0)
    expect(S.minos(ofMachO: Data(lying)).isEmpty, "PB-205 QA: a header that claims more commands than it holds is empty")

    expect(S.check(os: (12, 7), appleSilicon: true, helper: .notProbed).macOS != .ok, "PB-205 QA: 12.7 is too old")
    expect(S.check(os: (26, 0), appleSilicon: true, helper: .starts).allOK, "PB-205 QA: 26.0 passes")
    expect(S.verdict(of: S.check(os: (14, 3), appleSilicon: false, helper: .notProbed)) == "macOS too old (14.3), chip Intel, helper not probed",
           "PB-205 QA: the verdict names old macOS, Intel and 'not probed'")

    // redaction: a title in other case, a key, empty input
    var d = S.Diagnostics()
    d.privateStrings = ["Sprint Planning With Mike"]
    d.appLog = "2026-12-10 10:00:00 +0000 open sprint planning with mike\n2026-12-10 10:00:01 +0000 key sk-ant-api03-" + "ZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZ"
    let t = S.diagnosticsText(d, home: "/Users/you")
    expect(!t.lowercased().contains("sprint planning") && !t.contains("ZZZZZZZZZZZZ"), "PB-205 QA: a title in other case and a key are removed from app.log")
    expect(t.contains("0 sources, 0 calendars"), "PB-205 QA: an empty calendar prints zero counts")
    expect(t.contains("helpers (minimum macOS): none found") && t.contains("system check: not run"), "PB-205 QA: no helper found and no check run are said plainly")
    let empty = S.diagnosticsText(S.Diagnostics(), home: "/Users/you")
    expect(!empty.isEmpty && !empty.contains("\u{2014}"), "PB-205 QA: empty input still gives a text, with no em dash")
    expect(!S.safeRecorderLines("10:00:00 live-transcriber: error exit Mike said hello").contains(where: { $0.contains("Mike") }),
           "PB-205 QA: a transcriber line with error and exit is dropped")
    let afterProbe = S.safeRecorderLines("10:00:00 audio helper probe failed (rc 134)\n  dyld: Library not loaded\n  code signature invalid: missing entitlements\n  Speaker device: MacBook Pro Speakers\n  transcript: Mike said the budget is late")
    expect(afterProbe.contains(where: { $0.contains("dyld") }) && afterProbe.contains(where: { $0.contains("entitlements") })
           && afterProbe.contains(where: { $0.contains("Speaker device") }) && !afterProbe.contains(where: { $0.contains("Mike") }),
           "PB-205 round 2: stderr lines after a probe failure stay, speech-like lines among them are dropped")
    let echo = S.safeRecorderLines("10:00:01 echo: mic line dropped (same, 1.00 of its words said by the other side), 1 in this call\n10:30:00 echo: mic lines dropped in this call: 3 (misheard 1, same 2)\n10:00:02 echo: mic line dropped Mike said the budget is late\n10:00:03 transcript: Mike said hello\n10:00:04 Mike: echo: mic line dropped (same, 1.00 of its words said by the other side), 1 in this call")
    expect(echo.count == 2 && echo[0].contains("(same, 1.00") && echo[1].contains("in this call: 3")
           && !echo.contains(where: { $0.contains("Mike") }),
           "PB-434: the echo filter's lines (reason and score) stay in the system check, any other shape with words is dropped")
}
