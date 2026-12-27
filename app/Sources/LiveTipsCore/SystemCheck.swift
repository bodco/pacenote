import Foundation

/// PB-205 (0.32.0 S2): one system check behind the helper error card, the first onboarding screen and the diagnostics.
/// Pure logic only (no process, no file, no AppKit), so CoreChecks test it with captured stderr samples:
/// classify a failed probe of the audio helper, read the helper's minimum macOS from its Mach-O header, check this Mac
/// against the supported range, and build the redacted diagnostics text.
public enum SystemCheck {
    /// The oldest macOS the app supports (PB-200 builds every binary for it).
    public static let minMacOS = (major: 14, minor: 4)

    // MARK: why the audio helper did not start

    public enum Cause: Equatable {
        /// dyld: the binary was built for a newer macOS than this one (`needed` when the text names it).
        case newerMacOS(needed: String?)
        /// macOS refused the code signature (AMFI, a cached signature of an old file, a kill with no text).
        case signature
        /// The file cannot be opened or started: permissions, quarantine.
        case permission
        case other
    }

    /// What one probe of the helper saw. `signal` is set when macOS killed the process, `startError` when it could not
    /// be started at all (POSIX errno), `stderr` is the tail of what the helper wrote.
    public struct Probe: Equatable {
        public var signal: Int32?
        public var exitCode: Int32?
        public var startErrno: Int32?
        public var stderr: String
        public init(signal: Int32? = nil, exitCode: Int32? = nil, startErrno: Int32? = nil, stderr: String = "") {
            self.signal = signal; self.exitCode = exitCode; self.startErrno = startErrno; self.stderr = stderr
        }
    }

    /// The text can come from a captured log (English dyld wording, never localized), so it is matched in lower case.
    public static func classify(_ p: Probe) -> Cause {
        let t = p.stderr.lowercased()
        if t.contains("newer than running os") || t.contains("newer macos") || t.contains("built for macos")
            || t.contains("built for newer") || t.contains("requires macos") || t.contains("symbol not found") {
            return .newerMacOS(needed: neededVersion(p.stderr))
        }
        if t.contains("code signature") || t.contains("codesign") || t.contains("amfi") || t.contains("taskgated")
            || t.contains("not valid") || t.contains("invalid signature") || t.contains("code has no resources")
            || t.contains("killed: 9") {
            return .signature
        }
        if let e = p.startErrno, e == 1 || e == 13 { return .permission }                 // EPERM, EACCES
        if t.contains("permission denied") || t.contains("operation not permitted") || t.contains("quarantine") { return .permission }
        // a kill with no text at all is how macOS stops a binary whose signature it does not accept
        if p.signal == 9 && t.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return .signature }
        return .other
    }

    /// "built for macOS 15.0 which is newer than running OS" -> "15.0".
    public static func neededVersion(_ text: String) -> String? {
        guard let r = text.range(of: #"(?i)macos\s+(\d+(\.\d+){0,2})"#, options: .regularExpression) else { return nil }
        let hit = String(text[r])
        guard let v = hit.range(of: #"\d+(\.\d+){0,2}"#, options: .regularExpression) else { return nil }
        return String(hit[v])
    }

    // MARK: this Mac

    public enum Item: Equatable {
        case ok
        case macOSTooOld(have: String)
        case intel
        case helper(Cause)
    }

    public struct Result: Equatable {
        public var macOS: Item
        public var chip: Item
        /// nil when the helper was not probed (not yet bundled, or the probe did not run).
        public var helper: Item?
        public var allOK: Bool { macOS == .ok && chip == .ok && (helper == nil || helper == .ok) }
    }

    public enum HelperState: Equatable { case notProbed, starts, failed(Cause) }

    public static func check(os: (major: Int, minor: Int), appleSilicon: Bool, helper: HelperState) -> Result {
        let old = os.major < minMacOS.major || (os.major == minMacOS.major && os.minor < minMacOS.minor)
        let h: Item?
        switch helper {
        case .notProbed: h = nil
        case .starts: h = .ok
        case .failed(let c): h = .helper(c)
        }
        return Result(macOS: old ? .macOSTooOld(have: "\(os.major).\(os.minor)") : .ok, chip: appleSilicon ? .ok : .intel, helper: h)
    }

    /// One line for the diagnostics: "macOS ok, chip ok, helper newer macOS (needs 15.0)".
    public static func verdict(of r: Result) -> String {
        func name(_ i: Item?) -> String {
            switch i {
            case nil: return "not probed"
            case .ok?: return "ok"
            case .macOSTooOld(let h)?: return "too old (\(h))"
            case .intel?: return "Intel"
            case .helper(let c)?:
                switch c {
                case .newerMacOS(let n): return "newer macOS" + (n.map { " (needs \($0))" } ?? "")
                case .signature: return "signature"
                case .permission: return "permission"
                case .other: return "other"
                }
            }
        }
        return "macOS \(name(r.macOS)), chip \(name(r.chip)), helper \(name(r.helper))"
    }

    /// The Mac's own version text used on screen and in the diagnostics: "15.4.1".
    public static func versionText(_ v: (major: Int, minor: Int, patch: Int)) -> String { "\(v.major).\(v.minor).\(v.patch)" }

    // MARK: minimum macOS of a binary (LC_BUILD_VERSION / LC_VERSION_MIN_MACOSX), no otool on a user's Mac

    /// The minimum macOS of every slice of a Mach-O file ("14.4"), in file order. Empty when it is not a Mach-O.
    public static func minos(ofMachO d: Data) -> [String] {
        func u32(_ o: Int, big: Bool) -> UInt32? {
            guard o >= 0, o + 4 <= d.count else { return nil }
            var v: UInt32 = 0
            for i in 0..<4 {
                let byte = UInt32(d[d.startIndex + o + (big ? i : 3 - i)])
                v = (v << 8) | byte
            }
            return v
        }
        func name(_ v: UInt32) -> String {
            let major = v >> 16, minor = (v >> 8) & 0xff, patch = v & 0xff
            return patch == 0 ? "\(major).\(minor)" : "\(major).\(minor).\(patch)"
        }
        func slice(at base: Int) -> String? {
            guard let magic = u32(base, big: false), magic == 0xFEEDFACF || magic == 0xFEEDFACE,
                  let n = u32(base + 16, big: false) else { return nil }
            var off = base + (magic == 0xFEEDFACF ? 32 : 28)
            for _ in 0..<min(Int(n), 512) {
                guard let cmd = u32(off, big: false), let size = u32(off + 4, big: false), size >= 8 else { return nil }
                if cmd == 0x32, u32(off + 8, big: false) == 1, let v = u32(off + 12, big: false) { return name(v) }   // platform macOS
                if cmd == 0x24, let v = u32(off + 8, big: false) { return name(v) }
                off += Int(size)
            }
            return nil
        }
        guard let first = u32(0, big: true) else { return [] }
        if first == 0xCAFEBABE, let n = u32(4, big: true), n < 32 {
            return (0..<Int(n)).compactMap { i in u32(8 + i * 20 + 8, big: true).flatMap { slice(at: Int($0)) } }
        }
        return slice(at: 0).map { [$0] } ?? []
    }

    /// "15.0" is newer than "14.4": compares dotted versions.
    public static func isNewer(_ a: String, than b: String) -> Bool {
        let x = a.split(separator: ".").map { Int($0) ?? 0 }, y = b.split(separator: ".").map { Int($0) ?? 0 }
        for i in 0..<max(x.count, y.count) {
            let l = i < x.count ? x[i] : 0, r = i < y.count ? y[i] : 0
            if l != r { return l > r }
        }
        return false
    }

    // MARK: diagnostics text (Copy diagnostics)

    public struct Diagnostics {
        public var appVersion = "", build = "", macOS = "", model = "", chip = ""
        /// helper file name -> minimum macOS of its slices ("14.4"), "?" when it could not be read
        public var helpers: [(name: String, minos: String)] = []
        /// permission name -> "granted" / "denied" / "not asked"
        public var permissions: [(name: String, state: String)] = []
        /// EventKit: the access status and the counts only; never a calendar or account name
        public var calendarAccess = "", calendarSources = 0, calendarCount = 0
        public var recorderLog = "", appLog = ""
        /// `verdict(of:)` of the same check the card and the first onboarding screen run
        public var verdict = ""
        /// titles and names that must not appear anywhere (call titles, meeting titles); a second layer after the line filter
        public var privateStrings: [String] = []
        public init() {}
    }

    /// The text the PM sends to support. Never keys (redacted), transcripts or call titles: a recorder.log line is kept
    /// only when it has a known safe shape (the header of a run, the helper probe failure with its stderr, the restore
    /// line, an exit or an error), and every private string is cut out as the last step.
    public static func diagnosticsText(_ d: Diagnostics, home: String = NSHomeDirectory(), tail: Int = 60) -> String {
        let chip: String = d.chip.isEmpty ? "" : ", " + d.chip
        let helpers: String = d.helpers.isEmpty ? "none found" : d.helpers.map { $0.name + " " + $0.minos }.joined(separator: ", ")
        let perms: String = d.permissions.map { $0.name + " " + $0.state }.joined(separator: ", ")
        let verdict: String = d.verdict.isEmpty ? "not run" : d.verdict
        var out: [String] = []
        out.append("Pacenote diagnostics")
        out.append("app: \(d.appVersion) (\(d.build))")
        out.append("macOS: \(d.macOS)")
        out.append("Mac: \(d.model)" + chip)
        out.append("helpers (minimum macOS): " + helpers)
        out.append("permissions: " + perms)
        out.append("system check: " + verdict)
        out.append("calendar (EventKit): access \(d.calendarAccess), \(d.calendarSources) sources, \(d.calendarCount) calendars")
        out.append("")
        out.append("--- recorder.log (tail) ---")
        // the tails are cleaned on their own: a title scrub must not rewrite the fixed lines above them
        func clean(_ lines: [String]) -> [String] {
            lines.map { l in
                var t = LogFile.redact(l, home: home)
                // the call id is the transcript's file name (made from the title); what follows it can be server text
                t = t.replacingOccurrences(of: #"call=\S+.*$"#, with: "call=[id]", options: .regularExpression)
                for s in d.privateStrings where s.trimmingCharacters(in: .whitespaces).count >= 3 {
                    t = t.replacingOccurrences(of: s, with: "[private]", options: .caseInsensitive)
                }
                return t
            }
        }
        out += clean(safeRecorderLines(d.recorderLog, tail: tail))
        out += ["", "--- app.log (tail) ---"]
        out += clean(d.appLog.split(separator: "\n", omittingEmptySubsequences: true).suffix(tail).map { String($0) })
        return LogFile.redact(out.joined(separator: "\n") + "\n", home: home)
    }

    /// PB-434: the only shape of the echo filter's recorder.log lines (reason and score, never words).
    static let echoShape = #"^\d{2}:\d{2}:\d{2} echo: mic lines? dropped (\([a-z ]+, [0-9.]+ of its words said by the other side\), [0-9]+ in this call|in this call: [0-9]+( \([a-z0-9 ,]+\))?)$"#

    /// recorder.log also carries the live transcriber's own lines (the call's title, dropped phrases, speech). Only these
    /// shapes are kept: a run header, the helper probe failure (with the stderr lines that follow it), the restore line,
    /// lines that name an exit, a kill or an error of a process, and the echo filter's lines (PB-434).
    public static func safeRecorderLines(_ log: String, tail: Int = 60) -> [String] {
        let timed = #"^\d{2}:\d{2}:\d{2} "#
        let speech = ["live-transcriber:", "stop-phrase", "title", "transcript", "speaker", "said", "text="]
        var kept: [String] = []
        var carry = 0
        for raw in log.split(separator: "\n", omittingEmptySubsequences: false).map(String.init) {
            let line = raw.trimmingCharacters(in: .whitespaces)
            let low = line.lowercased()
            if low.contains("audio helper probe failed") { kept.append(raw); carry = 12; continue }
            if carry > 0 {
                if line.isEmpty || line.hasPrefix("===") || line.range(of: timed, options: .regularExpression) != nil { carry = 0 }
                else {
                    carry -= 1
                    // stderr after a failed probe: drop speech-like lines, but keep words like "entitlement" or an audio device name
                    let carrySpeech = ["live-transcriber:", "stop-phrase", "transcript", " said ", "text="]
                    if !carrySpeech.contains(where: { low.contains($0) }) { kept.append(raw) }
                    continue
                }
            }
            if line.hasPrefix("===") || low.contains("core files changed outside the app") { kept.append(raw); continue }
            // PB-434: the echo filter's own lines (reason and score, never words) stay, only in their exact shape
            if low.contains("echo: mic line"), line.range(of: echoShape, options: .regularExpression) != nil { kept.append(raw); continue }
            if speech.contains(where: { low.contains($0) }) { continue }
            if low.contains("audiocap") && (low.contains("exited") || low.contains("killed") || low.contains("signal")) { kept.append(raw); continue }
            if low.contains("error") && low.contains("exit") { kept.append(raw) }
        }
        return Array(kept.suffix(tail))
    }
}
