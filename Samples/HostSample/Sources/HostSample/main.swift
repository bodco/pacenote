// HostSample: a host app on PacenoteCalls. It gives the package what a host provides (storage root, user, org, server
// client, log, calendar, AI routes, the after-call handler) and runs one call the way a host app does: today's
// calendar, the meeting's call session (its lock), the start plan (only the live tips window), the AI route order of
// the preparation with its route report, and the call ended event. It is a command line program, so building it never
// opens a window.
import Foundation
import PacenoteCallsCore
import PacenoteDesign

/// The host's calendar: one meeting today, with an id in Pacenote's format (as if read from Google directly).
final class SampleCalendar: CallCalendarSource {
    func events(from start: Date, to end: Date) -> [CallCalendarEvent] {
        let at = start.addingTimeInterval(10 * 3600)
        return [CallCalendarEvent(id: CallCalendarEventID.google(eventID: CommandLine.arguments.dropFirst().first ?? "sample-event", start: at),
                                  title: "Weekly sync with David", start: at, end: at.addingTimeInterval(1800), attendees: ["David Brown"])]
    }
}

final class SampleHost: CallHost {
    let storageRoot = FileManager.default.temporaryDirectory.appendingPathComponent("HostSample", isDirectory: true)
    let currentUser: CallUser? = CallUser(id: "user-1", name: "Emily Carter")
    let currentOrg: CallOrg? = CallOrg(id: "org-1", name: "Example Org")
    let server: CallServerClient? = nil          // this sample works without a Pacenote server
    let displayName = "HostSample"
    let calendar: CallCalendarSource? = SampleCalendar()
    /// a model on this Mac, the Claude account the person signed in to in this app, a saved API key
    let aiRoutes = [CallAIRoute(id: "openai-key", kind: .apiKey), CallAIRoute(id: "claude-account", kind: .signedInAccount),
                    CallAIRoute(id: "local", kind: .localModel)]
    func log(_ line: String) { print("[host] " + line) }

    /// The after-call flow: the call syncs through the host's server client only (none here, so nothing is sent).
    func callEnded(_ event: CallEndedEvent) {
        log("call \(event.callID) ended after \(event.durationS) s")
        let body = try? JSONSerialization.data(withJSONObject: ["duration_s": event.durationS])
        CallServerSync.send("v1/calls/" + event.callID, json: body, server: server) { [weak self] r in
            if case .failure = r { self?.log("not synced: no server") }
        }
    }
}

let host = SampleHost()
guard let meeting = CallCalendarDay.events(on: Date(), from: host.calendar).first else { host.log("no meeting today"); exit(2) }

switch CallSession.start(host: host, calendarEventID: meeting.id) {
case .failure(let held):
    host.log("not started: the meeting's call runs in " + (held.holder ?? "another app"))
    exit(1)
case .success(let session):
    let plan = CallStartPlan.plan(for: .hostApp)
    host.log("started \(meeting.title) for \(host.currentUser?.name ?? "nobody"): tips window \(plan.opensTipsWindow), meeting \(plan.opensMeeting)")
    let order = CallAIRoutePlan.order(job: .prep, available: host.aiRoutes)
    let report = CallAIRouteReport.run(job: .prep, order: order) { $0.kind == .localModel ? .failed("not downloaded") : .answered }
    host.log("AI route: " + report.line)
    host.log("theme: \(PNThemeModel.shared.style)")
    session.end()
}
