import SwiftUI
import LiveTipsCore

/// PB-122-int-C (D7, docs/specs/PB-122-int-integration.md): the Home line "Files waiting for the server: N". It shows at
/// once when the server cannot be reached and something waits, or when a file of a call that ended waited 2 minutes
/// (WorkspaceService.pendingBanner). The counts come from the workspace manifest as the last pass read it
/// (WorkspacePending); nothing here reads the disk. Only with the flag `sx3` on.
struct SX3PendingBanner: View {
    @ObservedObject private var pending = WorkspacePending.shared
    @Environment(\.pnTheme) private var t

    var body: some View {
        if SX3Flag.on(SettingsWindow.model.config), let b = pending.banner {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("↑").font(t.homeText(14)).foregroundStyle(PN.C.notreadyText)
                VStack(alignment: .leading, spacing: 2) {
                    Text(L(b.key, b.args)).font(t.homeText(14)).foregroundStyle(PN.C.text)
                    Text(L(pending.reachable ? "storage.pending.sub" : "storage.serverDown"))
                        .font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                }
            }
            .accessibilityElement(children: .combine)
        }
    }
}
