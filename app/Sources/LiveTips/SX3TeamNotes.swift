import SwiftUI
import LiveTipsCore

/// PB-122 app-T11 (SX3): one quiet line of an M1 team note (see SX3TeamNotes). Nothing when the key is nil.
struct SX3NoteLine: View {
    let key: String?
    var inset: CGFloat = 20
    var body: some View {
        if let key {
            Text(L(key)).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, inset).padding(.vertical, 6)
        }
    }
}

/// The call page line: the project stays on this Mac, so what the team sees follows the sync rules.
struct SX3CallNote: View {
    let file: String
    @ObservedObject private var sync = CallSyncService.shared
    var body: some View {
        SX3NoteLine(key: key, inset: 0)
    }

    private var key: String? {
        let on = SX3Flag.on(AppConfig.cached(from: AppPaths.config) ?? AppConfig.load(from: AppPaths.config))
        guard on, let p = PyTool.project(of: file).project else { return nil }
        return SX3TeamNotes.callNote(mode: sync.mode(of: p), linkedToOrg: p.linkedToOrgProject, flagOn: on)
    }
}
