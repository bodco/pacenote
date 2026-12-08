import Foundation
import LiveTipsCore

/// PB-187: a finished install stays in place after a relaunch. The cause was the app folder: it follows the work folder
/// (Settings, onboarding), the files move only after 1.5 s and only when "<work>/Tools" exists, and the move lived in
/// memory. A clean user has no "Tools" folder, so the install stayed in the old folder and the next launch found an
/// empty one and installed everything again.
func setupRelaunchPB187() {
    let support = "/Users/mike/Library/Application Support/Pacenote"
    let work = "/Users/mike/Documents/Pacenote/Tools/LiveTips"
    func fs(_ present: Set<String>) -> (String) -> Bool { { present.contains($0) } }
    let installed: Set<String> = [support + "/python/bin/python3", support + "/.venv/bin/python", support + "/.venv/pyvenv.cfg"]

    // the launch decision: parts in the default folder, settings point to the work folder -> move them
    expect(AppFolderRecovery.stranded(effective: work, candidates: [support], exists: fs(installed)) == support,
           "PB-187: parts left in the old app folder are found at launch")
    // a finished install at the folder the app looks in: nothing to do
    let home = Set(installed.map { $0.replacingOccurrences(of: support, with: work) })
    expect(AppFolderRecovery.stranded(effective: work, candidates: [support], exists: fs(home)) == nil,
           "PB-187: a finished install in the app folder stays where it is")
    expect(AppFolderRecovery.stranded(effective: support, candidates: [support], exists: fs(installed)) == nil,
           "PB-187: the default folder is not its own old folder")
    // nothing installed anywhere: a first install, not a move
    expect(AppFolderRecovery.stranded(effective: work, candidates: [support], exists: fs([])) == nil, "PB-187: nothing installed, nothing to move")
    // an install cut short after Python: the Python follows, the rest installs
    let onlyPython: Set<String> = [support + "/python/bin/python3"]
    expect(AppFolderRecovery.stranded(effective: work, candidates: [support], exists: fs(onlyPython)) == support, "PB-187: a partial install is moved too")
    // the new folder already holds as much (or more): never move older over newer
    expect(AppFolderRecovery.stranded(effective: work, candidates: [support], exists: fs(installed.union(home))) == nil,
           "PB-187: the folder with the same parts is left alone")
    expect(AppFolderRecovery.stranded(effective: work + "/", candidates: [support], exists: fs(home)) == nil, "PB-187: a trailing slash is the same folder")

    // the dropped move: a clean user's work folder exists, its "Tools" does not
    let existing: Set<String> = ["/Users/mike/Documents/Pacenote"]
    expect(AppFolderRecovery.moveReady(to: work, workRoot: "/Users/mike/Documents/Pacenote", appRoot: "", exists: fs(existing)),
           "PB-187: the move runs when the work folder exists, without a Tools folder in it")
    expect(!AppFolderRecovery.moveReady(to: work, workRoot: "/Users/mike/Documents/Pace", appRoot: "", exists: fs(existing)),
           "PB-187: a half-typed work folder moves nothing")
    expect(!AppFolderRecovery.moveReady(to: "/Users/mike/Elsewhere/App", workRoot: "", appRoot: "/Users/mike/Elsewhere/App", exists: fs(existing)),
           "PB-187: an app folder override waits for its parent folder")
    expect(AppFolderRecovery.moveReady(to: "/Users/mike/Documents/App", workRoot: "", appRoot: "/Users/mike/Documents/App", exists: fs(existing.union(["/Users/mike/Documents"]))),
           "PB-187: an app folder override in an existing folder moves")
    expect(AppFolderRecovery.moveReady(to: support, workRoot: "", appRoot: "", exists: fs(["/Users/mike/Library/Application Support"])),
           "PB-187: back to the default folder")

    // an install cut short: the marker names the steps, the finished ones are not continued
    let all = SetupPlan.base
    expect(InstallResume.marker(for: ["python", "venv", "bogus"]) == "python,venv", "PB-187: marker lists base steps only")
    expect(InstallResume.remaining(marker: nil, missing: all).isEmpty, "PB-187: no marker, no interrupted install")
    expect(InstallResume.remaining(marker: "python,venv,recorder,tips", missing: ["tips", "recorder", "whisper"]) == ["recorder", "tips"],
           "PB-187: only the named steps that are still missing, in install order (whisper was not in the run)")
    expect(InstallResume.remaining(marker: "python,venv", missing: []).isEmpty, "PB-187: a run whose parts all arrived is not interrupted")
    expect(InstallResume.isScratch(".install-3F2A9C1B") && !InstallResume.isScratch(".install-") && !InstallResume.isScratch(InstallResume.markerName),
           "PB-187: the marker is not scratch")

    // the reason line of a check: one line per component with the verdict
    var r = CheckReading()
    r.feed("WHY recorder: recorder.lock against /w/.venv/bin/python: numpy missing, mlx-whisper missing")
    r.feed("MISSING numpy missing, mlx-whisper missing")
    expect(r.verdict == "MISSING numpy missing, mlx-whisper missing" && r.why != nil, "PB-187: the verdict is the last non-WHY line")
    expect(r.logLine(step: "recorder") == "check recorder: recorder.lock against /w/.venv/bin/python: numpy missing, mlx-whisper missing -> MISSING numpy missing, mlx-whisper missing",
           "PB-187: one setup.log line says why")
    var bare = CheckReading(); bare.feed("OK")
    expect(bare.logLine(step: "tips") == "check tips: no reason given -> OK", "PB-187: a check without a reason still logs")

    // wiring: the launch recovery and the move guard are in place, and a check creates no folders
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: app.appendingPathComponent(f), encoding: .utf8)) ?? "" }
    expect(src("Sources/LiveTips/MenuBar.swift").contains("AppFolderMover.recoverStranded()"), "PB-187: launch recovers parts left in the old folder")
    expect(src("Sources/LiveTips/SettingsView.swift").contains("AppFolderRecovery.moveReady"), "PB-187: Settings move uses the work folder guard")
    expect(!src("Sources/LiveTips/SettingsView.swift").contains("guard FileManager.default.fileExists(atPath: (to as NSString).deletingLastPathComponent)"),
           "PB-187: the Tools-folder guard is gone")
    expect(src("Resources/setup.sh").contains("[ \"$MODE\" = check ] || mkdir -p"), "PB-187: setup.sh check creates no folders")
    expect(src("Sources/LiveTips/Setup.swift").contains("InstallResume.markerName") && src("Sources/LiveTips/Setup.swift").contains("noteInterruptedInstall()"),
           "PB-187: an interrupted install is noticed at launch")
}
