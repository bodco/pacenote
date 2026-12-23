import AppKit
import SwiftUI
import LiveTipsCore

// PB-122 app-T5b (SX3, spec 1A.5, 1A.6): Settings > Projects > the project > Storage. The mode and the exclusion list
// ("Not uploaded"). The logic is in LiveTipsCore/ProjectStoragePage.swift (checked by CoreChecks). Shown only with the
// flag `sx3` on (the section link in SettingsSearchUI.swift). Nothing here moves a project: a mode choice is kept as a
// request and opens the switch window (StorageSwitchWindow.swift, PB-122-int-S), which runs the move only after the
// person confirms it there; the page then follows the mode the window reports. PB-282: the organization policy comes
// from /v1/me, so This Mac only is shown disabled with the reason and the grace days, and a project in M1 whose
// organization forbids it carries the banner (the server's own end date wins over this Mac's count). PB-285: an M3 project has the copy row (ProjectCopyRow), which
// counts the own files removed from the folder and opens the copy page (OwnFilesWindow). What the engine counts (the dry run's "N files are not uploaded" and how many
// uploaded files a new exclusion matches) is not wired yet: the count line stays hidden, and a change in M2 or M3 then
// applies without removing anything from the server (never read as "0 matches"). The appshots give fixed counts.

/// What the page draws. The appshots give it fixed demo data; the app reads the registry and the store.
struct ProjectStoragePageData {
    var slug: String
    var name: String
    var root: String
    var mode: StorageMode
    var policy = OrgStoragePolicy()
    var exclusions = SyncExclusions.defaults
    var pending: StorageMode?
    var count: ExclusionCount?
    /// PB-282: the end of the grace period the server reports, and the day this Mac first saw the ban (the fallback count).
    var graceEnds: Date?
    var since: Date?
    /// PB-285: the M3 copy's view state (M3Host's model in the app, demo data in the appshots); nil outside M3.
    var copy: OwnFilesModel?
    /// How many files on the server the new list excludes and the old one did not; nil = not known.
    var uploadedMatches: (SyncExclusions, SyncExclusions) -> Int? = { _, _ in nil }
    /// PB-331: the organization's mode of the project (`org_mode`) and whether this person may set it.
    var orgMode: StorageMode?
    var maySetOrgMode = false
    var orgName = ""
}

/// The section on the project's page that opens the Storage page.
struct ProjectStorageSection: View {
    @ObservedObject var model: SettingsModel
    let slug: String
    @State private var open = false

    var body: some View {
        if let p = model.registry.project(slug: slug) {
            Section {
                LabeledContent(L("storage.title")) {
                    Button(StorageModeText.name(p.storageMode)) { open = true }.buttonStyle(.pnTertiary)
                }
            }
            .sheet(isPresented: $open) {
                ProjectStoragePage(data: ProjectStoragePage.load(p), preview: false) { open = false }
            }
        }
    }
}

struct ProjectStoragePage: View {
    /// True for the appshots: nothing is saved and no panel opens.
    let preview: Bool
    var onClose: () -> Void
    @State private var data: ProjectStoragePageData
    @State private var newPattern = ""
    @State private var asking: ExclusionConfirmation?

    init(data: ProjectStoragePageData, preview: Bool, asking: ExclusionConfirmation? = nil, onClose: @escaping () -> Void) {
        _data = State(initialValue: data); _asking = State(initialValue: asking)
        self.preview = preview; self.onClose = onClose
    }

    static var store: ProjectExclusionStore { ProjectExclusionStore(file: ProjectExclusionStore.file(in: AppPaths.support)) }
    /// PB-331: the requests of the account signed in only.
    static var requests: [String: String] { StorageServerSyncService.requests }

    static let sinceKey = "pn.sx3.orgNoLocalSince"

    static func load(_ p: Project) -> ProjectStoragePageData {
        let policy = StorageServerSyncService.policy(for: p)
        return ProjectStoragePageData(slug: p.slug, name: p.name, root: p.root, mode: p.storageMode, policy: policy,
                                      exclusions: store.list(for: p.slug),
                                      pending: ProjectModeChoice.pending(requests, slug: p.slug, current: p.storageMode),
                                      graceEnds: StorageServerSyncService.graceEnds[p.slug], since: since(p, policy),
                                      copy: copyModel(slug: p.slug, mode: p.storageMode),
                                      orgMode: StorageServerSyncService.orgModes[p.slug]?.mode,
                                      maySetOrgMode: StorageServerSyncService.orgModes[p.slug]?.maySet ?? false,
                                      orgName: StorageServerSyncService.orgName(for: p))
    }

    /// The model M3Host feeds (the same object the copy service's notices go to); never built for a project outside M3.
    static func copyModel(slug: String, mode: StorageMode) -> OwnFilesModel? {
        ProjectModeChoice.showsCopy(mode: mode) ? M3Host.shared.model(slug: slug) : nil
    }

    /// The first day this Mac saw the organization forbid M1 for a project still in M1: kept, so the period ends. Cleared
    /// when there is nothing to count, so a later ban starts a fresh period.
    private static func since(_ p: Project, _ policy: OrgStoragePolicy) -> Date? {
        let d = UserDefaults.standard
        var all = d.dictionary(forKey: sinceKey) as? [String: Double] ?? [:]
        let kept = OrgNoLocalGrace.since(stored: all[p.slug].map { Date(timeIntervalSince1970: $0) }, mode: p.storageMode, policy: policy)
        all[p.slug] = kept?.timeIntervalSince1970
        d.set(all, forKey: sinceKey)
        return kept
    }

    private var offered: [StorageMode] {
        ProjectModeChoice.offered(data.policy, orgMode: data.orgMode, maySet: data.maySetOrgMode, current: data.mode)
    }
    /// The banner state of a project in M1 while its organization forbids M1 (PB-282); `.none` for everything else.
    private var grace: OrgNoLocalGrace {
        OrgNoLocalGrace.state(mode: data.mode, policy: data.policy, serverGraceEnds: data.graceEnds, since: data.since)
    }
    private var graceDays: Int? {
        switch grace { case .banner(let d): return d; case .mustChoose: return 0; case .none: return nil }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text(L("storage.title")).font(PN.sys(17, .semibold))
                    Text(data.name).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                }
                Spacer()
                Button(L("common.close"), action: onClose).buttonStyle(.pnSecondary).keyboardShortcut(.cancelAction)
            }
            .padding(.horizontal, 20).padding(.top, 16)
            Form {
                Section {
                    if grace != .none { OrgNoLocalBanner(project: data.name, state: grace) }
                    StorageModePicker(offered: offered, suggested: nil,
                                      selection: Binding(get: { data.pending ?? data.mode }, set: { choose($0) }),
                                      policy: data.policy, graceDays: graceDays)
                    if let line = ProjectModeChoice.orgLine(orgMode: data.orgMode, maySet: data.maySetOrgMode, orgName: data.orgName,
                                                           modeName: StorageModeText.name) {
                        Text(L(line.key, line.args)).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                if let copy = data.copy {
                    Section {
                        ProjectCopyRow(model: copy) {
                            guard !preview else { return }
                            OwnFilesWindow.show(slug: data.slug, name: data.name)
                        }
                    }
                }
                exclusionSection
            }
            .formStyle(.grouped).toggleStyle(.pnSwitch)
        }
        .frame(width: 560, height: 720)
        // the switch window ended a run or closed: the real mode (read back from projects.json) and the request left
        .onReceive(NotificationCenter.default.publisher(for: StorageSwitchWindow.changed)) { n in
            guard !preview, n.userInfo?["slug"] as? String == data.slug,
                  let raw = n.userInfo?["mode"] as? String, let m = StorageMode(rawValue: raw) else { return }
            data.mode = m
            data.copy = Self.copyModel(slug: data.slug, mode: m)
            data.pending = ProjectModeChoice.pending(Self.requests, slug: data.slug, current: m)
        }
        .alert(L("excl.title"), isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil } }), presenting: asking) { c in
            Button(L("common.continue")) { apply(c.confirmed, removeOnServer: true); asking = nil }
            Button(L("common.cancel"), role: .cancel) { asking = nil }      // the list stays as it was
        } message: { c in
            Text(ExclusionEditor.removeMessage(template: L("excl.removeUploaded.m"), confirmation: c))
        }
    }

    @ViewBuilder private var exclusionSection: some View {
        Section {
            VStack(alignment: .leading, spacing: 6) {
                Text(L("excl.title")).font(PN.sys(13, .semibold))
                Text(L("excl.sub")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                Text(L("excl.callsNote")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                if let c = data.count {
                    Text(c.text(template: L("excl.count"), size: StorageSettingsPane.size)).font(PN.Font.caption).padding(.top, 2)
                }
            }
            ForEach(data.exclusions.patterns, id: \.self) { p in
                HStack {
                    Text(p).font(PN.Font.body.monospaced())
                    Spacer()
                    Button { change(data.exclusions.removing(pattern: p)) } label: { Image(systemName: "minus.circle") }
                        .buttonStyle(.plain).foregroundStyle(PN.C.text3)
                }
            }
            HStack {
                TextField(L("excl.addPattern"), text: $newPattern, prompt: setPrompt(L("excl.pattern.hint")))
                    .onSubmit(addPattern)
                Button(L("excl.addPattern"), action: addPattern).buttonStyle(.pnSecondary)
                    .disabled(newPattern.trimmingCharacters(in: .whitespaces).isEmpty)
            }
            HStack {
                Button(L("excl.addFolder"), action: addFolder).buttonStyle(.pnSecondary).disabled(data.root.isEmpty)
                Spacer()
                Button(L("excl.reset")) { change(.defaults) }.buttonStyle(.pnTertiary)
                    .disabled(data.exclusions == .defaults)
            }
            limitRow(L("excl.maxFile", ["n": data.exclusions.excludeFileMB.map(Self.mb) ?? "-"]), \.excludeFileMB, SyncExclusions.defaultFileMB)
            limitRow(L("excl.maxArchive", ["n": data.exclusions.excludeArchiveMB.map(Self.mb) ?? "-"]), \.excludeArchiveMB, SyncExclusions.defaultArchiveMB)
        }
    }

    static func mb(_ v: Double) -> String { v == v.rounded() ? "\(Int(v))" : "\(v)" }

    /// A size limit: a switch (off = no limit, stored as null) and a stepper in steps of 10 MB.
    private func limitRow(_ title: String, _ key: WritableKeyPath<SyncExclusions, Double?>, _ fallback: Double) -> some View {
        HStack {
            Toggle(title, isOn: Binding(get: { data.exclusions[keyPath: key] != nil },
                                        set: { on in var l = data.exclusions; l[keyPath: key] = on ? fallback : nil; change(l) }))
            if let v = data.exclusions[keyPath: key] {
                Stepper("", value: Binding(get: { v }, set: { n in var l = data.exclusions; l[keyPath: key] = max(1, n); change(l) }),
                        in: 1...100_000, step: 10).labelsHidden()
            }
        }
    }

    private func addPattern() {
        let next = data.exclusions.adding(pattern: newPattern)
        newPattern = ""
        change(next)
    }

    /// The folder picker opens on the project folder; a folder outside it is not added.
    private func addFolder() {
        guard !preview else { return }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true; panel.canChooseFiles = false; panel.allowsMultipleSelection = false
        panel.directoryURL = URL(fileURLWithPath: data.root, isDirectory: true)
        guard panel.runModal() == .OK, let url = panel.url else { return }
        guard let p = SyncExclusions.folderPattern(url.path, root: data.root) else {
            AppLog.app("sx3 project storage: a folder outside the project was not added")
            return
        }
        change(data.exclusions.adding(pattern: p))
    }

    /// Every change goes through one path: excluding more in M2 or M3 asks first when files on the server match.
    private func change(_ proposed: SyncExclusions) {
        switch ExclusionEditor.propose(current: data.exclusions, proposed: proposed, mode: data.mode, uploadedMatches: data.uploadedMatches) {
        case .unchanged: break
        case .apply(let l): apply(l, removeOnServer: false)
        case .applyUncounted(let l):
            apply(l, removeOnServer: false)
            if !preview { AppLog.app("sx3 project storage: the server count is not known, nothing is removed from the server") }
        case .confirm(let c): asking = c
        }
    }

    private func apply(_ l: SyncExclusions, removeOnServer: Bool) {
        data.exclusions = l
        guard !preview else { return }
        if !Self.store.save(l, for: data.slug, removeOnServer: removeOnServer) {
            AppLog.app("sx3 project storage: the exclusion list could not be saved")
        }
    }

    /// A mode choice is a request for the switch flow (app-T9); the project keeps its mode until the switch succeeds.
    /// The switch window opens on it (one per project: a move that runs already is shown instead).
    private func choose(_ m: StorageMode) {
        guard offered.contains(m) else { return }
        guard !preview else { data.pending = m == data.mode ? nil : m; return }
        // first the window: replacing a resting window of another choice drops that choice's request
        if m != data.mode, let p = SettingsWindow.model.registry.project(slug: data.slug) {
            StorageSwitchWindow.open(project: p, target: m)
        }
        // PB-331: a person who may set the organization's mode picking the current one sets it for everyone at once
        if m == data.mode, data.maySetOrgMode, data.orgMode != m {
            StorageServerSyncService.setOrgMode(data.slug, m)
            data.orgMode = m
        }
        data.pending = m == data.mode ? nil : m
        let next = ProjectModeChoice.requests(Self.requests, slug: data.slug, current: data.mode, chosen: m)
        StorageServerSyncService.setRequest(data.slug, next[data.slug].flatMap { StorageMode(rawValue: $0) })
        AppLog.app("sx3 project storage: \(data.slug) requested \(m.rawValue) (now \(data.mode.rawValue))")
    }
}

/// PB-285 (spec 1A.6): the M3 part of the Storage page. The read-only line and, while own files removed from the folder
/// wait for Delete from server or Keep, how many; the button opens the copy page (`OwnFilesWindow`, the same model).
struct ProjectCopyRow: View {
    @ObservedObject var model: OwnFilesModel
    let open: () -> Void

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Text(L("storage.copy.readOnly")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    .fixedSize(horizontal: false, vertical: true)
                if let line = ProjectModeChoice.removedLine(count: model.removed.count) {
                    Text(L(line.key, line.args)).font(PN.sys(13, .semibold))
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 8)
            Button(L("storage.copy.open"), action: open).buttonStyle(.pnSecondary).fixedSize()
        }
    }
}
