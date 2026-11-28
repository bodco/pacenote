// HostSample: a host app on PacenoteCalls. It gives the package what a host provides (storage root, user, org, server
// client, log) and starts a call for one meeting the way a host app does: the meeting's lock first, then the start plan
// (only the live tips window). It is a command line program, so building it never opens a window.
import Foundation
import PacenoteCallsCore
import PacenoteDesign

final class SampleHost: CallHost {
    let storageRoot = FileManager.default.temporaryDirectory.appendingPathComponent("HostSample", isDirectory: true)
    let currentUser: CallUser? = CallUser(id: "user-1", name: "Emily Carter")
    let currentOrg: CallOrg? = CallOrg(id: "org-1", name: "Example Org")
    let server: CallServerClient? = nil          // this sample works without a Pacenote server
    let displayName = "HostSample"
    func log(_ line: String) { print("[host] " + line) }
}

let host = SampleHost()
let event = MeetingCallLock.calendarEventID(eventIdentifier: CommandLine.arguments.dropFirst().first ?? "sample-event",
                                            start: Date(timeIntervalSince1970: 1_800_000_000))
guard let key = MeetingCallLock.key(calendarEventID: event) else { host.log("no meeting key"); exit(2) }

switch MeetingCallLock.acquire(key: key, holder: host.displayName) {
case .failure(let held):
    host.log("not started: the meeting's call runs in " + (held.holder ?? "another app"))
    exit(1)
case .success(let lock):
    let plan = CallStartPlan.plan(for: .hostApp)
    host.log("started for \(host.currentUser?.name ?? "nobody"): tips window \(plan.opensTipsWindow), meeting \(plan.opensMeeting)")
    host.log("theme: \(PNThemeModel.shared.style)")
    lock.release()
}
