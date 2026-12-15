import Foundation
import LiveTipsCore

/// PB-205 (0.32.0 S2): the shared system check. The stderr samples are the wording dyld and AMFI use (reconstructed from
/// the documented messages, not captured on a Mac that failed: the matching is loose on purpose and case-insensitive).
func systemCheckPB205() {
    typealias S = SystemCheck
    func probe(_ err: String, signal: Int32? = 6, errno: Int32? = nil) -> S.Probe { S.Probe(signal: signal, startErrno: errno, stderr: err) }

    // a binary built for a newer macOS: dyld says so and aborts (SIGABRT)
    let dyld = "dyld[512]: Library not loaded: /System/Library/Frameworks/ScreenCaptureKit.framework/ScreenCaptureKit\n  Referenced from: <ABC> /Users/you/Library/Application Support/Pacenote/bin/audiocap (built for macOS 15.0 which is newer than running OS)\n  Reason: tried: ..."
    expect(S.classify(probe(dyld)) == .newerMacOS(needed: "15.0"), "PB-205: dyld 'built for macOS 15.0 which is newer than running OS' is a newer macOS, naming 15.0")
    expect(S.classify(probe("dyld: Symbol not found: _OBJC_CLASS_$_SCContentFilter\n  Referenced from: audiocap\n  Expected in: ScreenCaptureKit")) == .newerMacOS(needed: nil),
           "PB-205: a symbol the older macOS lacks is a newer macOS too")
    expect(S.classify(probe("DYLD: BUILT FOR MACOS 26.0 WHICH IS NEWER THAN RUNNING OS")) == .newerMacOS(needed: "26.0"), "PB-205: case does not matter")
    // signature: AMFI text, the codesign wording, and the silent SIGKILL
    expect(S.classify(probe("AMFI: code signature validation failed.", signal: 9)) == .signature, "PB-205: AMFI is a signature problem")
    expect(S.classify(probe("audiocap: code signature invalid", signal: 9)) == .signature, "PB-205: 'code signature' is a signature problem")
    expect(S.classify(probe("", signal: 9)) == .signature, "PB-205: SIGKILL with no text is how macOS refuses a signature")
    expect(S.classify(probe("", signal: 6)) == .other, "PB-205: an abort with no text is not guessed")
    // permission: the file cannot be started
    expect(S.classify(S.Probe(startErrno: 13)) == .permission, "PB-205: EACCES is a permission problem")
    expect(S.classify(S.Probe(startErrno: 1)) == .permission, "PB-205: EPERM is a permission problem")
    expect(S.classify(probe("zsh: permission denied: audiocap", signal: nil)) == .permission, "PB-205: 'permission denied' text")
    // the order: a newer-macOS text wins over a kill by SIGKILL
    expect(S.classify(probe(dyld, signal: 9)) == .newerMacOS(needed: "15.0"), "PB-205: the text beats the signal")
    expect(S.classify(probe("something unrelated", signal: 11)) == .other, "PB-205: everything else is other")

    // this Mac against the supported range
    expect(S.check(os: (14, 3), appleSilicon: true, helper: .notProbed).macOS == .macOSTooOld(have: "14.3"), "PB-205: macOS 14.3 is too old")
    expect(S.check(os: (14, 4), appleSilicon: true, helper: .starts).allOK, "PB-205: macOS 14.4 on Apple Silicon passes")
    expect(S.check(os: (15, 0), appleSilicon: true, helper: .starts).allOK && S.check(os: (13, 6), appleSilicon: true, helper: .starts).macOS != .ok,
           "PB-205: newer passes, 13.6 does not")
    expect(S.check(os: (15, 0), appleSilicon: false, helper: .starts).chip == .intel && !S.check(os: (15, 0), appleSilicon: false, helper: .starts).allOK,
           "PB-205: Intel fails")
    let bad = S.check(os: (14, 4), appleSilicon: true, helper: .failed(.signature))
    expect(bad.helper == .helper(.signature) && !bad.allOK, "PB-205: a helper that does not start fails the check")
    expect(S.check(os: (14, 4), appleSilicon: true, helper: .notProbed).allOK, "PB-205: a helper not probed does not fail the check")

    // minos from the Mach-O bytes: a thin file, an LC_VERSION_MIN_MACOSX file, a fat file
    func le(_ v: UInt32) -> [UInt8] { [UInt8(v & 0xff), UInt8((v >> 8) & 0xff), UInt8((v >> 16) & 0xff), UInt8(v >> 24)] }
    func be(_ v: UInt32) -> [UInt8] { le(v).reversed() }
    func thin(cmd: UInt32, platform: UInt32 = 1, minos: UInt32) -> [UInt8] {
        var b = le(0xFEEDFACF) + le(0x0100000C) + le(0) + le(2) + le(1) + le(cmd == 0x32 ? 24 : 16) + le(0) + le(0)
        if cmd == 0x32 { b += le(0x32) + le(24) + le(platform) + le(minos) + le(0) + le(0) }
        else { b += le(0x24) + le(16) + le(minos) + le(0) }
        return b
    }
    let v144: UInt32 = 14 << 16 | 4 << 8, v150: UInt32 = 15 << 16
    expect(S.minos(ofMachO: Data(thin(cmd: 0x32, minos: v144))) == ["14.4"], "PB-205: minos from LC_BUILD_VERSION")
    expect(S.minos(ofMachO: Data(thin(cmd: 0x24, minos: v150))) == ["15.0"], "PB-205: minos from LC_VERSION_MIN_MACOSX")
    expect(S.minos(ofMachO: Data(thin(cmd: 0x32, platform: 2, minos: v150))) == [], "PB-205: an iOS build is not a macOS minimum")
    let a = thin(cmd: 0x32, minos: v144), b = thin(cmd: 0x32, minos: v150 | 1)
    let off1 = 64, off2 = 64 + a.count + 16
    var fat = be(0xCAFEBABE) + be(2)
    fat += be(0x0100000C) + be(0) + be(UInt32(off1)) + be(UInt32(a.count)) + be(4)
    fat += be(0x01000007) + be(3) + be(UInt32(off2)) + be(UInt32(b.count)) + be(4)
    fat += [UInt8](repeating: 0, count: off1 - fat.count) + a + [UInt8](repeating: 0, count: off2 - off1 - a.count) + b
    expect(S.minos(ofMachO: Data(fat)) == ["14.4", "15.0.1"], "PB-205: minos of every slice of a fat file: \(S.minos(ofMachO: Data(fat)))")
    expect(S.minos(ofMachO: Data("#!/bin/bash\necho hi".utf8)).isEmpty && S.minos(ofMachO: Data()).isEmpty, "PB-205: a script or an empty file has no minos")
    expect(S.minos(ofMachO: Data(Array(thin(cmd: 0x32, minos: v144).prefix(40)))).isEmpty, "PB-205: a cut file does not crash")
    expect(S.isNewer("15.0", than: "14.4") && !S.isNewer("14.4", than: "14.4") && !S.isNewer("14.4", than: "14.4.1") && S.isNewer("14.10", than: "14.4"),
           "PB-205: dotted versions compare by number")

    // diagnostics text: no key, no call title, no transcript line, no calendar names
    // built at run time so the repo anonymization lint (tools/check_anonymized.py) does not see a key-shaped literal
    let key = "sk-" + "ant-api03-ABCDEFGH1234567890SECRETSECRETSECRET"
    let recorder = [
        "=== call start | 2026-12-09 10:00:00 +0200 | Pacenote 0.32.0 (320) | macOS 15.0 | call=2026-12-09-quarterly-budget-review-with-emily",
        "10:00:01 live-transcriber: Quarterly budget review with Emily -> /Users/you/work/Acme/transcripts/x.txt",
        "10:00:05 [mic] Mike: we should tell Emily about the layoffs plan before Friday",
        "10:00:06 debug: dropped stop-phrase 'thanks for joining' (1.2 s, rms 0.0100)",
        "10:00:07 key check \(key)",
        "",
        "2026-12-09 10:01:00 +0000 audio helper probe failed: killed by signal 6, stderr: dyld[512]: Library not loaded",
        "  Referenced from: /Users/you/Library/Application Support/Pacenote/bin/audiocap (built for macOS 15.0 which is newer than running OS)",
        "",
        "10:02:00 transcript line: the price is forty thousand dollars",
        "10:03:00 audiocap exited (code 1)",
    ].joined(separator: "\n")
    var d = S.Diagnostics()
    d.appVersion = "0.32.0"; d.build = "320"; d.macOS = "14.4.1"; d.model = "Mac14,2"; d.chip = "Apple M2"
    d.helpers = [("bundled audiocap", "14.4"), ("installed audiocap", "15.0")]
    d.permissions = [("microphone", "granted"), ("system audio", "denied"), ("screen recording", "not granted")]
    d.calendarAccess = "granted"; d.calendarSources = 2; d.calendarCount = 5
    d.recorderLog = recorder
    d.verdict = S.verdict(of: S.check(os: (14, 4), appleSilicon: true, helper: .failed(.newerMacOS(needed: "15.0"))))
    d.appLog = "2026-12-09 10:00:00 +0000 call: started from the menu\n2026-12-09 10:00:02 +0000 token \(key) seen in /Users/you/work\n2026-12-09 10:00:03 +0000 open Weekly sync with Emily"
    d.privateStrings = ["Weekly sync with Emily", "Quarterly budget review with Emily"]
    let text = S.diagnosticsText(d, home: "/Users/you")
    expect(!text.contains("SECRETSECRET") && !text.contains(key) && !text.contains("ABCDEFGH1234567890"), "PB-205: no key in the diagnostics")
    expect(!text.contains("Quarterly budget") && !text.contains("quarterly-budget") && !text.contains("Weekly sync"), "PB-205: no call title in the diagnostics")
    expect(!text.contains("layoffs") && !text.contains("forty thousand") && !text.contains("thanks for joining") && !text.contains("[mic]"), "PB-205: no transcript line in the diagnostics")
    expect(!text.contains("/Users/you"), "PB-205: the home folder is written as ~")
    for want in ["app: 0.32.0 (320)", "macOS: 14.4.1", "Mac: Mac14,2, Apple M2", "bundled audiocap 14.4", "installed audiocap 15.0", "system audio denied",
                 "access granted, 2 sources, 5 calendars", "audio helper probe failed: killed by signal 6", "newer than running OS", "audiocap exited", "call: started from the menu",
                 "helper newer macOS (needs 15.0)"] {
        expect(text.contains(want), "PB-205: the diagnostics keep \"\(want)\"")
    }
    expect(!text.contains("Referenced from: /Users"), "PB-205: paths in the stderr tail use ~")
    // what EventKit sees: counts, never names
    // the notion failure line of app.log carries server text after the call id: cut
    var nd = S.Diagnostics()
    nd.appLog = "2026-12-09 10:00:00 +0000 notion: failed (page) call=2026-12-09-q3-plan-emily {message: Page Q3 plan with Emily}"
    let notion = S.diagnosticsText(nd, home: "/Users/you")
    expect(notion.contains("call=[id]") && !notion.contains("Q3") && !notion.contains("Emily"), "PB-205: server text after a call id is cut")
    // a short title in the private list does not rewrite the fixed lines
    var short = d; short.privateStrings = ["app", "mac"]
    expect(S.diagnosticsText(short, home: "/Users/you").contains("app: 0.32.0 (320)"), "PB-205: private strings are scrubbed from the tails only")
    expect(!text.contains("Acme") && text.contains("2 sources"), "PB-205: EventKit as counts only")
    // the text is short: the tails are cut
    var long = S.Diagnostics()
    long.appLog = (0..<500).map { "line \($0)" }.joined(separator: "\n")
    expect(S.diagnosticsText(long).split(separator: "\n").count < 100, "PB-205: tails are cut to the last lines")
}
