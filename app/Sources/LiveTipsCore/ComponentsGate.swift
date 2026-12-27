import Foundation

/// PB-430: the one check before the app starts a Python tool (Search, the follow-up draft, Prepare, the Meeting Sheet's
/// sources and folder list, the related items). The saved engine path is not empty when the components were never
/// installed (or were removed), so a check of the text alone let the launch fail with the system's "The file python
/// doesn't exist." in the window. The program and its folder must be there; otherwise the window says the components
/// are not installed and offers their install, never a file name or a system error.
public enum ComponentsGate {
    /// The code a tool run answers with when the components are missing (`output["code"]`).
    public static let code = "components_missing"
    /// The shared sentence and the button (i18n keys, en and uk).
    public static let textKey = "components.missing"
    public static let buttonKey = "components.install"

    /// True when the program and the folder the tool runs in are both there.
    public static func installed(python: String, dir: String, isExecutable: (String) -> Bool, exists: (String) -> Bool) -> Bool {
        !python.isEmpty && isExecutable(python) && !dir.isEmpty && exists(dir)
    }

    /// The same check on this Mac's files (file access: off the main thread, PB-164).
    public static func installedOnDisk(python: String, dir: String) -> Bool {
        let fm = FileManager.default
        return installed(python: python, dir: dir, isExecutable: { fm.isExecutableFile(atPath: $0) }, exists: { fm.fileExists(atPath: $0) })
    }

    /// A launch error that means the program is not there (Foundation's "The file ... doesn't exist.", or ENOENT).
    public static func isMissingProgram(_ error: Error) -> Bool {
        let e = error as NSError
        if e.domain == NSCocoaErrorDomain { return [NSFileNoSuchFileError, NSFileReadNoSuchFileError].contains(e.code) }
        if e.domain == NSPOSIXErrorDomain { return e.code == Int(ENOENT) }
        return false
    }

    /// The failed run of a tool, `{"ok": false, "error": <sentence>, "code": "components_missing"}`.
    public static func output(sentence: String) -> [String: Any] { ["ok": false, "error": sentence, "code": code] }
    public static func isMissing(_ output: [String: Any]) -> Bool { (output["code"] as? String) == code }

    /// A launch error for the log: its domain and number only (no path, no question, no title).
    public static func logLine(_ what: String, _ error: Error) -> String {
        let e = error as NSError
        return "\(what): could not start (\(e.domain) \(e.code))"
    }

    /// What the window says when a tool run failed: the components sentence, an app sentence the run already made
    /// readable (`readable` true), or the place's own sentence. The tool's raw text never reaches the window.
    public enum Failure: Equatable {
        case components
        case sentence(String)
        case generic
    }

    public static let readableKey = "readable"

    public static func failure(_ output: [String: Any]) -> Failure {
        if isMissing(output) { return .components }
        if (output[readableKey] as? Bool) == true, let s = output["error"] as? String, !s.isEmpty { return .sentence(s) }
        return .generic
    }
}
