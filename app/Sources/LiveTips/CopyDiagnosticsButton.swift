import SwiftUI

/// PB-243: the one Copy diagnostics button. Settings > About, Settings > Components, the Setup window and every failed
/// required or optional component row draw this view, so it looks and answers the same everywhere. After a click it says, next to
/// itself, what went to the clipboard and that it can be pasted into the bug report (the same text as the notice, which
/// a Settings or Setup window may not show).
struct CopyDiagnosticsButton: View {
    @State private var copied = false

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Button(L("diag.copy")) {
                copied = false
                Diagnostics.copyText { copied = true }
            }
            .buttonStyle(.pnTertiary)
            if copied {
                Text(L("diag.copied")).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                    .fixedSize(horizontal: false, vertical: true).frame(maxWidth: 260, alignment: .leading)
            }
        }
    }
}
