import AppKit
import LiveTipsCore
import SwiftUI

// PB-122 app-T8 (SX3, spec 1A.4 and 4.6): what the person sees of the M3 copy of a project. The read-only line, the
// synced-folder notice (once), the restore notices and "Removed from your folder, still on the server" with Delete from
// server and Keep for each own file. The logic is M3CopyService (LiveTipsCore, CoreChecks sx3CheckT8); this view only
// shows its list and passes the person's click on. Nothing here deletes anything by itself.

/// The view state of one project's M3 copy, fed by M3CopyService's ports.
@MainActor
final class OwnFilesModel: ObservableObject {
    @Published private(set) var removed: [String] = []
    @Published private(set) var notices: [M3Copy.Notice] = []
    @Published private(set) var busy = Set<String>()
    @Published var syncedFolder = false
    private(set) var service: M3CopyService?

    init(removed: [String] = [], notices: [M3Copy.Notice] = [], syncedFolder: Bool = false) {
        self.removed = removed; self.notices = notices; self.syncedFolder = syncedFolder
    }

    /// The ports' notify and removedChanged go to the main actor.
    func attach(_ s: M3CopyService) {
        service = s
        removed = s.removed
    }

    nonisolated func notify(_ n: M3Copy.Notice) {
        DispatchQueue.main.async { MainActor.assumeIsolated { if !self.notices.contains(n) { self.notices.append(n) } } }
    }

    nonisolated func removedChanged(_ list: [String]) {
        DispatchQueue.main.async { MainActor.assumeIsolated { self.removed = list } }
    }

    func dismiss(_ n: M3Copy.Notice) { notices.removeAll { $0 == n } }

    func keep(_ rel: String) {
        guard let s = service else { return }
        s.keep(rel)
        removed = s.removed
    }

    func delete(_ rel: String) {
        guard let s = service, !busy.contains(rel) else { return }
        busy.insert(rel)
        Task {
            _ = await s.deleteFromServer(rel)
            busy.remove(rel)
            removed = s.removed
        }
    }
}

/// The M3 part of the project's Storage page (spec 1A.6).
struct OwnFilesView: View {
    @ObservedObject var model: OwnFilesModel
    @Environment(\.pnTheme) private var t

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(L("storage.copy.readOnly")).font(t.homeText(13)).foregroundStyle(PN.C.text2)
                .fixedSize(horizontal: false, vertical: true)
            if model.syncedFolder {
                note(L(M3Copy.Notice.syncedFolder.textKey), dismiss: nil)
            }
            ForEach(Array(model.notices.enumerated()), id: \.offset) { _, n in
                // PB-122-int-M: a restore says the section 5 text and offers the Replaced versions folder
                if let a = M3Copy.restoredNoticeArgs(n), case let .restored(_, folder, _) = n {
                    note(L(M3Copy.restoredNoticeKey, a), open: folder) { model.dismiss(n) }
                } else {
                    note(L(n.textKey, n.args)) { model.dismiss(n) }
                }
            }
            if !model.removed.isEmpty { removedSection }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func note(_ text: String, open folder: String? = nil, dismiss: (() -> Void)?) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(text).font(t.homeText(13)).foregroundStyle(PN.C.text)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            if let folder, !folder.isEmpty {
                Button(L("storage.overwritten.open")) { NSWorkspace.shared.open(URL(fileURLWithPath: folder, isDirectory: true)) }
                    .buttonStyle(.pnTertiary).fixedSize()
            }
            if let dismiss {
                Button(L("common.ok")) { dismiss() }.buttonStyle(.pnTertiary).fixedSize()
            }
        }
        .padding(12)
        .background(RoundedRectangle(cornerRadius: 6).fill(PN.C.surface2))
    }

    private var removedSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(L("storage.ownRemoved.title")).font(t.homeText(14, .semibold)).foregroundStyle(PN.C.text)
            Text(L("storage.ownRemoved.sub")).font(t.homeText(12)).foregroundStyle(PN.C.text3)
                .fixedSize(horizontal: false, vertical: true)
            VStack(spacing: 0) {
                ForEach(model.removed, id: \.self) { rel in
                    HStack(spacing: 10) {
                        Text(rel).font(t.homeMono(12)).foregroundStyle(PN.C.text2)
                            .lineLimit(1).truncationMode(.middle)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        Button(L("storage.ownRemoved.keep")) { model.keep(rel) }
                            .buttonStyle(.pnTertiary).fixedSize()
                        Button(L("storage.ownRemoved.delete")) { model.delete(rel) }
                            .buttonStyle(.pnSecondary).fixedSize()
                            .disabled(model.busy.contains(rel))
                    }
                    .padding(.vertical, 8)
                    .overlay(alignment: .bottom) { Rectangle().fill(PN.C.rule).frame(height: 1) }
                }
            }
        }
    }
}

/// PB-122-int-M: the copy page of one M3 project in its own window, fed by `M3Host` (the same model its service's
/// notices go to). The project's Storage page opens it with one call: `OwnFilesWindow.show(slug:name:)`.
@MainActor
enum OwnFilesWindow {
    private static var windows: [String: NSWindow] = [:]

    static func show(slug: String, name: String) {
        guard SignInGate.pass("own files", again: { show(slug: slug, name: name) }) else { return }      // PB-443
        // the view is built again on every show: after M3 -> M2 -> M3 M3Host has a new model for the slug
        let host = NSHostingController(rootView: ScrollView { OwnFilesView(model: M3Host.shared.model(slug: slug)) })
        if let w = windows[slug] {
            w.contentViewController = host
            w.title = name
            w.setContentSize(NSSize(width: 620, height: 420))
            w.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            return
        }
        let w = NSWindow(contentViewController: host)
        w.title = name
        w.isReleasedWhenClosed = false
        w.setContentSize(NSSize(width: 620, height: 420))
        w.center()
        windows[slug] = w
        w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
}

// Appshots (`--render-sheet-shots`, prefix `sx3-own-files`): the copy with nothing to say, a restore notice, the synced
// folder notice and the removed list (one long path). Demo data only; nothing is read from disk, nothing runs.
// Registered in `SheetShots.scenes()`.
extension SheetShots {
    func sx3OwnFilesScenes() -> [Scene] {
        let folder = "~/Library/Application Support/Pacenote/overwritten/northwind-sales/"
        func scene(_ name: String, height: CGFloat = 420, _ make: @escaping () -> OwnFilesModel) -> Scene {
            Scene(name: "sx3-own-files-" + name, size: NSSize(width: 620, height: height), make: { [unowned self] in
                let m = make()
                keep.append(m)
                return AnyView(OwnFilesView(model: m))
            }, still: true)
        }
        return [
            scene("quiet", height: 160) { OwnFilesModel() },
            scene("restored", height: 260) {
                OwnFilesModel(notices: [.restored(file: "live/2026-12-08-weekly-sync-with-emily/notes.md", folder: folder, days: 30)])
            },
            scene("synced", height: 220) { OwnFilesModel(syncedFolder: true) },
            scene("removed", height: 420) {
                OwnFilesModel(removed: ["contracts/northwind-pilot-terms.pdf", "notes/pricing-questions-for-mike.md",
                                        "research/market/2026/northwind-sales-quarterly-review-with-the-leadership-team.xlsx"])
            },
        ]
    }
}
