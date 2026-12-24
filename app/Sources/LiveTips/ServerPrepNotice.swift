import SwiftUI
import AppKit
import LiveTipsCore

/// PB-365 (PB-29 P4, spec 4.4 step 8): "A preparation from the phone exists" with an Open button, on the call's page and on
/// the Up next card. The person decides: Open shows the server's preparation in the browser (the phone app page), and the
/// Mac does not import it, does not change its own sheet and does not mark anything prepared. The line goes away once the
/// Mac has prepared the call later than the server did (`PhonePrep.noticeShows`).
struct ServerPrepNotice: View {
    let event: CalendarService.CalEvent?
    /// When this Mac's own sheet of the call was last built or refreshed (ISO, as the sheet keeps it), nil when none.
    var ownPreparedAt: String?
    @ObservedObject private var sync = PhonePrepSync.shared

    var body: some View {
        if let n = sync.serverNotice(for: event, ownPreparedAt: PhonePrep.parseTime(ownPreparedAt)) {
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
}
