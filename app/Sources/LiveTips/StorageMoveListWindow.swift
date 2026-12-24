import AppKit
import SwiftUI
import LiveTipsCore

// PB-372: the list of projects that wait for a move after "Use this for all my projects". It opens only when the person
// asks (the button in Settings > Storage, or right after Confirm on the first-start screen), never at start. The person
// ticks the projects to go on with; each gets its own window with the dry run, and nothing moves before the person
// confirms there. "Stop asking" clears the whole list and changes no project mode and no account default.
// The logic is in LiveTipsCore/StorageMoveList.swift (checked by CoreChecks).

@MainActor
final class StorageMoveListModel: ObservableObject {
    @Published var rows: [StorageMoveList.Row]
    @Published var ticked: Set<String> = []
    var onGoOn: ([String]) -> Void = { _ in }
    var onStop: () -> Void = {}
    var onClose: () -> Void = {}

    init(rows: [StorageMoveList.Row]) { self.rows = rows }

    var chosen: [String] { StorageMoveList.selected(rows, ticked: ticked) }

    func toggle(_ slug: String) {
        if ticked.contains(slug) { ticked.remove(slug) } else { ticked.insert(slug) }
    }
}

struct StorageMoveListView: View {
    @ObservedObject var model: StorageMoveListModel

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(L("storage.moveList.title")).font(PN.sys(15, .semibold))
            Text(L("storage.moveList.sub")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            ScrollView {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(model.rows, id: \.slug) { r in
                        Toggle(isOn: Binding(get: { model.ticked.contains(r.slug) }, set: { _ in model.toggle(r.slug) })) {
                            Text(L("storage.moveList.row", ["project": r.name, "mode": StorageModeText.name(r.target)])).font(PN.Font.caption)
                        }
                    }
                }.frame(maxWidth: .infinity, alignment: .leading)
            }
            HStack {
                Button(L(model.chosen.count == model.rows.count ? "storage.moveList.none" : "storage.moveList.all")) {
                    model.ticked = model.chosen.count == model.rows.count ? [] : Set(model.rows.map(\.slug))
                }.buttonStyle(.pnTertiary)
                Spacer()
            }
            HStack {
                Button(L("storage.moveList.stop")) { model.onStop() }.buttonStyle(.pnTertiary)
                Button(L("common.close")) { model.onClose() }.buttonStyle(.pnTertiary).keyboardShortcut(.cancelAction)
                Spacer()
                Button(L("storage.moveList.go", ["n": "\(model.chosen.count)"])) { model.onGoOn(model.chosen) }
                    .buttonStyle(.pnPrimary).disabled(model.chosen.isEmpty)
            }
        }
        .padding(20).frame(width: 520, height: 380)
    }
}

@MainActor
enum StorageMoveListWindow {
    static var window: NSWindow?
    private static var observer: NSObjectProtocol?

    static func show() {
        if let w = window { w.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true); return }
        let rows = StorageSwitchWindow.moveRows()
        guard !rows.isEmpty else { return }
        let model = StorageMoveListModel(rows: rows)
        model.onGoOn = { slugs in close(); StorageSwitchWindow.goOn(slugs) }
        model.onStop = { StorageSwitchWindow.stopAsking(); close() }
        model.onClose = { close() }
        let w = NSWindow(contentViewController: NSHostingController(rootView: Localized { StorageMoveListView(model: model) }))
        w.styleMask = [.titled, .closable]
        w.title = L("storage.moveList.title")
        w.isReleasedWhenClosed = false
        w.tabbingMode = .disallowed
        w.level = .floating
        window = w
        observer = NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification, object: w, queue: .main) { _ in
            MainActor.assumeIsolated {
                if let o = observer { NotificationCenter.default.removeObserver(o) }
                observer = nil; window = nil
            }
        }
        w.center(); w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    static func close() { window?.close() }
}
