import SwiftUI
import AppKit
import LiveTipsCore

/// PB-365 (PB-29 P4, spec 4.4 step 8): "A preparation from the phone exists" with an Open button, on the call's page and on
/// the Up next card. The person decides: Open shows the server's preparation in the browser (the phone app's page of that
/// event, `/m/#/event/<key>`), and the Mac does not import it, does not change its own sheet and does not mark anything
/// prepared. The line goes away once the Mac has prepared the call later than the server did (`PhonePrep.noticeShows`).
struct ServerPrepNotice: View {
    let event: CalendarService.CalEvent?
    /// When this Mac's own sheet of the call was last built or refreshed (ISO, as the sheet keeps it), nil when none.
    var ownPreparedAt: String?
    /// The Up next card has no sheet in memory: the prepared call's base, whose `.sheet.json` gives the time. It is read
    /// off the main thread and only when the server has a preparation of this event (rare), never in `body`.
    var sheetBase: String?
    /// Changes when the card's preparation state changes (a refresh keeps the same base), so the time is read again.
    var sheetState: String = ""
    @ObservedObject private var sync = PhonePrepSync.shared
    @State private var baseTime: Date?
    @State private var loadedFor: String?

    var body: some View {
        let candidate = sync.serverNotice(for: event, ownPreparedAt: nil)
        let key = candidate == nil ? nil : sheetBase.map { $0 + "|" + sheetState }
        let own = PhonePrep.parseTime(ownPreparedAt) ?? baseTime
        Group {
            // with a sheet to read, nothing shows until its time is known (no flash on a call the Mac prepared later)
            if candidate != nil, key == nil || loadedFor == key, let n = sync.serverNotice(for: event, ownPreparedAt: own) {
                HStack(spacing: 8) {
                    Text(L("phoneprep.serverExists")).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 4)
                    Button(L("phoneprep.open")) {
                        let base = PacenoteServer.baseURL(override: UserDefaults.standard.string(forKey: "pacenoteServerURL"))
                        if let u = PhonePrep.openURL(base: base, n) { NSWorkspace.shared.open(u) }
                    }.buttonStyle(.pnBar).help(L("phoneprep.open.help"))
                }
            }
        }
        .task(id: key) {
            guard let key, let b = sheetBase, !b.isEmpty else { baseTime = nil; loadedFor = key; return }
            let path = CallLayout.sidecar(b, ".sheet.json")
            let t = await Task.detached(priority: .utility) { () -> Date? in
                (try? Data(contentsOf: URL(fileURLWithPath: path))).flatMap { PhonePrep.sheetTime(json: $0) }
            }.value
            baseTime = t; loadedFor = key
        }
    }
}
