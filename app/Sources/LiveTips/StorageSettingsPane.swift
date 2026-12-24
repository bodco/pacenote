import AppKit
import SwiftUI
import LiveTipsCore

// PB-122 app-T5a (SX3, spec 1A.2, 4.4, 1A.4, 7): Settings > Storage. The account default, "Use this for all my projects"
// with its dialog, the copy sizes, the voice store, the replaced versions and the files the server could not confirm.
// The logic is in LiveTipsCore/StorageSettings.swift (checked by CoreChecks). Nothing here moves or writes a project:
// the dialog hands a decision on (it is kept for the migration, app-T7). The pane shows only with the flag `sx3` on.
// What the engine and the server will count (copy sizes, the flagged list, the organization policy) is not wired yet:
// those rows say "-" or stay hidden until their tasks land. Folder sizes are read off the main thread. The voice store is
// `<app folder>/voices` (as SettingsModel.voicesPath) and is never deleted while a call records or finishes.

/// What the pane draws. The appshots give it fixed demo data; the app fills it from the registry and the disk.
struct StorageSettingsData {
    var accountDefault: StorageMode = AccountStorageDefault.mode(nil)
    var projects: [StorageSettingsProject] = []
    var copySizes: [String: Int64] = [:]
    var voiceBytes: Int64?
    var overwrittenBytes: Int64?
    var overwrittenFolder = ""
    var overwrittenPath = ""       // PB-122-int-I: the folder as a full path, for Open folder
    /// PB-122-int-C: the files in Replaced versions (absolute paths), newest first, at most `overwrittenShown`.
    var overwrittenFiles: [String] = []
    var flagged: [StorageFlaggedFile] = []
    /// PB-372: how many projects wait for a move after "Use this for all my projects".
    var moveListCount = 0
}

struct StorageSettingsPane: View {
    @ObservedObject var model: SettingsModel
    /// Fixed data for the appshots; nil = read the registry and the disk.
    var preview: StorageSettingsData?
    var onRetryFlagged: (() -> Void)?

    @State private var data = StorageSettingsData()
    @State private var accountDefault: StorageMode
    @State private var plan: StorageApplyAllPlan?
    @State private var askDeleteVoices = false
    /// PB-331: projects that wait for the person's choice of mode, or whose last move stopped.
    @State private var waiting: [StorageWaitRow] = []
    /// PB-372: the saved first-start list, counted the way the list screen counts it.
    @State private var listCount = 0
    private var moveListCount: Int { preview?.moveListCount ?? listCount }
    @ObservedObject private var pending = WorkspacePending.shared     // PB-122-int-C: "Waiting for the server: N"

    init(model: SettingsModel, preview: StorageSettingsData? = nil, onRetryFlagged: (() -> Void)? = nil) {
        self.model = model; self.preview = preview; self.onRetryFlagged = onRetryFlagged
        _accountDefault = State(initialValue: (preview ?? StorageSettingsData()).accountDefault)   // fixed for the appshots, the saved default in the app
        if let preview { _data = State(initialValue: preview) }
    }

    private var projects: [StorageSettingsProject] { preview?.projects ?? data.projects }

    static func size(_ b: Int64) -> String {
        let f = ByteCountFormatter(); f.countStyle = .file
        f.allowsNonnumericFormatting = false      // 0 reads "0 KB", not "Zero KB"
        return f.string(fromByteCount: b)
    }

    /// The Replaced versions list shows this many files; the folder holds the rest.
    static let overwrittenShown = 50

    var body: some View {
        Form {
            Section {
                VStack(alignment: .leading, spacing: 10) {
                    Text(L("storage.default")).font(PN.sys(13, .semibold))
                    StorageModePicker(offered: StorageMode.allCases, suggested: nil,
                                      selection: Binding(get: { accountDefault }, set: { setDefault($0) }))
                    if !projects.isEmpty {
                        Button(L("storage.allSame")) { askAll() }.buttonStyle(.pnSecondary)
                            .disabled(!StorageApplyAllPlan.make(target: accountDefault, projects: projects).needsDialog)
                    }
                }
            }
            if moveListCount > 0 {
                // PB-372: one quiet line, never a window by itself; the list opens from the button
                Section {
                    HStack(alignment: .firstTextBaseline, spacing: 12) {
                        Text(L("storage.moveList.line", ["n": "\(moveListCount)"])).font(PN.Font.caption)
                        Spacer(minLength: 8)
                        Button(L("storage.moveList.open")) { if preview == nil { StorageSwitchWindow.openMoveList() } }.buttonStyle(.pnSecondary).fixedSize()
                        Button(L("storage.moveList.stop")) { if preview == nil { StorageSwitchWindow.stopAsking() } }.buttonStyle(.pnTertiary).fixedSize()
                    }
                }
            }
            if !waiting.isEmpty {
                // PB-331: the one prompt for a move that waits for the person (or stopped), one button per project
                Section {
                    VStack(alignment: .leading, spacing: 8) {
                        Text(L("storage.wait.title")).font(PN.sys(13, .semibold))
                        ForEach(waiting, id: \.slug) { r in
                            HStack(alignment: .firstTextBaseline, spacing: 12) {
                                Text(Self.waitText(r)).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
                                Spacer(minLength: 8)
                                Button(L(r.buttonKey)) { review(r) }.buttonStyle(.pnSecondary).fixedSize()
                            }
                        }
                    }
                }
            }
            Section {
                // PB-122-int-C (D7): always shown, 0 included
                let line = WorkspaceService.pendingLine(preview == nil ? pending.waiting : WorkspaceService.Waiting())
                Text(L(line.key, line.args))
            }
            if projects.contains(where: { $0.mode == .serverCopy }) {
                Section {
                    ForEach(StorageCopyRow.rows(projects: projects, sizes: data.copySizes), id: \.slug) { r in
                        HStack {
                            Text(r.name)
                            Spacer()
                            Text(L("storage.copySize", ["size": r.bytes.map(Self.size) ?? "-"])).foregroundStyle(PN.C.text3)
                        }
                    }
                }
            }
            Section {
                VStack(alignment: .leading, spacing: 6) {
                    Text(L("storage.voices.title")).font(PN.sys(13, .semibold))
                    Text(L("storage.voices.sub", ["size": data.voiceBytes.map(Self.size) ?? "-"]))
                        .font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                    Button(L("storage.voices.delete")) { askDeleteVoices = true }
                        .buttonStyle(.pnSecondary).disabled(!StorageLocalStores.canDeleteVoices(callRunning: Self.callBusy, bytes: data.voiceBytes))
                }
            }
            Section {
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Text(L("storage.overwritten.title")).font(PN.sys(13, .semibold))
                        Spacer()
                        Text(data.overwrittenBytes.map(Self.size) ?? "-").foregroundStyle(PN.C.text3)
                        Button(L("storage.overwritten.openFolder")) { Self.openReplacedFolder(data.overwrittenPath) }
                            .buttonStyle(.pnSecondary).disabled(data.overwrittenPath.isEmpty)
                    }
                    Text(L("storage.overwritten.sub", ["folder": data.overwrittenFolder, "days": "\(StorageLocalStores.overwrittenKeepDays)"]))
                        .font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                    // PB-122-int-C: each replaced file with Show in Finder
                    ForEach(data.overwrittenFiles, id: \.self) { f in
                        HStack {
                            Text((f as NSString).lastPathComponent).font(PN.Font.caption).lineLimit(1).truncationMode(.middle)
                            Spacer()
                            Button(L("storage.overwritten.open")) { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: f)]) }
                                .buttonStyle(.pnSecondary)
                        }
                    }
                }
            }
            if !data.flagged.isEmpty {
                Section {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(L("storage.flagged.title")).font(PN.sys(13, .semibold))
                        Text(L("storage.flagged.sub")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                        ForEach(StorageFlaggedFile.grouped(data.flagged), id: \.project) { g in
                            Text(g.project).font(PN.sys(12, .semibold)).padding(.top, 4)
                            ForEach(g.names, id: \.self) { n in Text(n).font(PN.Font.caption) }
                        }
                        if let onRetryFlagged { Button(L("storage.flagged.retry"), action: onRetryFlagged).buttonStyle(.pnSecondary) }
                    }
                }
            }
        }
        .formStyle(.grouped).toggleStyle(.pnSwitch)
        .task {
            if preview == nil {
                if let d = StorageFirstRunWindow.savedDefault { accountDefault = d }      // the default kept on this Mac (app-T4)
                loadWaiting()
                await load()
            }
        }
        .onChange(of: model.registry.projects) { _, _ in if preview == nil { data.projects = Self.rows(model); loadWaiting() } }
        .onReceive(NotificationCenter.default.publisher(for: StorageServerSyncService.requestsChanged)) { _ in loadWaiting() }
        .onReceive(NotificationCenter.default.publisher(for: StorageSwitchWindow.changed)) { _ in loadWaiting() }
        .onReceive(NotificationCenter.default.publisher(for: StorageSwitchWindow.pendingChanged)) { _ in loadWaiting() }
        .alert(L("storage.allSame"), isPresented: Binding(get: { plan != nil }, set: { if !$0 { plan = nil } }), presenting: plan) { p in
            Button(L("common.continue")) { keep(p.decision); plan = nil }
            Button(L("common.cancel"), role: .cancel) { plan = nil }
        } message: { p in
            Text(p.message(template: L("storage.allSame.m"), modeName: StorageModeText.name(p.mode), size: Self.size, partial: "≥ "))
        }
        .alert(L("storage.voices.delete"), isPresented: $askDeleteVoices) {
            Button(L("storage.voices.delete"), role: .destructive) { deleteVoices() }
            Button(L("common.cancel"), role: .cancel) {}
        } message: {
            Text(L("storage.voices.sub", ["size": data.voiceBytes.map(Self.size) ?? "-"]))
        }
    }

    /// PB-331: the line of one waiting project: the mode the server keeps it in, or where the last move stopped (the step
    /// and the engine's code, never a file name).
    static func waitText(_ r: StorageWaitRow) -> String {
        let mode = StorageModeText.name(r.target)
        guard let f = r.failure else { return L("storage.wait.line", ["project": r.name, "mode": mode]) }
        return L("storage.failed.line", ["project": r.name, "mode": mode, "step": L(f.textKey), "code": f.reason])
    }

    /// The account's requests and the failed moves, read again after each pass and each switch.
    private func loadWaiting() {
        guard preview == nil else { return }
        listCount = StorageSwitchWindow.moveRows().count
        waiting = StorageWaitRow.rows(projects: model.registry.projects, requests: StorageServerSyncService.requests,
                                      failures: StorageSwitchWindow.failures)
    }

    /// Review the move or Try again: the switch window opens on it; nothing runs before the person confirms there.
    private func review(_ r: StorageWaitRow) {
        guard preview == nil, let p = model.registry.project(slug: r.slug) else { return }
        StorageSwitchWindow.open(project: p, target: r.target)
    }

    /// The default is kept on this Mac until the server keeps it (app-T4 key); no project changes.
    /// A new default drops the saved move list: it was "move these to the old default" and the migration must not read it as the new one.
    private func setDefault(_ m: StorageMode) {
        let changed = m != accountDefault
        accountDefault = m
        guard preview == nil else { return }
        UserDefaults.standard.set(m.rawValue, forKey: StorageFirstRunWindow.defaultKey)
        if changed {
            UserDefaults.standard.removeObject(forKey: StorageFirstRunWindow.pendingMoveKey)
            StorageMoveListWindow.close()      // PB-372: the list on screen was for the old default
        }
        StorageServerSyncService.accountDefaultChosen(m)      // PB-282
        loadWaiting()
    }

    /// "Use this for all my projects": the dialog (the button is off when nothing would move or be skipped).
    private func askAll() {
        let p = StorageApplyAllPlan.make(target: accountDefault, projects: projects)
        if p.needsDialog { plan = p }
    }

    /// Keeps the default and the move list for the migration (app-T7). Unlike the first-start screen it does not answer that screen.
    private func keep(_ d: StorageFirstRunDecision) {
        guard preview == nil else { return }
        UserDefaults.standard.set(d.defaultMode.rawValue, forKey: StorageFirstRunWindow.defaultKey)
        UserDefaults.standard.set(d.moveSlugs, forKey: StorageFirstRunWindow.pendingMoveKey)
        StorageServerSyncService.accountDefaultChosen(d.defaultMode)      // PB-282
        loadWaiting()
        AppLog.app("sx3 storage settings: all projects to \(d.defaultMode.rawValue), \(d.moveSlugs.count) to move, \(d.skippedSlugs.count) skipped")
    }

    /// A call recording or finishing: the recorder would write the voice library back (checked again when the delete runs).
    static var callBusy: Bool { CallEngine.shared.isRunning || CallEngine.shared.isFinalizing }
    /// The folder that holds `voices/voices.json`, the same as `SettingsModel.voicesPath` (the app folder, not always Application Support).
    static var voicesRoot: URL { URL(fileURLWithPath: CallEngine.shared.appRoot, isDirectory: true) }

    private func deleteVoices() {
        guard preview == nil else { return }
        guard !Self.callBusy else { AppLog.app("sx3 storage settings: voice store not deleted, a call is running"); return }
        let root = Self.voicesRoot
        Task {
            let ok = await Task.detached { StorageLocalStores.deleteVoices(in: root) }.value
            if !ok { AppLog.app("sx3 storage settings: the voice store could not be deleted") }
            model.loadVoices()
            await load()
        }
    }

    static func rows(_ model: SettingsModel) -> [StorageSettingsProject] { StorageSettingsProject.own(model.registry.projects, policyFor: StorageServerSyncService.policy(for:),
                                                                                        orgName: StorageServerSyncService.orgName(for:)) }

    /// Registry rows now, folder sizes off the main thread.
    private func load() async {
        data.projects = Self.rows(model)
        let support = AppPaths.support, root = Self.voicesRoot
        let fullPath = StorageLocalStores.overwritten(in: support).path
        let folder = (fullPath as NSString).abbreviatingWithTildeInPath
        // PB-122-int-C: an M3 project's copy on this Mac is its project folder
        let copies = model.registry.projects.filter { $0.storageMode == .serverCopy && !$0.root.isEmpty }.map { ($0.slug, $0.root) }
        let shown = Self.overwrittenShown
        let sizes = await Task.detached(priority: .utility) { () -> (Int64, Int64, [String: Int64], [String]) in
            var copySizes: [String: Int64] = [:]
            for (slug, dir) in copies { copySizes[slug] = StorageLocalStores.size(of: URL(fileURLWithPath: dir, isDirectory: true)) }
            return (StorageLocalStores.size(of: StorageLocalStores.voices(in: root)), StorageLocalStores.size(of: StorageLocalStores.overwritten(in: support)),
                    copySizes, Self.replacedFiles(in: StorageLocalStores.overwritten(in: support), limit: shown))
        }.value
        data.voiceBytes = sizes.0; data.overwrittenBytes = sizes.1; data.overwrittenFolder = folder; data.overwrittenPath = fullPath
        data.copySizes = sizes.2; data.overwrittenFiles = sizes.3
    }

    /// PB-122-int-I (BUG N): Open folder. The folder is made first when nothing was replaced yet, so the button always opens it.
    static func openReplacedFolder(_ path: String) {
        guard !path.isEmpty else { return }
        try? FileManager.default.createDirectory(atPath: path, withIntermediateDirectories: true)
        NSWorkspace.shared.open(URL(fileURLWithPath: path, isDirectory: true))
    }

    /// The files under Replaced versions, newest first. Reads the disk: off the main thread only.
    nonisolated static func replacedFiles(in dir: URL, limit: Int, fm: FileManager = .default) -> [String] {
        guard let e = fm.enumerator(at: dir, includingPropertiesForKeys: [.isRegularFileKey, .contentModificationDateKey], options: [.skipsHiddenFiles]) else { return [] }
        var found: [(String, Date)] = []
        for case let u as URL in e {
            let v = try? u.resourceValues(forKeys: [.isRegularFileKey, .contentModificationDateKey])
            if v?.isRegularFile == true { found.append((u.path, v?.contentModificationDate ?? .distantPast)) }
        }
        return found.sorted { $0.1 > $1.1 }.prefix(limit).map(\.0)
    }
}
