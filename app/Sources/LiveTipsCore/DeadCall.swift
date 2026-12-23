import Foundation

/// PB-172: a recorder that dies while the speech model loads (killed, crashed, out of memory) never writes "stopped",
/// so state/status.json kept saying `loading_model` and Home, the menu and the tips window went on showing a running
/// call (after a relaunch too). The rules here decide when a "live" status belongs to a recorder that is gone and how
/// the status is closed. Pure: the process checks come in as closures.
public enum DeadCall {
    /// The status is live (recording, standby, loading the model) but no recorder is behind it: this app's own recorder
    /// is not running and the pid the recorder wrote is missing or dead (or reused by a process that started after the
    /// status was last written). A live pid of another copy of the app's recorder keeps the call (an orphan recorder
    /// is finished by its End call).
    public static func isDead(statusState: String, engineRunning: Bool, recorderPid: Int32?,
                              pidAlive: (Int32) -> Bool, pidStartedAfterStatus: (Int32) -> Bool = { _ in false }) -> Bool {
        guard CallLiveState.liveStates.contains(statusState), !engineRunning else { return false }
        guard let pid = recorderPid else { return true }
        return !pidAlive(pid) || pidStartedAfterStatus(pid)
    }

    /// The status JSON with `state` = "stopped" (every other field kept, so the call's file and lines stay readable),
    /// `stopped_at` and `closed_by` = "app" (the recorder never closed it). nil when the data is not a status object.
    public static func stoppedStatus(_ data: Data, at: Date) -> Data? {
        guard var o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return nil }
        let f = DateFormatter(); f.dateFormat = "HH:mm:ss"
        o["state"] = "stopped"
        o["stopped_at"] = f.string(from: at)
        o["closed_by"] = "app"
        return try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])
    }

    /// The recorder's pid file (state/pid next to status.json), nil when missing or unreadable.
    public static func recorderPid(statusPath: String) -> Int32? {
        let p = ((statusPath as NSString).deletingLastPathComponent as NSString).appendingPathComponent("pid")
        guard let s = try? String(contentsOfFile: p, encoding: .utf8), let n = Int32(s.trimmingCharacters(in: .whitespacesAndNewlines)),
              n > 1 else { return nil }
        return n
    }

    /// kill(pid, 0) only asks whether the process exists (never terminates it on macOS).
    public static func pidAlive(_ pid: Int32) -> Bool { kill(pid, 0) == 0 || errno == EPERM }

    /// Rewrites status.json as stopped when it is live and nothing is behind it. Returns true when it did. Safe to call
    /// from any queue (one small file); a status the recorder rewrites meanwhile only loses the race harmlessly.
    @discardableResult
    public static func closeIfDead(statusPath: String, engineRunning: Bool, now: Date = Date(),
                                   pidAlive: (Int32) -> Bool = DeadCall.pidAlive) -> Bool {
        guard let d = FileManager.default.contents(atPath: statusPath),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
              let state = o["state"] as? String else { return false }
        let written = (try? FileManager.default.attributesOfItem(atPath: statusPath))?[.modificationDate] as? Date
        let dead = isDead(statusState: state, engineRunning: engineRunning, recorderPid: recorderPid(statusPath: statusPath),
                          pidAlive: pidAlive,
                          pidStartedAfterStatus: { pid in
                              guard let s = CallActive.processStart(pid), let w = written else { return false }
                              return s > w.addingTimeInterval(5)
                          })
        guard dead, let out = stoppedStatus(d, at: now) else { return false }
        return (try? out.write(to: URL(fileURLWithPath: statusPath), options: .atomic)) != nil
    }

    /// End call on an orphan recorder (an earlier app run started it, so no poll of this run watches it): the recorder
    /// does not read its stop file while the speech model loads and SIGTERM ends it there without a "stopped" status.
    /// Sends the signal once, waits up to `probes` x `interval` (1.5 s by default) for the pid to die, then closes the
    /// status. A recorder still alive after the wait has its signal handlers (it is past the load) and writes "stopped"
    /// itself, so its status is left alone and false comes back. With no live pid the status is closed without a signal.
    @discardableResult
    public static func stopOrphan(statusPath: String, probes: Int = 30, interval: TimeInterval = 0.05,
                                  signal: (Int32) -> Void = { _ = kill($0, SIGTERM) },
                                  pidAlive alive: (Int32) -> Bool = DeadCall.pidAlive,
                                  sleep: (TimeInterval) -> Void = { Thread.sleep(forTimeInterval: $0) }) -> Bool {
        if let pid = recorderPid(statusPath: statusPath), alive(pid) {
            signal(pid)
            var left = probes
            while alive(pid) {
                guard left > 0 else { return false }
                left -= 1
                sleep(interval)
            }
        }
        return closeIfDead(statusPath: statusPath, engineRunning: false, pidAlive: alive)
    }

    /// A call with no transcript line has nothing for the notes after the call, the Notion page, the tasks or the judge.
    public static func skipsNotes(lines: Int) -> Bool { lines <= 0 }

    /// PB-335: the recorder state that registers a call's files in the workspace at the start: only `recording`, the
    /// same state that makes the reason `silence` (`NothingRecorded.reason`). The model load and standby register
    /// nothing, so a call stopped there is never in the manifest and no upload pass sends it; the after-call register
    /// still takes every call that recorded.
    public static func registersAtStart(state: String) -> Bool { state == "recording" }

    /// PB-335: a call that left no trace: the recorder ended before it recorded anything (the reason file says
    /// `model_loading` or `not_started`), no recording file exists for it and its transcript was not written after the
    /// reason. Such a call is not registered in the workspace and not sent to the server; its files stay on disk.
    /// `silence` (audio, no speech), a missing or unreadable reason, a recording or a later write all mean: keep the call.
    public static func leavesNoTrace(transcript: String, fm: FileManager = .default) -> Bool {
        let norec = NothingRecorded.path(transcript: transcript)
        guard let data = fm.contents(atPath: norec),
              let why = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["reason"] as? String,
              why == "model_loading" || why == "not_started" else { return false }
        let video = RecordingFiles.folder(transcript: transcript), stem = RecordingFiles.stem(transcript: transcript)
        if ((try? fm.contentsOfDirectory(atPath: video)) ?? []).contains(where: { $0.hasPrefix(stem + ".recording") }) { return false }
        func modified(_ p: String) -> Date? { (try? fm.attributesOfItem(atPath: p))?[.modificationDate] as? Date }
        if let t = modified(transcript), let n = modified(norec), t.timeIntervalSince(n) > 2 { return false }
        return true
    }
}
