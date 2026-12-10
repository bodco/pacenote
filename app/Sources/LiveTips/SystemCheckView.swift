import SwiftUI
import LiveTipsCore

/// PB-205 (0.32.0 S2): the first onboarding screen checks this Mac before any component installs: macOS from 14.4,
/// Apple Silicon, and the bundled audio helper (a short probe, off the main thread). Each check is one quiet line; a
/// failed one says what is wrong and what to do, with Copy diagnostics. It warns and never blocks Continue.
struct SystemCheckView: View {
    // PB-2: screenshots draw every check as passed from the first frame, the same on every Mac
    @State private var result: SystemCheck.Result? = ShotDemo.active ? SystemCheck.check(os: (15, 0), appleSilicon: true, helper: .starts) : nil

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let r = result {
                ForEach(Array(SystemProbe.lines(r).enumerated()), id: \.offset) { _, l in
                    HStack(alignment: .top, spacing: 8) {
                        Image(systemName: l.ok ? "checkmark.circle" : "exclamationmark.triangle")
                            .foregroundStyle(l.ok ? PN.C.text3 : PN.C.onMe)
                        Text(l.text).font(PN.Font.caption).foregroundStyle(l.ok ? PN.C.text3 : PN.C.text)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                if !r.allOK { Button(L("diag.copy")) { Diagnostics.copyText() }.buttonStyle(.pnTertiary) }
            } else {
                Text(L("sys.check.running")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
        }
        .frame(maxWidth: 520, alignment: .leading)
        .task {
            if ShotDemo.active { return }
            result = await Task.detached(priority: .utility) { SystemProbe.systemCheck() }.value
        }
    }
}
