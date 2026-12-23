import SwiftUI
import LiveTipsCore

/// PB-122-int-C (D7, docs/specs/PB-122-int-integration.md): the Home line "Files waiting for the server: N". It shows at
/// once when the server cannot be reached and something waits, or when a file of a call that ended waited 2 minutes
/// (WorkspaceService.pendingBanner). The counts come from the workspace manifest as the last pass read it
/// (WorkspacePending); nothing here reads the disk. Only with the flag `sx3` on.
/// PB-332: a file that keeps failing is not waiting: it shows here as "Not synced: N" with the reason of the first one
/// (WorkspaceService.notSyncedLine); it is tried again after a backoff of up to an hour.
struct SX3PendingBanner: View {
    @ObservedObject private var pending = WorkspacePending.shared
    @Environment(\.pnTheme) private var t

    var body: some View {
        if SX3Flag.on(SettingsWindow.model.config) {
            let b = pending.banner, held = WorkspaceService.notSyncedLine(pending.entries)
            if b != nil || held != nil {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text("↑").font(t.homeText(14)).foregroundStyle(PN.C.notreadyText)
                    VStack(alignment: .leading, spacing: 2) {
                        if let b {
                            Text(L(b.key, b.args)).font(t.homeText(14)).foregroundStyle(PN.C.text)
                            Text(L(pending.reachable ? "storage.pending.sub" : "storage.serverDown"))
                                .font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                        }
                        if let held {
                            Text(L(held.key, held.args)).font(t.homeText(14)).foregroundStyle(PN.C.text)
                            Text(L(held.reasonKey))
                                .font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                .accessibilityElement(children: .combine)
            }
        }
    }
}
