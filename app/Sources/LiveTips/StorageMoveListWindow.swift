import AppKit
import SwiftUI
import LiveTipsCore

// PB-372 (owner's word 24.12): after "Use this for all my projects" ONE window asks about all listed projects, once. Every
// project is ticked; the existing dry run of each project (StorageSwitchHost.load, read only, one at a time) gives its
// size, what is left out and its warnings, summed at the top. One button hands the ticked projects to StorageMoveBatch,
// which moves them one after another in the background with no question per project (progress and failures in
// Settings > Storage). Not now or closing the window ends the asking for good: the saved list is cleared, nothing opens
// again at a start, and "Use this for all my projects" in Settings > Storage opens this window again.
// The logic is in LiveTipsCore/StorageMoveList.swift (checked by CoreChecks).

@MainActor
final class StorageMoveListModel: ObservableObject {
    @Published var rows: [StorageMoveList.Row]
    @Published var states: [String: StorageMoveList.State]
    @Published var ticked: Set<String>
    /// The checked hosts (no window); the batch starts the ticked ones from where their check stopped.
    private(set) var hosts: [String: StorageSwitchHost] = [:]
    private var checks: Task<Void, Never>?
    var onMove: ([String]) -> Void = { _ in }
    var onNotNow: () -> Void = {}

    init(rows: [StorageMoveList.Row], states: [String: StorageMoveList.State] = [:], ticked: Set<String>? = nil) {
        self.rows = rows; self.states = states
        self.ticked = ticked ?? StorageMoveList.initialTicked(rows)       // every project ticked
    }

    var target: StorageMode? { rows.first?.target }
    var chosen: [String] { StorageMoveList.toMove(rows, states: states, ticked: ticked) }
    var totals: StorageMoveList.Totals { StorageMoveList.totals(rows, states: states, ticked: ticked) }
    var stillChecking: Int { StorageMoveList.checking(states, rows: rows) }
    var canMove: Bool { StorageMoveList.canMove(rows, states: states, ticked: ticked) }

    func toggle(_ slug: String) {
        guard states[slug]?.canMove == true else { return }
        if ticked.contains(slug) { ticked.remove(slug) } else { ticked.insert(slug) }
    }

    /// The dry run of each project, one at a time (the engine lists a whole project; nothing is changed by it).
    func check() {
        checks = Task { @MainActor in
            for r in rows {
                if Task.isCancelled { return }
                guard let p = SettingsWindow.model.registry.project(slug: r.slug) else {
                    set(r.slug, .cannot(MigrationText("storage.moveList.gone"))); continue
                }
                let h = StorageSwitchHost(project: p, target: r.target, firstRun: true)
                hosts[r.slug] = h
                h.load()
                for await st in h.$stage.values where st != .checking { break }
                if Task.isCancelled { return }
                set(r.slug, Self.state(of: h))
            }
        }
    }

    private func set(_ slug: String, _ s: StorageMoveList.State) {
        states[slug] = s
        if !s.canMove { ticked.remove(slug); hosts[slug] = nil }
    }

    /// The window closes: the checks stop and the hosts that will not move are let go (they wrote nothing).
    func stop(keepHosts: Bool) {
        checks?.cancel(); checks = nil
        if !keepHosts { hosts = [:] }
    }

    /// Where the check of a project stopped, as a row of the window.
    static func state(of h: StorageSwitchHost) -> StorageMoveList.State {
        switch h.stage {
        case .migration(let s, _) where s.phase == .dryRun:
            return s.canStart ? .ready(.migration(s)) : .cannot(MigrationText("storage.moveList.nothing"))
        case .confirmSwitch:
            guard let f = h.flow, f.canConfirm else { return .cannot(MigrationText("storage.moveList.nothing")) }
            return .ready(.switching(f))
        case .refused(let t), .result(let t, _):
            return .cannot(t)
        default:
            return .cannot(MigrationText("storage.moveList.nothing"))
        }
    }
}

struct StorageMoveListView: View {
    @ObservedObject var model: StorageMoveListModel

    private func T(_ t: MigrationText) -> String { L(t.key, t.args) }
    private func size(_ b: Int64) -> String { StorageMigrationScreen.size(b) }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(L("storage.moveList.title", ["mode": model.target.map { StorageModeText.name($0) } ?? ""])).font(PN.sys(15, .semibold))
            Text(L("storage.moveList.sub")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            summary
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    ForEach(model.rows, id: \.slug) { r in row(r) }
                }.frame(maxWidth: .infinity, alignment: .leading)
            }
            HStack {
                Button(L("storage.moveList.notNow")) { model.onNotNow() }.buttonStyle(.pnTertiary).keyboardShortcut(.cancelAction)
                Spacer()
                Button(L("storage.moveList.move", ["n": "\(model.chosen.count)"])) { model.onMove(model.chosen) }
                    .buttonStyle(.pnPrimary).disabled(!model.canMove)
            }
        }
        .padding(20).frame(width: 560, height: 520)
    }

    @ViewBuilder private var summary: some View {
        let t = model.totals
        VStack(alignment: .leading, spacing: 4) {
            if model.stillChecking > 0 {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text(L("storage.moveList.checking", ["done": "\(model.rows.count - model.stillChecking)", "n": "\(model.rows.count)"]))
                        .font(PN.Font.caption)
                }
            }
            Text(L("storage.moveList.total", ["projects": "\(t.projects)", "n": "\(t.files)", "size": size(t.bytes)]))
                .font(PN.sys(13, .medium))
            if t.leftOutFiles > 0 {
                Text(L("storage.migrate.excluded", ["n": "\(t.leftOutFiles)", "size": size(t.leftOutBytes)])).font(PN.Font.caption)
            }
            if t.warned > 0 {
                Text(L("storage.moveList.warned", ["n": "\(t.warned)"])).font(PN.Font.caption)
            }
            if let to = model.target, to != .local {
                // PB-438: each move to the server sends the project's calls first (CallSyncService.registerForMove)
                Text(L("storage.moveList.callsFirst")).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
            }
            if t.removeFiles > 0 {
                Text(L("storage.moveList.removeNote", ["n": "\(t.removeFiles)", "size": size(t.removeBytes)]))
                    .font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(10).frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 8).fill(PN.C.accent.opacity(0.08)))
    }

    @ViewBuilder private func row(_ r: StorageMoveList.Row) -> some View {
        let state = model.states[r.slug] ?? .checking
        VStack(alignment: .leading, spacing: 3) {
            Toggle(isOn: Binding(get: { model.ticked.contains(r.slug) }, set: { _ in model.toggle(r.slug) })) {
                Text(r.name).font(PN.sys(12, .semibold))
            }
            .disabled(!state.canMove)
            Group {
                switch state {
                case .checking:
                    Text(L("storage.switch.checking"))
                case .ready(let c):
                    Text(c.leftOutFiles > 0
                         ? L("storage.moveList.row.left", ["n": "\(c.files)", "size": size(c.bytes), "left": "\(c.leftOutFiles)", "leftSize": size(c.leftOutBytes)])
                         : L("storage.moveList.row", ["n": "\(c.files)", "size": size(c.bytes)]))
                    ForEach(Array(c.warnings.enumerated()), id: \.offset) { _, w in
                        HStack(alignment: .top, spacing: 6) {
                            Image(systemName: "exclamationmark.triangle").foregroundStyle(PN.C.text3)
                            Text(T(w)).fixedSize(horizontal: false, vertical: true)
                        }
                    }
                case .cannot(let t):
                    Text(L("storage.moveList.cannot", ["reason": T(t)])).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                }
            }
            .font(PN.Font.caption).padding(.leading, 26)
        }
    }
}

@MainActor
enum StorageMoveListWindow {
    static var window: NSWindow?
    private static var model: StorageMoveListModel?
    private static var observer: NSObjectProtocol?

    /// Opens the window for the saved list and marks it asked: a start never opens it again (StorageFirstRunWindow).
    static func show() {
        guard SignInGate.pass("storage move list", again: { show() }) else { return }      // PB-443
        if let w = window { w.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true); return }
        let rows = StorageSwitchWindow.moveRows()
        UserDefaults.standard.set(true, forKey: StorageFirstRunWindow.moveAskedKey)
        guard !rows.isEmpty else { UserDefaults.standard.removeObject(forKey: StorageFirstRunWindow.pendingMoveKey); return }
        let m = StorageMoveListModel(rows: rows)
        m.onMove = { slugs in answer(move: slugs) }
        m.onNotNow = { answer(move: nil) }
        model = m
        let w = NSWindow(contentViewController: NSHostingController(rootView: Localized { StorageMoveListView(model: m) }))
        w.styleMask = [.titled, .closable]
        w.title = L("storage.moveList.window")
        w.isReleasedWhenClosed = false
        w.tabbingMode = .disallowed
        window = w
        // the title bar is Not now too
        observer = NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification, object: w, queue: .main) { _ in
            MainActor.assumeIsolated { answer(move: nil, closing: true) }
        }
        w.center(); w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        AppLog.app("sx3 move list: shown, \(rows.count) projects")
        m.check()
    }

    /// The one answer. Move: the ticked projects go to the batch with their checked hosts. Not now or a close: nothing
    /// moves. Either way the saved list is cleared, so the asking ends for good.
    private static func answer(move slugs: [String]?, closing: Bool = false) {
        guard let m = model else { return }
        model = nil
        if let o = observer { NotificationCenter.default.removeObserver(o) }
        observer = nil
        m.stop(keepHosts: slugs != nil)
        UserDefaults.standard.removeObject(forKey: StorageFirstRunWindow.pendingMoveKey)
        if let slugs, let target = m.target, !slugs.isEmpty {
            AppLog.app("sx3 move list: move \(slugs.count) of \(m.rows.count) to \(target.rawValue)")
            StorageMoveBatch.shared.start(target: target, slugs: slugs, checked: m.hosts)
        } else {
            AppLog.app("sx3 move list: not now, the list is cleared")
        }
        let w = window
        window = nil
        if !closing { w?.close() }
    }

    /// A new default: the window on screen was for the old one (nothing moves, the list is cleared).
    static func close() { window?.close() }
}

/// The question before files are removed from this Mac after a move to the Pacenote server (4.6), asked once for all
/// moved projects of the batch: the existing removal text with the summed count and size. Keep or a close removes nothing.
@MainActor
enum StorageMoveDeleteWindow {
    private static var window: NSWindow?
    private static var observer: NSObjectProtocol?
    private static var reply: ((Bool) -> Void)?

    static func ask(count: Int, bytes: Int64, projects: Int) async -> Bool {
        guard SignInGate.pass("storage move delete") else { return false }      // PB-443
        return await withCheckedContinuation { (c: CheckedContinuation<Bool, Never>) in
            reply = { c.resume(returning: $0) }
            let view = Localized {
                StorageMoveDeleteView(count: count, bytes: bytes, projects: projects,
                                      onConfirm: { answer(true) }, onKeep: { answer(false) })
            }
            let w = NSWindow(contentViewController: NSHostingController(rootView: view))
            w.styleMask = [.titled, .closable]
            w.title = L("storage.delete.offer.title")
            w.isReleasedWhenClosed = false
            w.tabbingMode = .disallowed
            w.level = .floating
            window = w
            observer = NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification, object: w, queue: .main) { _ in
                MainActor.assumeIsolated { answer(false, closing: true) }
            }
            w.center(); w.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        }
    }

    private static func answer(_ yes: Bool, closing: Bool = false) {
        guard let r = reply else { return }
        reply = nil
        if let o = observer { NotificationCenter.default.removeObserver(o) }
        observer = nil
        let w = window
        window = nil
        if !closing { w?.close() }
        r(yes)
    }
}

struct StorageMoveDeleteView: View {
    let count: Int
    let bytes: Int64
    let projects: Int
    var onConfirm: () -> Void = {}
    var onKeep: () -> Void = {}

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(L("storage.delete.offer.title")).font(PN.sys(15, .semibold))
            Text(L("storage.migrate.removeAfter", ["n": "\(count)", "size": StorageMigrationScreen.size(bytes)]))
                .font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
            Text(L("storage.moveList.deleteAll", ["n": "\(projects)"])).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            HStack {
                Button(L("storage.ownRemoved.keep")) { onKeep() }.buttonStyle(.pnTertiary).keyboardShortcut(.cancelAction)
                Spacer()
                Button(L("common.continue")) { onConfirm() }.buttonStyle(.pnPrimary)
            }
        }
        .padding(20).frame(width: 520, height: 240)
    }
}
