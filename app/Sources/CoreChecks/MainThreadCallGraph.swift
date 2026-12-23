import Foundation
import LiveTipsCore

/// PB-164 (fix round 7): a whole-source guard for AC 1 and AC 5. The earlier guard read the text of hand-picked
/// functions, so a file read one helper call away (CallPage > DriveRecordings.syncTranscript > DriveTranscriptMeta.load)
/// passed. This one follows calls:
/// 1. every function, init and computed property of LiveTips and LiveTipsCore is indexed with its owner type;
/// 2. a body is "file I/O" when it touches the file system itself (FileManager, contentsOf, write(to:), ...) or calls a
///    body that is, followed to a fixpoint; code inside a background closure (Task.detached, *Queue.async,
///    onStateQueue, DispatchQueue.global) does not count;
/// 3. the roots are the main-thread code of the six surfaces (Home, the menu bar, the call page, the Meeting Sheet, the
///    tips window, the Transcribe window): members of @MainActor types, Views, AppDelegate and @objc methods there.
///    A plain `Task { }` in a @MainActor type runs on the main thread, so it is never treated as background.
/// Call resolution: `Type.f(` and `Type.shared.f(` go to Type's `f`; `f(` and `self.f(` to the same type (then free
/// functions); `x.f(` with an unknown receiver to every `f` (it counts only when all of them touch the disk);
/// `Type(` to Type's init; overloads by the first argument label. Runtime splits are read as written:
/// `Thread.isMainThread ? main : other` and `if Thread.isMainThread { ...; return }` keep only the main branch.
/// Review round 10: computed property reads are followed too (`Type.prop`, `self.prop`, a bare `prop` of the same type):
/// `AppLog.app` reached `AppConfig.load` through `AppLog.logs` > `AppLog.root` and the guard did not see it. A `stat(`
/// (FileStamp.probe) counts as file access: on a cloud folder it waits like a read.
/// Not followed (known limits): property reads on an unknown receiver (`x.path`), `.shared` initializers, `didSet`,
/// closures kept in a variable and called later, protocol and dynamic dispatch.
enum MainThreadCallGraph {
    struct Decl {
        let file: String
        let owner: String
        let name: String
        let line: Int
        let body: [UInt8]           // comments, strings and background closures blanked
        let mainRoot: Bool
        var start = 0, end = 0      // the declaration in its file
        var nested = false          // a local function: part of its enclosing body, never called from outside
        var label = "*"             // the first argument label ("*" for a computed property)
        var isProperty = false      // a computed property (`var name: Type { ... }`)
    }

    struct Hit: Hashable {
        let root: String            // Owner.name (File.swift:line)
        let path: String            // root > callee > ... > primitive
        let sinks: [String]         // every function with direct file access this root reaches
    }

    /// Source files of the six surfaces (file name prefixes).
    static let surfaceFiles: [String] = [
        "Home", "MenuBar", "UpNext", "CallPage", "MeetingSheet", "Prompter", "TranscribeWindow", "AfterCall",
        "RecordingRow", "UpcomingCallPage", "FloatingCallControls", "Day",
    ]

    /// File system primitives. A body containing one of these touches the disk.
    static let primitives: [String] = [
        "FileManager.default.", "contentsOf:", "contentsOfFile:", "contentsOfDirectory", "contents(atPath",
        ".write(to:", "write(toFile:", "FileHandle(", "createFile(atPath", "attributesOfItem", "fopen(",
        " stat(path", // review round 10: FileStamp.probe, the stamp every cached load takes first
        "trashItem(", // PB-6 T5: moving a call's files to the Trash waits on the disk like a write
    ]
    /// Round 11 (owner 03.12, "3.3-3.8 s every few seconds while the index ran"): calls that make the calling thread wait
    /// for other work (another queue, a process, a lock held elsewhere, a local server). On the main thread each one is a
    /// stall as long as that work takes; under load (load average 35) that is seconds.
    static let blockingPrimitives: [String] = [
        ".wait(timeout:", "sem.wait(", "semaphore.wait(", ".wait()", "waitUntilExit()", "readDataToEndOfFile()",
        "Thread.sleep(", "usleep(", "Queue.sync {", "queue.sync {", "queue.sync(", "Queue.sync(", ".sync { ",
    ]
    /// FileManager calls that never wait on a cloud folder.
    static let harmless: [String] = [
        "FileManager.default.homeDirectoryForCurrentUser", "FileManager.default.temporaryDirectory",
        "FileManager.default.urls(for:",
    ]
    /// Closures that run off the main thread. Any `x.async {` / `x.asyncAfter(` on a queue other than main counts too
    /// (see `isBackgroundAsync`). `queue.sync` is not here: a sync dispatch from main still blocks main.
    static let backgroundTriggers: [String] = [
        "Task.detached", "DispatchQueue.global", "onStateQueue",
        "dataTask(with:",           // URLSession completion handlers run on its delegate queue
    ]
    /// Hops back to the main thread inside a background closure: kept, they run on main.
    static let mainHops: [String] = [
        "DispatchQueue.main.async", "MainActor.run", "Task { @MainActor", "MainActor.assumeIsolated",
    ]

    // MARK: Lexing

    /// Same length as the input: comments and string literal contents become spaces (newlines kept for line numbers).
    static func sanitize(_ s: [UInt8]) -> [UInt8] {
        var out = s
        let n = s.count
        var i = 0
        func blank(_ a: Int, _ b: Int) { var k = a; while k < b && k < n { if out[k] != 10 { out[k] = 32 }; k += 1 } }
        while i < n {
            let c = s[i]
            if c == 47, i + 1 < n, s[i + 1] == 47 {                         // line comment
                var j = i; while j < n && s[j] != 10 { j += 1 }
                blank(i, j); i = j; continue
            }
            if c == 47, i + 1 < n, s[i + 1] == 42 {                         // block comment (nested)
                var depth = 0, j = i
                while j < n {
                    if s[j] == 47, j + 1 < n, s[j + 1] == 42 { depth += 1; j += 2; continue }
                    if s[j] == 42, j + 1 < n, s[j + 1] == 47 { depth -= 1; j += 2; if depth == 0 { break }; continue }
                    j += 1
                }
                blank(i, j); i = j; continue
            }
            if c == 34 {                                                     // string literal
                let triple = i + 2 < n && s[i + 1] == 34 && s[i + 2] == 34
                var j = i + (triple ? 3 : 1)
                while j < n {
                    if s[j] == 92 { j += 2; continue }
                    if triple {
                        if s[j] == 34, j + 2 < n, s[j + 1] == 34, s[j + 2] == 34 { j += 3; break }
                    } else if s[j] == 34 { j += 1; break }
                    else if s[j] == 10 { break }
                    j += 1
                }
                blank(i + 1, max(i + 1, j - 1)); i = j; continue
            }
            i += 1
        }
        return out
    }

    static func isIdent(_ c: UInt8) -> Bool { (c >= 48 && c <= 57) || (c >= 65 && c <= 90) || (c >= 97 && c <= 122) || c == 95 }

    /// Index of the brace closing the one at `open`, or nil.
    static func closing(_ s: [UInt8], _ open: Int) -> Int? {
        var d = 0, i = open
        while i < s.count {
            if s[i] == 123 { d += 1 } else if s[i] == 125 { d -= 1; if d == 0 { return i } }
            i += 1
        }
        return nil
    }

    static func find(_ s: [UInt8], _ pat: [UInt8], from: Int) -> Int? {
        guard !pat.isEmpty, s.count >= pat.count else { return nil }
        var i = from
        while i <= s.count - pat.count {
            if s[i] == pat[0] {
                var ok = true
                for k in 1..<pat.count where s[i + k] != pat[k] { ok = false; break }
                if ok { return i }
            }
            i += 1
        }
        return nil
    }

    static func contains(_ s: [UInt8], _ pat: String) -> Bool { find(s, Array(pat.utf8), from: 0) != nil }

    /// The receiver chain ending just before `dot` (`DispatchQueue.main` for `DispatchQueue.main.async`).
    static func receiver(_ s: [UInt8], before dot: Int) -> String {
        var k = dot
        while k > 0 && (isIdent(s[k - 1]) || s[k - 1] == 46) { k -= 1 }
        return String(decoding: s[k..<dot], as: UTF8.self)
    }

    /// The earliest background trigger at or after `from`: a fixed trigger, or `.async` / `.asyncAfter(` on a queue
    /// that is not main.
    static func nextBackground(_ s: [UInt8], from: Int) -> (Int, Int)? {
        var best: (Int, Int)?
        for t in backgroundTriggers {
            let p = Array(t.utf8)
            if let r = find(s, p, from: from), best == nil || r < best!.0 { best = (r, r + p.count) }
        }
        let p = Array(".async".utf8)
        var f = from
        while let r = find(s, p, from: f) {
            f = r + p.count
            if best != nil && r >= best!.0 { break }
            var e = r + p.count
            if find(s, Array("After".utf8), from: e) == e { e += 5 }
            guard e < s.count, !isIdent(s[e]) else { continue }
            let recv = receiver(s, before: r)
            guard !recv.isEmpty, !recv.hasSuffix("main"), recv != "Task", recv != "self" else { continue }
            best = (r - recv.count, e)
            break
        }
        return best
    }

    /// The closure opened after `at` on the same statement (or the next line), as (open, close).
    static func closure(_ s: [UInt8], after at: Int) -> (Int, Int)? {
        var j = at, paren = 0
        while j < s.count {
            let c = s[j]
            if c == 40 { paren += 1 } else if c == 41 { paren -= 1; if paren < 0 { return nil } }
            else if c == 123 { break }
            else if c == 10 && paren == 0 {
                var k = j; while k < s.count && (s[k] == 10 || s[k] == 32) { k += 1 }
                if k < s.count && s[k] == 123 { j = k; break }
                return nil
            }
            j += 1
        }
        guard j < s.count, s[j] == 123, let e = closing(s, j) else { return nil }
        return (j, e)
    }

    /// Blanks the branches a runtime check sends off the main thread only:
    /// `Thread.isMainThread ? a : b` (b), `if Thread.isMainThread { ... } else { b }` (b), and
    /// `if [x ||] Thread.isMainThread { ...return... }` (the rest of the body after the block).
    static func stripOffMainBranches(_ body: [UInt8]) -> [UInt8] {
        var out = body
        let p = Array("Thread.isMainThread".utf8)
        var from = 0
        func blank(_ a: Int, _ b: Int) { var k = a; while k <= b && k < out.count { if out[k] != 10 { out[k] = 32 }; k += 1 } }
        while let r = find(out, p, from: from) {
            from = r + p.count
            var j = from
            while j < out.count && (out[j] == 32 || out[j] == 10) { j += 1 }
            if j < out.count && out[j] == 63 {                                      // ternary: blank the `:` branch
                var d = 0, k = j + 1
                while k < out.count {
                    let c = out[k]
                    if c == 40 || c == 91 || c == 123 { d += 1 } else if c == 41 || c == 93 || c == 125 { d -= 1; if d < 0 { break } }
                    else if c == 58 && d == 0 && k + 1 < out.count && out[k + 1] == 32 && out[k - 1] == 32 { break }
                    k += 1
                }
                guard k < out.count, out[k] == 58 else { continue }
                var e = k; while e < out.count && out[e] != 10 { e += 1 }
                blank(k, e - 1)
                continue
            }
            // `if Thread.isMainThread {` or `if x || Thread.isMainThread {`
            guard j < out.count, out[j] == 123 else { continue }
            var ls = r; while ls > 0 && out[ls - 1] != 10 { ls -= 1 }
            let head = String(decoding: out[ls..<r], as: UTF8.self).trimmingCharacters(in: .whitespaces)
            guard head == "if" || (head.hasPrefix("if ") && head.hasSuffix("||") && !head.contains(",")) else { continue }
            guard let e = closing(out, j) else { continue }
            var k = e + 1
            while k < out.count && (out[k] == 32 || out[k] == 10) { k += 1 }
            if find(out, Array("else".utf8), from: k) == k {
                var b = k + 4; while b < out.count && out[b] == 32 { b += 1 }
                if b < out.count, out[b] == 123, let be = closing(out, b) { blank(b + 1, be - 1) }
            } else if find(Array(out[j...e]), Array("return".utf8), from: 0) != nil {
                blank(e + 1, out.count - 2)                                         // keep the body's closing brace
            }
        }
        return out
    }

    /// Blanks the closures that run off the main thread; the main-thread hops inside them stay.
    static func stripBackground(_ body: [UInt8]) -> [UInt8] {
        var out = body
        var from = 0
        while let (r, after) = nextBackground(out, from: from) {
            guard let (_, e) = closure(out, after: r) else { from = after; continue }
            var keep: [ClosedRange<Int>] = []
            for h in mainHops {
                let p = Array(h.utf8)
                var f = r
                while let q = find(out, p, from: f), q < e {
                    f = q + p.count
                    if let (_, he) = closure(out, after: q), he <= e { keep.append(q...he) }
                }
            }
            for k in r...e where out[k] != 10 && !keep.contains(where: { $0.contains(k) }) { out[k] = 32 }
            from = r + 1
        }
        return out
    }

    // MARK: Index

    struct Scope { let start: Int; let end: Int; let name: String; let mainActor: Bool; let isProtocol: Bool }

    static func line(_ s: [UInt8], _ at: Int) -> Int { var n = 1; for i in 0..<min(at, s.count) where s[i] == 10 { n += 1 }; return n }

    static func word(_ s: [UInt8], at: Int) -> (String, Int) {
        var j = at
        while j < s.count && (isIdent(s[j]) || s[j] == 46) { j += 1 }
        return (String(decoding: s[at..<j], as: UTF8.self), j)
    }

    /// Text of the line(s) just before `at` (attributes like @MainActor sit there).
    static func prefix(_ s: [UInt8], _ at: Int, lines: Int = 2) -> String {
        var i = at, seen = 0
        while i > 0 { i -= 1; if s[i] == 10 { seen += 1; if seen > lines { i += 1; break } } }
        return String(decoding: s[i..<at], as: UTF8.self)
    }

    /// Type names declared @MainActor or as a View, an App or an NSApplicationDelegate, across all files.
    static func mainTypes(_ files: [(String, [UInt8])]) -> Set<String> {
        var out: Set<String> = ["AppDelegate"]
        for (_, s) in files {
            for kw in ["class ", "struct ", "enum ", "actor "] {
                var from = 0
                let pat = Array(kw.utf8)
                while let r = find(s, pat, from: from) {
                    from = r + pat.count
                    guard r == 0 || !isIdent(s[r - 1]) else { continue }
                    let (name, end) = word(s, at: from)
                    guard !name.isEmpty, let brace = find(s, [123], from: end) else { continue }
                    let header = String(decoding: s[end..<brace], as: UTF8.self)
                    let pre = prefix(s, r, lines: 1) + String(decoding: s[max(0, r - 1)..<r], as: UTF8.self)
                    if pre.contains("@MainActor") || header.contains(": View") || header.contains(", View")
                        || header.contains("NSWindowDelegate") || header.contains("NSApplicationDelegate") {
                        out.insert(name)
                    }
                }
            }
        }
        return out
    }

    static func scopes(_ s: [UInt8], mainTypes: Set<String>) -> [Scope] {
        var out: [Scope] = []
        for kw in ["class ", "struct ", "enum ", "extension ", "actor ", "protocol "] {
            var from = 0
            let pat = Array(kw.utf8)
            while let r = find(s, pat, from: from) {
                from = r + pat.count
                guard r == 0 || !isIdent(s[r - 1]) else { continue }
                if kw == "class ", let f = find(s, Array("func".utf8), from: from), f == from { continue }   // `class func`
                let (name, end) = word(s, at: from)
                guard !name.isEmpty, let brace = find(s, [123], from: end) else { continue }
                let between = s[end..<brace]
                guard !between.contains(10) || kw == "extension " || kw == "class " || kw == "struct " else { continue }
                guard let e = closing(s, brace) else { continue }
                let pre = prefix(s, r, lines: 1)
                let base = name.split(separator: ".").last.map(String.init) ?? name
                let header = String(decoding: between, as: UTF8.self)
                let main = pre.contains("@MainActor") || mainTypes.contains(base) || header.contains(": View") || header.contains(", View")
                out.append(Scope(start: brace, end: e, name: base, mainActor: main, isProtocol: kw == "protocol "))
            }
        }
        return out
    }

    /// The app's sources as (path relative to Sources, text).
    static func sources(root: URL) -> [(String, String)] {
        let fm = FileManager.default
        var files: [(String, String)] = []
        for dir in ["LiveTips", "LiveTips/Daybook", "LiveTips/Volya", "LiveTipsCore"] {
            let d = root.appendingPathComponent(dir)
            for f in (try? fm.contentsOfDirectory(atPath: d.path))?.sorted() ?? [] where f.hasSuffix(".swift") {
                if let t = try? String(contentsOfFile: d.appendingPathComponent(f).path, encoding: .utf8) { files.append((dir + "/" + f, t)) }
            }
        }
        return files
    }

    /// The same sources at a git revision (`--pb164-rev <rev>`: the guard on code before a fix).
    static func sources(rev: String, repo: URL) -> [(String, String)] {
        func git(_ a: [String]) -> String {
            let p = Process(); p.executableURL = URL(fileURLWithPath: "/usr/bin/git")
            p.arguments = ["-C", repo.path] + a
            let out = Pipe(); p.standardOutput = out; p.standardError = Pipe()
            guard (try? p.run()) != nil else { return "" }
            let d = out.fileHandleForReading.readDataToEndOfFile(); p.waitUntilExit()
            return String(decoding: d, as: UTF8.self)
        }
        return git(["ls-tree", "-r", "--name-only", rev, "--", "app/Sources/LiveTips", "app/Sources/LiveTipsCore"])
            .split(separator: "\n").map(String.init).filter { $0.hasSuffix(".swift") }
            .map { (String($0.dropFirst("app/Sources/".count)), git(["show", rev + ":" + $0])) }
    }

    static func index(sources src: [(String, String)]) -> [Decl] {
        let files = src.map { ($0.0, sanitize(Array($0.1.utf8))) }
        let mt = mainTypes(files)
        var out: [Decl] = []
        for (file, s) in files {
            let sc = scopes(s, mainTypes: mt)
            let fname = (file as NSString).lastPathComponent
            let surface = file.hasPrefix("LiveTips/") && surfaceFiles.contains { fname.hasPrefix($0) }
            func owner(_ at: Int) -> Scope? { sc.filter { $0.start < at && at < $0.end }.min { ($0.end - $0.start) < ($1.end - $1.start) } }
            func add(name: String, at: Int, open: Int, label: String = "*", property: Bool = false) {
                guard let e = closing(s, open) else { return }
                let o = owner(at)
                if o?.isProtocol == true { return }
                let pre = prefix(s, at, lines: 1) + String(decoding: s[max(0, at - 40)..<at], as: UTF8.self)
                let nonisolated = pre.contains("nonisolated")
                let main = !nonisolated && (o?.mainActor == true || pre.contains("@MainActor") || pre.contains("@objc"))
                var d = Decl(file: fname, owner: o?.name ?? "", name: name, line: line(s, at),
                             body: stripOffMainBranches(stripBackground(Array(s[open...e]))), mainRoot: surface && main, start: at, end: e)
                // a function outside any type but indented sits in top-level code (main.swift): local, not a free function
                if o == nil { var ls = at; while ls > 0 && s[ls - 1] != 10 { ls -= 1 }; if s[ls] == 32 { d.nested = true } }
                d.label = label
                d.isProperty = property
                out.append(d)
            }
            // functions and inits
            for kw in ["func ", "init(", "init?("] {
                var from = 0
                let pat = Array(kw.utf8)
                while let r = find(s, pat, from: from) {
                    from = r + pat.count
                    // `.init(`, `super.init(`, `self.init(` are calls, not declarations
                    guard r == 0 || (!isIdent(s[r - 1]) && s[r - 1] != 46) else { continue }
                    let name: String
                    if kw == "func " {
                        let (w, _) = word(s, at: from); name = w
                        guard !name.isEmpty else { continue }
                    } else { name = "init" }
                    // the body: the first "{" outside parentheses, scanned from the parameter list's "(" (an init's
                    // match ends after it); a declaration without one (protocol) has none
                    var j = kw == "func " ? from : from - 1, paren = 0
                    while j < s.count {
                        let c = s[j]
                        if c == 40 || c == 91 { paren += 1 } else if c == 41 || c == 93 { paren -= 1 }
                        else if c == 123 && paren == 0 { break }
                        else if c == 125 && paren <= 0 { j = s.count; break }
                        j += 1
                    }
                    if j < s.count, let p = find(s, [40], from: kw == "func " ? from : from - 1), p < j {
                        add(name: name, at: r, open: j, label: firstLabel(s, paren: p, decl: true))
                    }
                }
            }
            // computed properties: `var name: Type {`
            var from = 0
            let vpat = Array("var ".utf8)
            while let r = find(s, vpat, from: from) {
                from = r + vpat.count
                guard r == 0 || !isIdent(s[r - 1]) else { continue }
                let (name, end) = word(s, at: from)
                guard !name.isEmpty, end < s.count, s[end] == 58 else { continue }
                var j = end + 1
                while j < s.count && s[j] != 123 && s[j] != 10 && s[j] != 61 { j += 1 }
                guard j < s.count, s[j] == 123 else { continue }
                let after = String(decoding: s[(j + 1)..<min(s.count, j + 40)], as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
                if after.hasPrefix("didSet") || after.hasPrefix("willSet") { continue }
                add(name: name, at: r, open: j, property: true)
            }
            // local functions live inside another body of the same file
            let mine = out.indices.filter { out[$0].file == fname }
            for i in mine where mine.contains(where: { $0 != i && out[$0].start < out[i].start && out[i].end <= out[$0].end }) {
                out[i].nested = true
            }
        }
        return out
    }

    // MARK: Calls

    struct Call { let receiver: String; let name: String; var label = "*"; var property = false }

    /// The first argument label at the "(" at `paren`: "" for no arguments, "_" for an unlabeled one. A declaration's
    /// label is its external name (`_ t:` gives "_", `from url:` gives "from").
    static func firstLabel(_ s: [UInt8], paren: Int, decl: Bool) -> String {
        var i = paren + 1
        while i < s.count && (s[i] == 32 || s[i] == 10) { i += 1 }
        guard i < s.count else { return "*" }
        if s[i] == 41 { return "" }
        var j = i; while j < s.count && isIdent(s[j]) { j += 1 }
        guard j > i else { return "_" }
        let w = String(decoding: s[i..<j], as: UTF8.self)
        var k = j; while k < s.count && s[k] == 32 { k += 1 }
        if k < s.count && s[k] == 58 && !(k + 1 < s.count && s[k + 1] == 58) { return w }
        if decl && k < s.count && isIdent(s[k]) { return w }        // `_ t:` or `from url:`
        return "_"
    }

    static func calls(_ b: [UInt8]) -> [Call] {
        var out: [Call] = []
        var i = 0
        while i < b.count {
            guard isIdent(b[i]), i == 0 || !isIdent(b[i - 1]) else { i += 1; continue }
            var j = i
            while j < b.count && isIdent(b[j]) { j += 1 }
            let name = String(decoding: b[i..<j], as: UTF8.self)
            if j < b.count, b[j] == 40 {
                var recv = ""
                if i > 0, b[i - 1] == 46 {                  // receiver chain before the dot
                    var k = i - 1
                    while k > 0 && (isIdent(b[k - 1]) || b[k - 1] == 46) { k -= 1 }
                    recv = String(decoding: b[k..<(i - 1)], as: UTF8.self)
                    if recv.isEmpty { recv = "?" }          // `.f(` after `)` or `]`
                }
                // review round 10: `.name(` right after a space, `(`, `[`, `,` or `:` is an enum case or a static member
                // of the expected type (`.settings($0)` builds a Notice.Action), not a call of some `name` function
                // A chain continued on a new line (`store` then `.loadAll()`) is still a call: the last character before
                // the spaces is a name, `)`, `]` or `}` (and not a keyword such as `return`).
                func chained() -> Bool {
                    var k = i - 2
                    while k >= 0 && (b[k] == 32 || b[k] == 10) { k -= 1 }
                    guard k >= 0, k < i - 2 else { return false }        // no space before the dot: not a continued chain
                    let c = b[k]
                    if c == 41 || c == 93 || c == 125 { return true }
                    guard isIdent(c) else { return false }
                    var w = k; while w > 0 && isIdent(b[w - 1]) { w -= 1 }
                    let word = String(decoding: b[w...k], as: UTF8.self)
                    return !["return", "in", "case", "try", "await", "else", "throw", "is", "as"].contains(word)
                }
                let implicitMember = recv == "?" && i >= 2 && [32, 10, 40, 91, 44, 58, 123].contains(b[i - 2]) && !chained()
                if !implicitMember {
                    out.append(Call(receiver: recv, name: name, label: firstLabel(b, paren: j, decl: false)))
                }
            } else if name.first?.isLowercase == true, !(j < b.count && (b[j] == 58 || isIdent(b[j]))) {
                // review round 10: a property read (`Type.prop`, `self.prop`, `prop`); resolved to computed properties only
                var recv = ""
                if i > 0, b[i - 1] == 46 {
                    var k = i - 1
                    while k > 0 && (isIdent(b[k - 1]) || b[k - 1] == 46) { k -= 1 }
                    recv = String(decoding: b[k..<(i - 1)], as: UTF8.self)
                    if recv.isEmpty { recv = "?" }
                }
                out.append(Call(receiver: recv, name: name, property: true))
            }
            i = j
        }
        return out
    }

    static let keywords: Set<String> = ["if", "guard", "switch", "for", "while", "return", "catch", "init", "super", "self",
                                        "map", "filter", "first", "contains", "compactMap", "flatMap", "reduce", "sorted",
                                        "append", "insert", "remove", "min", "max", "print", "String", "Int", "Double",
                                        "Array", "Set", "Dictionary", "Text", "Button", "Image", "VStack", "HStack"]

    // MARK: Analysis

    /// Names too generic to resolve on an unknown receiver.
    static let generic: Set<String> = ["run", "start", "stop", "update", "reload", "refresh", "open", "close", "show",
                                       "set", "get", "add", "send", "apply", "value", "call", "change", "check", "clear",
                                       // Swift and Foundation methods on values (arrays, strings, dates, views)
                                       "filter", "append", "insert", "remove", "removeAll", "contains", "first", "last",
                                       "sorted", "reduce", "joined", "split", "prefix", "suffix", "forEach", "firstIndex",
                                       "lastIndex", "compactMap", "flatMap", "replacingOccurrences", "components",
                                       "trimmingCharacters", "hasPrefix", "hasSuffix", "dropFirst", "dropLast", "index",
                                       "string", "date", "data", "range", "union", "subtract", "intersection", "merge",
                                       "updateValue", "removeValue", "popLast", "allSatisfy", "lowercased", "uppercased",
                                       "padding", "write", "read", "push", "cancel", "resume", "post", "sink", "assign",
                                       "isEmpty", "count", "keys", "values", "enumerated", "zip", "encode",
                                       "decode", "object", "objects", "setValue", "addObserver", "removeObserver"]

    /// Every main-thread root that reaches the file system, with one path to it and all the sinks it reaches.
    static func hits(root: URL) -> [Hit] { hits(sources: sources(root: root)) }

    /// The file system primitive a body uses itself (main-thread part only), or nil.
    static func touchesDisk(_ d: Decl) -> String? { touches(d, primitives) }

    /// The first of `prims` the body uses itself (main-thread part only), or nil.
    static func touches(_ d: Decl, _ prims: [String]) -> String? {
        var b = d.body
        for h in harmless { let p = Array(h.utf8); var f = 0; while let r = find(b, p, from: f) { for k in r..<(r + p.count) { b[k] = 32 }; f = r + p.count } }
        return prims.first { contains(b, $0) }
    }

    /// `cut`: functions whose file access is not counted for the roots (PB-164 r8: the start's later steps, each checked
    /// on its own); the walk stops there.
    /// `aliases` (PB-183): receiver names that stand for a shared object (`register` for `Register.shared`), so a call on
    /// them resolves to that type; empty for the PB-164 rules.
    static func hits(sources src: [(String, String)], cut: Set<String> = [], roots named: Set<String>? = nil,
                     primitives prims: [String] = primitives, aliases: [String: String] = [:]) -> [Hit] {
        let decls = index(sources: src)
        var byOwnerName: [String: [Int]] = [:]
        var byName: [String: [Int]] = [:]
        for (i, d) in decls.enumerated() where !d.nested {
            byOwnerName[d.owner + "." + d.name, default: []].append(i)
            byName[d.name, default: []].append(i)
        }
        /// (targets, all): `all` means the call reaches the file system only when every target does (unknown receiver).
        /// Overloads: the ones whose first argument label matches the call (all of them when none does).
        func aliased(_ c: Call) -> Call {
            guard !aliases.isEmpty else { return c }
            var parts = c.receiver.split(separator: ".").map(String.init)
            if parts.first == "self", parts.count > 1 { parts.removeFirst() }
            guard let first = parts.first, let t = aliases[first] else { return c }
            return Call(receiver: ([t] + parts.dropFirst()).joined(separator: "."), name: c.name, label: c.label, property: c.property)
        }
        func resolve(_ c0: Call, from d: Decl) -> ([Int], Bool) {
            let c = aliased(c0)
            if c.property { return (resolveProperty(c, from: d), false) }
            let (all0, all) = resolveName(c, from: d)
            // review round 10: a call `f(` goes to a function; a computed property of the same name only when no function
            // has it (a property `cleanContext` and a function `cleanContext(dirs:)` are two things)
            let funcs = all0.filter { !decls[$0].isProperty }
            let ts = funcs.isEmpty ? all0 : funcs
            let m = ts.filter { decls[$0].label == c.label || decls[$0].label == "*" || c.label == "*" }
            return (m.isEmpty ? ts : m, all)
        }
        /// A property read goes only to a computed property of a known type (never to a function, never on an unknown
        /// receiver): `Type.prop` / `Type.shared.prop`, `self.prop` / `Self.prop`, a bare `prop` in the same type.
        func resolveProperty(_ c: Call, from d: Decl) -> [Int] {
            func props(_ key: String) -> [Int] { (byOwnerName[key] ?? []).filter { decls[$0].isProperty } }
            if c.receiver.isEmpty || c.receiver == "self" || c.receiver == "Self" { return props(d.owner + "." + c.name) }
            let parts = c.receiver.split(separator: ".").map(String.init)
            if let t = parts.last(where: { $0.first?.isUppercase == true }) { return props(t + "." + c.name) }
            return []
        }
        func resolveName(_ c: Call, from d: Decl) -> ([Int], Bool) {
            if keywords.contains(c.name) && c.receiver.isEmpty { return ([], false) }
            if c.receiver.isEmpty {
                if let f = c.name.first, f.isUppercase { return (byOwnerName[c.name + ".init"] ?? [], false) }
                return (byOwnerName[d.owner + "." + c.name] ?? byOwnerName["." + c.name] ?? [], false)
            }
            if c.receiver == "self" || c.receiver == "Self" { return (byOwnerName[d.owner + "." + c.name] ?? [], false) }
            let parts = c.receiver.split(separator: ".").map(String.init)
            if let t = parts.last(where: { $0.first?.isUppercase == true }) {
                if let r = byOwnerName[t + "." + c.name] { return (r, false) }
                if t == parts.last { return ([], false) }    // `Type.f(` not declared here (a system type)
            }
            if parts.first == "self", parts.count == 2, let r = byOwnerName[d.owner + "." + c.name] { return (r, false) }
            guard c.name.count > 3, !generic.contains(c.name) else { return ([], false) }
            return (byName[c.name] ?? [], true)
        }
        var anyEdges: [[Int]] = Array(repeating: [], count: decls.count)
        var allEdges: [[[Int]]] = Array(repeating: [], count: decls.count)
        for (i, d) in decls.enumerated() {
            var seen = Set<Int>()
            for c in calls(d.body) {
                let (ts, all) = resolve(c, from: d)
                let others = ts.filter { $0 != i }
                if all { if !others.isEmpty { allEdges[i].append(others) } }
                else { for t in others where seen.insert(t).inserted { anyEdges[i].append(t) } }
            }
        }
        // direct file access
        var reach: [String?] = decls.map { touches($0, prims) }
        let direct = reach.map { $0 != nil }
        var via: [Int?] = Array(repeating: nil, count: decls.count)
        func label(_ i: Int) -> String { (decls[i].owner.isEmpty ? "" : decls[i].owner + ".") + decls[i].name }
        // review round 10: a cut function passes nothing on to its callers (the walk stops there in the fixpoint too)
        let blocked = decls.indices.map { cut.contains(label($0)) }
        func taints(_ t: Int) -> Bool { reach[t] != nil && !blocked[t] }
        var changed = true
        while changed {
            changed = false
            for i in decls.indices where reach[i] == nil {
                if let t = anyEdges[i].first(where: taints) { reach[i] = "call"; via[i] = t; changed = true; continue }
                if let g = allEdges[i].first(where: { $0.allSatisfy(taints) }) { reach[i] = "call"; via[i] = g[0]; changed = true }
            }
        }
        var out: [Hit] = []
        for (i, d) in decls.enumerated() where (named.map { $0.contains(label(i)) } ?? d.mainRoot) && !d.nested && reach[i] != nil {
            var path = [label(i)], cur = i, guardN = 0
            while let n = via[cur], guardN < 12 { path.append(label(n)); cur = n; guardN += 1 }
            path.append(reach[cur] ?? "")
            // every sink: walk the tainted callees
            var sinks = Set<String>(), seen: Set<Int> = [i], stack = [i]
            while let n = stack.popLast() {
                if direct[n] { sinks.insert(label(n)) }
                var next = anyEdges[n].filter(taints)
                for g in allEdges[n] where g.allSatisfy(taints) { next += g }
                for m in next where !cut.contains(label(m)) && seen.insert(m).inserted { stack.append(m) }
            }
            out.append(Hit(root: "\(label(i)) (\(d.file):\(d.line))", path: path.joined(separator: " > "), sinks: sinks.sorted()))
        }
        return out
    }
}

/// PB-164 (fix round 7): no main-thread code of the six surfaces reaches the file system, through any helper.
func mainThreadCallGraphPB164() {
    // `--pb164-rev <rev>` checks the app's sources at an older commit with the same rules (the "before" run)
    let args = CommandLine.arguments
    let rev = args.firstIndex(of: "--pb164-rev").flatMap { $0 + 1 < args.count ? args[$0 + 1] : nil }
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let tree = rev.map { MainThreadCallGraph.sources(rev: $0, repo: src.deletingLastPathComponent().deletingLastPathComponent()) }
        ?? MainThreadCallGraph.sources(root: src)
    let hits = MainThreadCallGraph.hits(sources: tree, cut: MainThreadIOBaseline.coldReads).sorted { $0.root < $1.root }
    if ProcessInfo.processInfo.environment["PB164_LIST"] == "1" || CommandLine.arguments.contains("--pb164-list") {
        var bySink: [String: Int] = [:]
        for h in hits { for s in h.sinks { bySink[s, default: 0] += 1 } }
        for (s, n) in bySink.sorted(by: { $0.value > $1.value }) { print("PB164 SINK \(n) \(s)") }
        for h in hits { print("PB164 ROOT \(h.root) :: \(h.sinks.joined(separator: ", ")) :: \(h.path)") }
        print("PB164 ROOTS \(hits.count) SINKS \(bySink.count)")
        print("PB164 BASELINE " + Set(hits.flatMap(\.sinks)).sorted().map { "\"\($0)\"" }.joined(separator: ", "))
    }
    func rootName(_ h: MainThreadCallGraph.Hit) -> String { String(h.root.split(separator: " ").first ?? "") }

    // 0. The guard sees the tree: known readers are indexed as top-level functions that touch the disk, and every
    //    name the rules below use exists (a rename would turn a rule off silently).
    let decls = MainThreadCallGraph.index(sources: tree)
    func label(_ d: MainThreadCallGraph.Decl) -> String { (d.owner.isEmpty ? "" : d.owner + ".") + d.name }
    for canary in ["AppConfig.loadFromDisk", "AppConfig.save", "EngineStatus.load", "LogFile.append", "FileStamp.probe"] {
        let ds = decls.filter { label($0) == canary && !$0.nested }
        expect(!ds.isEmpty && ds.contains { MainThreadCallGraph.touchesDisk($0) != nil },
               "PB-164 call graph: the guard indexes \(canary) as a function that reads or writes files")
    }
    for name in MainThreadIOBaseline.cleanRoots {
        expect(decls.contains { label($0) == name && $0.mainRoot && !$0.nested }, "PB-164 call graph: clean root \(name) is a main-thread function of the surfaces")
    }
    for name in MainThreadIOBaseline.goneSinks {
        expect(decls.contains { label($0) == name && !$0.nested }, "PB-164 call graph: \(name) exists")
    }

    // 1. The roots the task and the review name: no file access at all, through any helper.
    for name in MainThreadIOBaseline.cleanRoots {
        for h in hits where rootName(h) == name {
            expect(false, "PB-164 call graph: \(name) must not touch the file system on the main thread: \(h.path) (sinks: \(h.sinks.joined(separator: ", ")))")
        }
    }
    let round11Roots: Set<String> = [
        "CallEngine.stop", "LivePrep.liveModel", "TranscribeModel.runLines", "CallPageView.agendaSection",
    ]
    for root in round11Roots {
        expect(decls.contains { label($0) == root && !$0.nested }, "PB-164 r11: guard indexes \(root)")
    }
    for hit in MainThreadCallGraph.hits(sources: tree, cut: MainThreadIOBaseline.coldReads, roots: round11Roots) {
        expect(false, "PB-164 r11: \(hit.root) reaches disk: \(hit.path)")
    }
    let transitions: Set<String> = ["CallEngine.pollTick", "CallEngine.finishOrphan", "LivePrep.start"]
    for name in transitions {
        let decl = decls.first { label($0) == name && !$0.nested }
        expect(decl != nil, "PB-164 r11: guard indexes \(name)")
        expect(decl.flatMap(MainThreadCallGraph.touchesDisk) == nil,
               "PB-164 r11: \(name) must not perform file I/O directly")
    }
    // The existing runner has its own file work. Check the live request assembly before it hands over to the runner.
    let prepHits = MainThreadCallGraph.hits(sources: tree, cut: MainThreadIOBaseline.coldReads.union(["PrepRunner.start"]),
                                            roots: ["LivePrep.start"])
    for hit in prepHits {
        expect(false, "PB-164 r11: \(hit.root) reaches disk before handing off to the runner: \(hit.path)")
    }
    let sheetSource = tree.first { $0.0.hasSuffix("/MeetingSheetView.swift") }?.1 ?? ""
    expect(sheetSource.components(separatedBy: "== self.editGeneration").count >= 4,
           "PB-164 r11: SheetDoc validates the edit generation on reload, delete and save completion")

    // 2. The reads and writes this task moved off the main thread: reached from no main-thread code of the surfaces.
    let reached = Set(hits.flatMap(\.sinks))
    for s in MainThreadIOBaseline.goneSinks where reached.contains(s) {
        let via = hits.filter { $0.sinks.contains(s) }.map(\.root).prefix(3).joined(separator: "; ")
        expect(false, "PB-164 call graph: \(s) is reached on the main thread again (\(via))")
    }
    // 3. What is left (actions behind a click, AC 1 not closed yet): recorded by name. A new one, or more roots, fails;
    //    the list only shrinks.
    for s in reached.subtracting(MainThreadIOBaseline.remainingSinks.union(MainThreadIOBaseline.foundRound10).union(MainThreadIOBaseline.fromMain70e60c6).union(MainThreadIOBaseline.launchPB206).union(MainThreadIOBaseline.daybookSettings)).sorted() {
        let via = hits.filter { $0.sinks.contains(s) }.map(\.root).prefix(3).joined(separator: "; ")
        expect(false, "PB-164 call graph: new main-thread file access \(s) (\(via))")
    }
    // 4. Review round 8, finding 1: a call start touches no file on the main thread, through any helper; only the
    //    steps that run after it (startLater) are not followed. Roots outside the six surfaces are checked by name.
    let startHits = MainThreadCallGraph.hits(sources: tree, cut: MainThreadIOBaseline.startLater.union(MainThreadIOBaseline.coldReads),
                                             roots: Set(MainThreadIOBaseline.startRoots + MainThreadIOBaseline.panelRoots))
    for name in MainThreadIOBaseline.panelRoots {
        for h in startHits where rootName(h) == name && !h.sinks.isEmpty {
            expect(false, "PB-164 call graph: the menu bar panel's fill \(name) touches the file system on the main thread: \(h.sinks.joined(separator: ", "))")
        }
    }
    for name in MainThreadIOBaseline.startRoots {
        expect(decls.contains { label($0) == name && !$0.nested }, "PB-164 call graph: start step \(name) exists")
        for h in startHits where rootName(h) == name && !h.sinks.isEmpty {
            expect(false, "PB-164 call graph: the call start step \(name) touches the file system on the main thread: \(h.sinks.joined(separator: ", "))")
        }
    }
    for name in MainThreadIOBaseline.startLater {
        expect(decls.contains { label($0) == name && !$0.nested }, "PB-164 call graph: later step \(name) exists")
    }
    // 5. Round 11 (owner 03.12): the code that runs on the main thread on its own (timers, a poll's answer) touches no
    //    file and waits for nothing, through any helper.
    let cutLater = MainThreadIOBaseline.startLater.union(MainThreadIOBaseline.coldReads)
    let periodic = Set(MainThreadIOBaseline.periodicRoots)
    for name in MainThreadIOBaseline.periodicRoots {
        expect(decls.contains { label($0) == name && !$0.nested }, "PB-164 r11: periodic root \(name) exists")
    }
    for h in MainThreadCallGraph.hits(sources: tree, cut: cutLater, roots: periodic) {
        expect(false, "PB-164 r11: \(h.root) runs on its own on the main thread and touches the file system: \(h.path)")
    }
    for h in MainThreadCallGraph.hits(sources: tree, cut: cutLater, roots: periodic, primitives: MainThreadCallGraph.blockingPrimitives) {
        expect(false, "PB-164 r11: \(h.root) runs on its own on the main thread and waits for other work: \(h.path)")
    }
    // `--pb164-probe A.f,B.g`: any functions, same rules (where a sink comes from)
    if let probe = args.firstIndex(of: "--pb164-probe").flatMap({ $0 + 1 < args.count ? args[$0 + 1] : nil }) {
        let names = Set(probe.split(separator: ",").map(String.init))
        for h in MainThreadCallGraph.hits(sources: tree, cut: MainThreadIOBaseline.startLater.union(MainThreadIOBaseline.coldReads), roots: names) {
            print("PB164 PROBE \(h.root) :: \(h.sinks.joined(separator: ", ")) :: \(h.path)")
        }
    }
    if args.contains("--pb164-waits") {
        for h in MainThreadCallGraph.hits(sources: tree, primitives: MainThreadCallGraph.blockingPrimitives).sorted(by: { $0.root < $1.root }) {
            print("PB164 WAIT \(h.root) :: \(h.sinks.joined(separator: ", ")) :: \(h.path)")
        }
    }
    if args.contains("--pb164-list") {
        for h in startHits { print("PB164 START \(h.root) :: \(h.sinks.joined(separator: ", ")) :: \(h.path)") }
    }
    expect(hits.count <= MainThreadIOBaseline.maxRoots,
           "PB-164 call graph: \(hits.count) main-thread roots reach the file system, at most \(MainThreadIOBaseline.maxRoots)")
    let stale = MainThreadIOBaseline.remainingSinks.union(MainThreadIOBaseline.foundRound10).union(MainThreadIOBaseline.fromMain70e60c6).union(MainThreadIOBaseline.launchPB206).union(MainThreadIOBaseline.daybookSettings).subtracting(reached)
    expect(stale.isEmpty, "PB-164 call graph: fixed, take off the remaining list: \(stale.sorted().joined(separator: ", "))")

    mainThreadCallGraphFixturesPB164()
}

/// PB-164 (fix round 7): the guard on small made-up sources, so it stays meaningful once the app is clean.
func mainThreadCallGraphFixturesPB164() {
    func roots(_ code: String, file: String = "LiveTips/HomeFixture.swift") -> Set<String> {
        let helper = """
        enum Disk {
            static func read() -> Data? { FileManager.default.contents(atPath: "/tmp/x") }
            static func link(data: Data?) -> Int { data?.count ?? 0 }
            static func link(base: String) -> Int { link(data: FileManager.default.contents(atPath: base)) }
            static func cached() -> Data? {
                if Thread.isMainThread { return nil }
                return read()
            }
        }
        """
        let hits = MainThreadCallGraph.hits(sources: [("LiveTipsCore/Disk.swift", helper), (file, code)])
        return Set(hits.map { String($0.root.split(separator: " ").first ?? "") })
    }
    expect(roots("@MainActor final class HomeA {\n    func tick() { _ = Disk.read() }\n}") == ["HomeA.tick"],
           "PB-164 r7 guard: a read one helper call away is caught")
    expect(roots("@MainActor final class HomeB {\n    func go() {\n        Task { _ = Disk.read() }\n    }\n}") == ["HomeB.go"],
           "PB-164 r7 guard: Task {} in a @MainActor type runs on main and is caught")
    expect(roots("@MainActor final class HomeC {\n    func go() {\n        DispatchQueue.global().async {\n            DispatchQueue.main.async { _ = Disk.read() }\n        }\n    }\n}") == ["HomeC.go"],
           "PB-164 r7 guard: a hop back to main inside a background closure is caught")
    expect(roots("@MainActor final class HomeD {\n    func go() {\n        Task.detached { _ = Disk.read() }\n        ioQueue.async { _ = Disk.read() }\n        BackgroundIO.pollQueue.async { _ = Disk.read() }\n    }\n}").isEmpty,
           "PB-164 r7 guard: reads in background closures pass")
    expect(roots("@MainActor final class HomeE {\n    func go() { _ = Disk.cached() }\n}").isEmpty,
           "PB-164 r7 guard: a read only after `if Thread.isMainThread { return }` passes")
    expect(roots("@MainActor final class HomeF {\n    func go(_ d: Data?) { _ = Disk.link(data: d) }\n}").isEmpty,
           "PB-164 r7 guard: the overload without a read is told apart by its label")
    expect(roots("@MainActor final class HomeG {\n    func go() { _ = Disk.link(base: \"/tmp\") }\n}") == ["HomeG.go"],
           "PB-164 r7 guard: the overload with a read is caught")
    expect(roots("@MainActor final class HomeH {\n    func go() { _ = Disk.read() }\n}", file: "LiveTips/SettingsFixture.swift").isEmpty,
           "PB-164 r7 guard: only the six surfaces are roots")
    expect(roots("struct HomeI: View {\n    var body: some View {\n        Text(\"x\").onAppear { save() }\n    }\n    func save() { try? Data().write(to: URL(fileURLWithPath: \"/tmp/y\")) }\n}") == ["HomeI.body", "HomeI.save"],
           "PB-164 r7 guard: a View's body and its helpers are roots, a write counts")
    expect(roots("@MainActor final class HomeJ {\n    var x = 0\n    init(a: Int) { x = a }\n    func go() { _ = Disk.read() }\n    func f() -> Int? { [1].first(where: { $0 > 0 }) }\n}") == ["HomeJ.go"],
           "PB-164 r7 guard: an init before a reader does not hide it")
    expect(roots("@MainActor final class HomeK {\n    convenience init() { self.init(a: 1) }\n    init(a: Int) {}\n    func go() { _ = Disk.read() }\n}") == ["HomeK.go"],
           "PB-164 r7 guard: self.init( is a call, not a declaration")

    // the runtime helper the exports use: written whole, the reason when it fails
    let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb164-export-\(UUID().uuidString).md")
    defer { try? FileManager.default.removeItem(at: tmp) }
    expect(ExportWrite.write(Data("# Weekly sync\n".utf8), to: tmp) == nil, "PB-164 r7: an export is written")
    expect((try? String(contentsOf: tmp, encoding: .utf8)) == "# Weekly sync\n", "PB-164 r7: the export has the text")
    let bad = URL(fileURLWithPath: "/nonexistent-pb164/\(UUID().uuidString)/x.md")
    expect(ExportWrite.write(Data("x".utf8), to: bad) != nil, "PB-164 r7: a failed export returns its reason (shown under the buttons)")
}
