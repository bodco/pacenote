import AppKit
import SwiftUI
import LiveTipsCore

// PB-122 app-T5a (SX3, spec 1A.2, 4.4, 1A.4, 7): Settings > Storage. The account default, "Use this for all my projects"
// with its dialog, the copy sizes, the voice store, the replaced versions and the files the server could not confirm.
// The logic is in LiveTipsCore/StorageSettings.swift (checked by CoreChecks). Nothing here moves or writes a project:
// the dialog hands a decision on (it is kept for the migration, app-T7). The pane shows only with the flag `sx3` on.
// What the engine and the server will count (copy sizes, the flagged list, the organization policy) is not wired yet:
// those rows say "-" or stay hidden until their tasks land. Folder sizes are read off the main thread.

/// What the pane draws. The appshots give it fixed demo data; the app fills it from the registry and the disk.
struct StorageSettingsData {
    var accountDefault: StorageMode = AccountStorageDefault.mode(nil)
    var projects: [StorageSettingsProject] = []
    var copySizes: [String: Int64] = [:]
    var voiceBytes: Int64?
    var overwrittenBytes: Int64?
    var overwrittenFolder = ""
    var flagged: [StorageFlaggedFile] = []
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
                        .buttonStyle(.pnSecondary).disabled((data.voiceBytes ?? 0) == 0)
                }
            }
            Section {
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Text(L("storage.overwritten.title")).font(PN.sys(13, .semibold))
                        Spacer()
                        Text(data.overwrittenBytes.map(Self.size) ?? "-").foregroundStyle(PN.C.text3)
                    }
                    Text(L("storage.overwritten.sub", ["folder": data.overwrittenFolder, "days": "\(StorageLocalStores.overwrittenKeepDays)"]))
                        .font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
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
                await load()
            }
        }
        .onChange(of: model.registry.projects) { _, _ in if preview == nil { data.projects = Self.rows(model) } }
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

    /// The default is kept on this Mac until the server keeps it (app-T4 key); no project changes.
    private func setDefault(_ m: StorageMode) {
        accountDefault = m
        if preview == nil { UserDefaults.standard.set(m.rawValue, forKey: StorageFirstRunWindow.defaultKey) }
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
        AppLog.app("sx3 storage settings: all projects to \(d.defaultMode.rawValue), \(d.moveSlugs.count) to move, \(d.skippedSlugs.count) skipped")
    }

    private func deleteVoices() {
        let support = AppPaths.support
        Task {
            await Task.detached { _ = StorageLocalStores.deleteVoices(in: support) }.value
            await load()
        }
    }

    static func rows(_ model: SettingsModel) -> [StorageSettingsProject] { StorageSettingsProject.own(model.registry.projects) }

    /// Registry rows now, folder sizes off the main thread.
    private func load() async {
        data.projects = Self.rows(model)
        let support = AppPaths.support
        let folder = (StorageLocalStores.overwritten(in: support).path as NSString).abbreviatingWithTildeInPath
        let sizes = await Task.detached(priority: .utility) {
            (StorageLocalStores.size(of: StorageLocalStores.voices(in: support)), StorageLocalStores.size(of: StorageLocalStores.overwritten(in: support)))
        }.value
        data.voiceBytes = sizes.0; data.overwrittenBytes = sizes.1; data.overwrittenFolder = folder
    }
}
