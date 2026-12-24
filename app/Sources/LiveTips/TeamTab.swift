import AppKit
import LiveTipsCore
import SwiftUI

/// 0.20.0 (B9, server 0.12.0, D47): the Team tab for a team lead or C-level. The calls of the people they see, an
/// overview by person and week, search, and a colleague's call page (read only). The team's calls stay in memory for
/// this session and are never written to this Mac (D47.9). Built in the current style of the app, with no new
/// components, so the redesign can move it as it is.
@MainActor
final class TeamStore: ObservableObject {
    static let shared = TeamStore()

    enum Mode: String, CaseIterable, Identifiable { case calls, overview; var id: String { rawValue } }

    @Published var orgID = ""
    @Published var mode: Mode = .calls
    @Published var period: TeamCalls.Period = .days30
    @Published var customFrom = ShotDemo.now.addingTimeInterval(-30 * 86400)
    @Published var customTo = ShotDemo.now
    @Published var person = ""
    @Published var team = ""
    @Published var project = ""
    @Published var type = ""
    @Published var recordedOnly = false
    @Published var series = ""
    @Published var query = ""

    @Published private(set) var people: TeamCalls.People?
    @Published private(set) var items: [TeamCalls.Item] = []
    @Published private(set) var next: String?
    @Published private(set) var overview: TeamCalls.Overview?
    @Published private(set) var hits: [TeamCalls.Hit]?
    @Published private(set) var truncated = false
    /// PB-122 app-T11: the server says a member keeps a searched project in M1 (the footer never names them).
    @Published private(set) var m1Note = false
    /// PB-122 app-T11: the SX3 storage policy of `orgID` (from GET /v1/me); unknown is the conservative reading (M1 allowed).
    @Published private(set) var storagePolicy = OrgStoragePolicy()
    private var storagePolicyOrg = ""
    @Published private(set) var loading = false
    @Published private(set) var problem: String?
    /// Projects and call types seen in the loaded calls, for their filters (the server has no list of the team's projects).
    @Published private(set) var projects: [ProjectRef] = []
    struct ProjectRef: Identifiable, Hashable { let id: String; let name: String }
    @Published private(set) var types: [String] = []
    /// PB-15 A17: the call analysis rules file (standard and criterion names), read off the main thread at the first start.
    @Published private(set) var analysisRules: CallAnalysisPresets.File?
    /// PB-15 A18: "Average score by person" from the overview's `analysis` block (nil: no card). Its order is not kept here.
    @Published private(set) var averages: TeamCallAnalysis.Averages?

    /// PB-15 A17: the level the Team tab shows call analysis at for this organization (nil: none, Decision 3 (a), off).
    static func analysisLevel(_ orgID: String) -> CallAnalysisTeamType.Policy? {
        TeamCallAnalysis.level(orgs.first { $0.id == orgID })
    }

    /// PB-15 A17: the Score chip of a row ("Support 78%", "No score"), nil when nothing shows.
    func chip(_ i: TeamCalls.Item) -> TeamCallAnalysis.Chip? {
        guard let r = analysisRules else { return nil }
        return TeamCallAnalysis.chip(i, level: Self.analysisLevel(orgID), rules: r)
    }

    private init() {
        NotificationCenter.default.addObserver(forName: PacenoteAccount.orgsChanged, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { TeamStore.shared.clear() }
        }
    }

    /// The organizations whose Team tab the person gets (lead or C-level, the plan opens manager_view).
    static var orgs: [PacenoteServer.Org] {
        TeamCalls.orgs(PacenoteAccount.shared.me) { EntitlementsStore.shared.rights.can("manager_view", org: $0) }
    }
    static var visible: Bool { !orgs.isEmpty }

    var filter: TeamCalls.Filter {
        let (f, t) = TeamCalls.range(period, now: ShotDemo.now, custom: (customFrom, customTo))
        var x = TeamCalls.Filter(from: f, to: t)
        x.person = person; x.team = team; x.project = project; x.type = type; x.recordedOnly = recordedOnly; x.series = series
        return x
    }

    /// Signed out or the organizations changed: nothing of the team's stays in memory.
    func clear() {
        people = nil; items = []; next = nil; overview = nil; averages = nil; hits = nil; problem = nil; projects = []; types = []
        storagePolicy = OrgStoragePolicy(); storagePolicyOrg = ""
        if !Self.orgs.contains(where: { $0.id == orgID }) { orgID = Self.orgs.first?.id ?? "" }
    }

    func start() async {
        if orgID.isEmpty || !Self.orgs.contains(where: { $0.id == orgID }) { orgID = Self.orgs.first?.id ?? "" }
        guard !orgID.isEmpty else { return }
        if analysisRules == nil { analysisRules = await Task.detached { callAnalysisRules }.value }
        if people == nil { await loadPeople() }
        await loadStoragePolicy()
        await reload()
    }

    /// PB-122 app-T11: the organization's `allow_local_only` for the list note. Quiet: a failed read never shows a
    /// problem on the Team tab, it keeps the conservative reading. Only with the flag on.
    private func loadStoragePolicy() async {
        let org = orgID
        guard sx3On, storagePolicyOrg != org else { return }
        guard let r = try? await PacenoteAccount.shared.api("GET", "/v1/me"), r.1 == 200, org == orgID else { return }
        storagePolicy = TeamCalls.storagePolicy(me: r.0, org: org); storagePolicyOrg = org
    }

    func switchOrg(_ id: String) async {
        orgID = id; person = ""; team = ""; project = ""; type = ""; series = ""; query = ""
        people = nil; hits = nil; averages = nil; storagePolicy = OrgStoragePolicy(); storagePolicyOrg = ""
        await start()
    }

    private func get(_ path: String) async -> (Data, Int)? {
        do { return try await PacenoteAccount.shared.api("GET", path) } catch {
            problem = L("team.err.network"); return nil
        }
    }

    private func failed(_ d: Data, _ c: Int) {
        let p = PacenoteServer.problem(d, status: c)
        problem = c == 403 ? L("team.err.plan") : (c == 429 ? L("team.err.slow") : L("team.err.server", ["text": p]))
    }

    func loadPeople() async {
        guard let r = await get(TeamCalls.peoplePath(org: orgID)) else { return }
        if r.1 == 200, let p = TeamCalls.people(r.0) { people = p } else { failed(r.0, r.1) }
    }

    /// The list or the overview, whichever is in front; a search in the box runs instead of the list.
    func reload() async {
        problem = nil
        if mode == .overview { await loadOverview(); return }
        if TeamCalls.searchable(query) { await runSearch(); return }
        hits = nil
        await loadCalls(more: false)
    }

    func loadCalls(more: Bool) async {
        guard !loading, !orgID.isEmpty else { return }
        loading = true; defer { loading = false }
        let t0 = Date()
        guard let r = await get(TeamCalls.listPath(org: orgID, filter: filter, cursor: more ? next : nil)) else { return }
        AnalyticsTracker.shared.perf("team_list", ms: Int(Date().timeIntervalSince(t0) * 1000), ok: r.1 == 200, o: orgID)
        guard r.1 == 200, let page = TeamCalls.page(r.0) else { failed(r.0, r.1); return }
        items = more ? items + page.items : page.items
        next = page.next
        var seen: [String: String] = [:]
        for i in items where !i.projectID.isEmpty && !i.projectName.isEmpty { seen[i.projectID] = i.projectName }
        for p in projects { seen[p.id] = seen[p.id] ?? p.name }
        projects = seen.map { ProjectRef(id: $0.key, name: $0.value) }
            .sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
        types = Array(Set(types + items.map(\.callType).filter { !$0.isEmpty })).sorted()
    }

    func loadOverview() async {
        guard !loading, !orgID.isEmpty else { return }
        loading = true; defer { loading = false }
        guard let r = await get(TeamCalls.overviewPath(org: orgID, filter: filter)) else { return }
        if r.1 == 200, let o = TeamCalls.overview(r.0) {
            overview = o
            averages = analysisRules.flatMap { TeamCallAnalysis.averages(r.0, level: Self.analysisLevel(orgID), rules: $0) { self.person($0) } }
        } else { failed(r.0, r.1) }
    }

    func runSearch() async {
        guard !loading, !orgID.isEmpty, TeamCalls.searchable(query) else { return }
        loading = true; defer { loading = false }
        AnalyticsTracker.shared.action("team_search", scr: "team_search", o: orgID)
        let t0 = Date()
        // PB-122 app-T11: with the flag on the search runs on the project search (POST /v1/search), else as before
        if sx3On, !(project.isEmpty && projects.isEmpty) { await runProjectSearch(t0); return }
        m1Note = false
        guard let r = await get(TeamCalls.searchPath(org: orgID, q: query, filter: filter)) else { return }
        AnalyticsTracker.shared.perf("team_search", ms: elapsedMs(t0), ok: r.1 == 200, o: orgID)
        guard r.1 == 200, let s = TeamCalls.search(r.0) else { failed(r.0, r.1); return }
        hits = s.hits; truncated = s.truncated
    }

    /// Milliseconds since `t0` for a search perf event (a request duration, never drawn): one real-clock read for both search paths.
    private func elapsedMs(_ t0: Date) -> Int { Int(Date().timeIntervalSince(t0) * 1000) }

    private var sx3On: Bool { SX3Flag.on(AppConfig.cached(from: AppPaths.config) ?? AppConfig.load(from: AppPaths.config)) }

    /// PB-122 app-T11: one POST per project (the chosen one, else every project the list shows), merged. The server
    /// decides access; the answer carries `m1_note` and no organization, period or person filter (the person is kept here).
    private func runProjectSearch(_ t0: Date) async {
        let scope = project.isEmpty ? projects : projects.filter { $0.id == project }
        let targets = scope.isEmpty ? [ProjectRef(id: project, name: "")] : scope
        var parts: [TeamCalls.ProjectSearch] = []
        var refused: (Data, Int)?
        for p in targets {
            // the period is applied after the answer, so later pages are followed (a few) for the matches of a short period
            var cursor: String?
            for page in 0..<TeamCalls.projectSearchPages {
                let body = TeamCalls.projectSearchBody(project: p.id, q: query, cursor: cursor)
                let r: (Data, Int)
                do { r = try await PacenoteAccount.shared.api("POST", TeamCalls.projectSearchPath, body: body) } catch {
                    if page > 0 { break }                            // a later page is extra: keep what came
                    problem = L("team.err.network"); return
                }
                if r.1 == 403 && page == 0 { refused = r; break }   // a project this person may not search: the others still answer
                guard r.1 == 200, let s = TeamCalls.projectSearch(r.0, projectID: p.id, projectName: p.name) else {
                    if page > 0 { break }
                    failedSearch(r.0, r.1); return
                }
                parts.append(s)
                guard let n = s.next, !n.isEmpty, n != cursor else { break }
                cursor = n
            }
        }
        AnalyticsTracker.shared.perf("team_search", ms: elapsedMs(t0), ok: !parts.isEmpty, o: orgID)
        if parts.isEmpty, let r = refused { failedSearch(r.0, r.1); return }
        let f = filter
        let all = TeamCalls.mergeProjectSearch(parts, person: person, from: f.from, to: f.to)
        hits = all.hits; m1Note = all.m1Note; truncated = false
    }

    /// A refused project search (the policy is off, 403) is not "your plan has no team view".
    private func failedSearch(_ d: Data, _ c: Int) {
        if c == 403 { problem = L("team.err.server", ["text": PacenoteServer.problem(d, status: c)]) } else { failed(d, c) }
    }

    func person(_ id: String) -> String {
        people?.people.first { $0.id == id }?.label ?? items.first { $0.ownerID == id }?.ownerName ?? ""
    }
}

// MARK: the tab

struct TeamView: View {
    @ObservedObject var store = TeamStore.shared
    @ObservedObject var acct = PacenoteAccount.shared
    @ObservedObject var nav = HomeNav.shared
    @Environment(\.pnTheme) private var t

    private var scr: String {
        store.mode == .overview ? "team_overview" : (store.hits != nil ? "team_search" : "team_calls")
    }

    var body: some View {
        Group {
            if t.style == .volya { volyaBody } else { standardBody }      // PB-77: Volya/VolyaTeam.swift
        }
        .task { await store.start() }
        .trackScreen(scr, o: store.orgID)
    }

    private var standardBody: some View {
        VStack(alignment: .leading, spacing: 0) {
            header.padding(.horizontal, 20).padding(.top, 14).padding(.bottom, 10)
            filters.padding(.horizontal, 20).padding(.bottom, 10)
            Divider()
            if let p = store.problem {
                Text(p).font(PN.Font.caption).foregroundStyle(PN.C.danger).padding(.horizontal, 20).padding(.vertical, 8)
            }
            if store.people?.people.isEmpty == true {
                empty(L("team.nobody"))
            } else if store.mode == .overview {
                TeamOverviewView()
            } else if let hits = store.hits {
                searchResults(hits)
            } else {
                callList
            }
        }
        .background(PN.C.bg)
    }

    private var header: some View {
        HStack(spacing: 10) {
            Text(L("team.tab")).font(PN.sys(15, .semibold)).foregroundStyle(PN.C.text)
            if TeamStore.orgs.count > 1 {
                AppPicker(L("team.org"), selection: Binding<String>(get: { store.orgID }, set: { id in Task { await store.switchOrg(id) } }), options: TeamStore.orgs.map { ($0.id, $0.name) }) {
                    Picker("", selection: Binding(get: { store.orgID }, set: { id in Task { await store.switchOrg(id) } })) {
                        ForEach(TeamStore.orgs, id: \.id) { Text($0.name).tag($0.id) }
                    }
                    .labelsHidden().fixedSize().accessibilityLabel(L("team.org"))
                }
            }
            Text(L(store.people?.wholeOrg == true ? "team.note.org" : "team.note.lead")).font(PN.Font.caption)
                .foregroundStyle(PN.C.text2).lineLimit(1)
            Spacer()
            PNSegmented(selection: Binding(get: { store.mode }, set: { m in store.mode = m; Task { await store.reload() } }), options: [
                (TeamStore.Mode.calls, L("team.mode.calls")),
                (TeamStore.Mode.overview, L("team.mode.overview"))
            ]).labelsHidden().fixedSize().accessibilityLabel(L("team.mode"))
            if store.loading { PNSpinner(size: 16) }
        }
    }

    func reload() { Task { await store.reload() } }

    var filters: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                AppPicker(L("team.f.period"), selection: $store.period, options: [
                    (TeamCalls.Period.days7, L("team.p.7")), (.days30, L("team.p.30")), (.days90, L("team.p.90")),
                    (.quarter, L("team.p.quarter")), (.custom, L("team.p.custom"))
                ]) {
                    Picker(L("team.f.period"), selection: $store.period) {
                        Text(L("team.p.7")).tag(TeamCalls.Period.days7)
                        Text(L("team.p.30")).tag(TeamCalls.Period.days30)
                        Text(L("team.p.90")).tag(TeamCalls.Period.days90)
                        Text(L("team.p.quarter")).tag(TeamCalls.Period.quarter)
                        Text(L("team.p.custom")).tag(TeamCalls.Period.custom)
                    }
                    .fixedSize()
                }
                if store.period == .custom {
                    DatePicker("", selection: $store.customFrom, displayedComponents: .date).labelsHidden().fixedSize()
                        .accessibilityLabel(L("team.f.from"))
                    DatePicker("", selection: $store.customTo, displayedComponents: .date).labelsHidden().fixedSize()
                        .accessibilityLabel(L("team.f.to"))
                }
                AppPicker(L("team.f.person"), selection: $store.person, options: [("", L("team.f.everyone"))] + (store.people?.people ?? []).map { ($0.id, $0.label) }) {
                    Picker(L("team.f.person"), selection: $store.person) {
                        Text(L("team.f.everyone")).tag("")
                        ForEach(store.people?.people ?? []) { Text($0.label).tag($0.id) }
                    }
                    .fixedSize()
                }
                if (store.people?.teams.count ?? 0) > 1 {
                    AppPicker(L("team.f.team"), selection: $store.team, options: [("", L("team.f.allTeams"))] + (store.people?.teams ?? []).map { ($0.id, $0.name) }) {
                        Picker(L("team.f.team"), selection: $store.team) {
                            Text(L("team.f.allTeams")).tag("")
                            ForEach(store.people?.teams ?? []) { Text($0.name).tag($0.id) }
                        }
                        .fixedSize()
                    }
                }
                Spacer()
            }
            HStack(spacing: 10) {
                if store.mode == .calls {
                    AppPicker(L("team.f.project"), selection: $store.project, options: [("", L("team.f.allProjects"))] + store.projects.map { ($0.id, $0.name) }) {
                        Picker(L("team.f.project"), selection: $store.project) {
                            Text(L("team.f.allProjects")).tag("")
                            ForEach(store.projects) { Text($0.name).tag($0.id) }
                        }
                        .fixedSize()
                    }
                    AppPicker(L("team.f.type"), selection: $store.type, options: [("", L("team.f.allTypes"))] + store.types.map { ($0, $0) }) {
                        Picker(L("team.f.type"), selection: $store.type) {
                            Text(L("team.f.allTypes")).tag("")
                            ForEach(store.types, id: \.self) { Text($0).tag($0) }
                        }
                        .fixedSize()
                    }
                    Toggle(L("team.f.recorded"), isOn: $store.recordedOnly).toggleStyle(.pnCheckbox)
                    if !store.series.isEmpty {
                        Button { store.series = "" } label: { Label(L("team.f.seriesOff"), systemImage: "xmark.circle") }
                            .buttonStyle(.pnTertiary)
                    }
                    Spacer()
                    TextField(L("team.search.prompt"), text: $store.query)
                        .textFieldStyle(.roundedBorder).frame(maxWidth: 260)
                        .onSubmit(reload)
                        .accessibilityLabel(L("team.search"))
                } else {
                    Spacer()
                }
            }
        }
        .font(PN.Font.body)
        .onChange(of: store.period) { _, _ in reload() }
        .onChange(of: store.customFrom) { _, _ in reload() }
        .onChange(of: store.customTo) { _, _ in reload() }
        .onChange(of: store.person) { _, _ in reload() }
        .onChange(of: store.team) { _, _ in reload() }
        .onChange(of: store.project) { _, _ in reload() }
        .onChange(of: store.type) { _, _ in reload() }
        .onChange(of: store.recordedOnly) { _, _ in reload() }
        .onChange(of: store.series) { _, _ in reload() }
        .onChange(of: store.query) { _, q in if q.isEmpty && store.hits != nil { reload() } }
    }

    private func empty(_ text: String) -> some View {
        VStack { Spacer(); Text(text).font(PN.Font.body).foregroundStyle(PN.C.text2).multilineTextAlignment(.center); Spacer() }
            .frame(maxWidth: .infinity).padding(20)
    }

    private var callList: some View {
        Group {
            if store.items.isEmpty && !store.loading {
                empty(L("team.empty"))
            } else {
                List {
                    // PB-113 (SX6): plan vs fact of the sales calls per rep, by week (from the loaded calls)
                    let trend = TeamCalls.salesTrend(store.items)
                    if !trend.isEmpty { TeamSalesTrendView(trend: trend) }
                    ForEach(store.items) { i in
                        TeamCallRow(item: i, chip: store.chip(i)).contentShape(Rectangle())
                            .onTapGesture { open(i, section: "summary", from: "team_calls") }
                            .contextMenu {
                                if !i.seriesKey.isEmpty {
                                    Button(L("team.series.all")) { store.series = i.seriesKey; store.person = i.ownerID }
                                }
                            }
                    }
                    if store.next != nil {
                        Button(L("team.more")) { Task { await store.loadCalls(more: true) } }.buttonStyle(.pnTertiary)
                    }
                }
                .listStyle(.inset)
            }
            // PB-122 app-T11: some calls may be kept on a member's Mac only (spec 1A.6)
            SX3NoteLine(key: SX3TeamNotes.listNote(flagOn: sx3Config, person: store.person, allowLocalOnly: store.storagePolicy.allowLocalOnly))
        }
    }

    /// PB-122 app-T11: the flag `sx3` for the note lines (the cached config, not a disk read on every render).
    private var sx3Config: Bool { SX3Flag.on(AppConfig.cached(from: AppPaths.config) ?? AppConfig.load(from: AppPaths.config)) }

    private func searchResults(_ hits: [TeamCalls.Hit]) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            if store.truncated {
                Text(L("team.search.truncated")).font(PN.Font.caption).foregroundStyle(PN.C.pending)
                    .padding(.horizontal, 20).padding(.vertical, 6)
            }
            if hits.isEmpty {
                empty(L("team.search.none"))
            } else {
                List(hits) { h in
                    VStack(alignment: .leading, spacing: 4) {
                        TeamCallRow(item: h.call, chip: store.chip(h.call))
                        HStack(alignment: .top, spacing: 6) {
                            Text(L("team.field." + h.field)).pnLabel().foregroundStyle(PN.C.text3)
                            Text(h.snippet).font(PN.Font.caption).foregroundStyle(PN.C.text2).lineLimit(2)
                        }
                    }
                    .contentShape(Rectangle())
                    .onTapGesture { open(h.call, section: TeamCalls.section(forField: h.field), from: "team_search") }
                }
                .listStyle(.inset)
            }
            // PB-122 app-T11: a member keeps a searched project in M1; the footer never names them
            SX3NoteLine(key: SX3TeamNotes.searchNote(m1Note: store.m1Note, flagOn: sx3Config))
        }
    }

    func open(_ i: TeamCalls.Item, section: String, from: String) {
        AnalyticsTracker.shared.action("open_team_call", scr: from, o: store.orgID)
        RemoteOpen.remember(call: i.id, project: i.projectID)      // PB-122 app-T16: the page lists the call's files by project
        nav.open(.teamCall(store.orgID, i.id, section))
    }
}

extension RemoteOpen {
    /// PB-122 app-T16: the app's side of an open (the workspace, the core's Python, the API). nil while the flag sx3 is off.
    @MainActor static func appEnv() -> Env? {
        let c = AppConfig.cached(from: AppPaths.config) ?? AppConfig.load(from: AppPaths.config)
        guard SX3Flag.on(c) else { return nil }
        return Env(root: WorkspaceService.root(support: AppPaths.support.path),
                   runner: Runner(python: c.engine.sidecarPython, coreDir: c.engine.sidecarDir),
                   api: PacenoteAccount.shared.base.absoluteString,
                   get: { path in try? await PacenoteAccount.shared.api("GET", path) },
                   token: { try? await PacenoteAccount.shared.accessToken() })
    }
}

struct TeamCallRow: View {
    let item: TeamCalls.Item
    /// PB-15 A17: the Score chip ("Support 78%", "No score"), nil when the Team tab shows no analysis for this call.
    var chip: TeamCallAnalysis.Chip? = nil

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(item.ownerName.isEmpty ? L("team.someone") : item.ownerName).pnSection().foregroundStyle(PN.C.text)
                    Text(TeamCalls.title(item, privateLabel: L("team.private"), untitled: L("team.untitled")))
                        .font(PN.Font.body).foregroundStyle(item.isPrivate && item.title == nil ? PN.C.text3 : PN.C.text)
                        .lineLimit(1)
                }
                HStack(spacing: 8) {
                    if let s = item.start { Text(s.formatted(date: .abbreviated, time: .shortened)) }
                    if item.durationS > 0 { Text(TeamCalls.length(item.durationS)) }     // PB-122 app-T11: a search hit has no length
                    if !item.projectName.isEmpty { Text(item.projectName).lineLimit(1) }
                    if !TeamCalls.kind(item.callType).isEmpty { Text(item.callType) }
                }
                .font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
            Spacer()
            HStack(spacing: 6) {
                if let c = chip { TeamAnalysisChipText(chip: c).foregroundStyle(PN.C.text2) }
                if let s = item.salesShare {      // PB-113 (SX6)
                    Text(L("team.sales.share", ["share": SalesScore.percent(s)])).help(L("team.sales.share.help"))
                }
                if item.hasSheet { Image(systemName: "doc.text").help(L("team.mark.sheet")).accessibilityLabel(L("team.mark.sheet")) }
                if item.hasRecording { Image(systemName: "video").help(L("team.mark.rec")).accessibilityLabel(L("team.mark.rec")) }
                if item.hasSummary { Image(systemName: "text.alignleft").help(L("team.mark.summary")).accessibilityLabel(L("team.mark.summary")) }
                if item.isPrivate { Image(systemName: "lock").help(L("team.private.help")).accessibilityLabel(L("team.private")) }
            }
            .font(PN.Font.caption).foregroundStyle(PN.C.text3)
        }
        .padding(.vertical, 3)
    }
}

/// PB-113 (SX6): per rep, plan vs fact of the sales calls in the loaded list: the mean and the mean by week, oldest
/// first. Facts of the calls against the method, not a rating of the person (rules/sales.yaml > after_call > team).
struct TeamSalesTrendView: View {
    let trend: [TeamCalls.SalesTrend]
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(L("team.sales.trend")).pnSection().foregroundStyle(PN.C.text)
            ForEach(trend) { r in
                HStack(spacing: 8) {
                    Text(r.name.isEmpty ? L("team.someone") : r.name).font(PN.Font.body).foregroundStyle(PN.C.text)
                    Text(L("team.sales.trend.row", ["share": SalesScore.percent(r.share), "calls": "\(r.calls)",
                                                    "weeks": r.weeks.map { String($0.week.suffix(3)) + " " + SalesScore.percent($0.share) }.joined(separator: " > ")]))
                        .font(PN.Font.caption).foregroundStyle(PN.C.text2)
                }
            }
            Text(L("team.sales.trend.note")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 6)
    }
}

/// PB-15 A18 (7.2, Decision 5 (b)): "Average score by person", one column per standard, never mixed. People in name order;
/// a click on a standard's header sorts by its average (high to low, low to high, back to name). The order is this view's
/// own state: it lasts while the Overview is open and is never saved. Plain text only: no rank, no colour by value, no
/// mark of the highest or lowest person.
struct TeamAnalysisAveragesView: View {
    let averages: TeamCallAnalysis.Averages
    @State private var sort: TeamCallAnalysis.AverageSort = .name

    private func columnName(_ c: TeamCallAnalysis.AverageColumn) -> String { c.presetNameKey.map { L($0) } ?? c.preset }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(L("teamtab.overview.average")).pnSection().foregroundStyle(PN.C.text)
            // a long list (C-level across teams) scrolls inside the card so the usage table below keeps its room
            ViewThatFits(in: .vertical) {
                grid
                ScrollView { grid }.frame(height: 220)
            }
        }
        .padding(.vertical, 6)
    }

    private var grid: some View {
        Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 4) {
            GridRow {
                Button { sort = .name } label: { header(L("team.col.person"), on: sort == .name, arrow: nil) }
                    .buttonStyle(.plain)
                if averages.columns.isEmpty {
                    // nobody has a run yet: one Score column of "No score"
                    header(L("teamtab.analysis.score"), on: false, arrow: nil)
                }
                ForEach(averages.columns) { c in
                    Button { sort = TeamCallAnalysis.nextSort(sort, preset: c.preset) } label: { header(columnName(c), on: isSorted(c), arrow: arrow(c)) }
                        .buttonStyle(.plain)
                        .help(L("teamtab.analysis.score"))
                        .accessibilityLabel(L("teamtab.analysis.score") + ": " + columnName(c))
                }
            }
            ForEach(TeamCallAnalysis.sorted(averages, by: sort)) { r in
                GridRow {
                    Text(r.name.isEmpty ? L("team.someone") : r.name).font(PN.Font.body).foregroundStyle(PN.C.text).lineLimit(1)
                    if averages.columns.isEmpty { cell(r, "") }
                    ForEach(averages.columns) { c in cell(r, c.preset) }
                }
            }
        }
    }

    private func cell(_ r: TeamCallAnalysis.AverageRow, _ preset: String) -> some View {
        HStack(spacing: 6) {
            Text(L(r.value(preset))).foregroundStyle(PN.C.text2)
            if let u = r.unscoredText(preset) { Text(L(u)).foregroundStyle(PN.C.text3) }
        }
        .font(PN.Font.caption)
    }

    private func isSorted(_ c: TeamCallAnalysis.AverageColumn) -> Bool {
        if case let .score(p, _) = sort { return p == c.preset }
        return false
    }

    private func arrow(_ c: TeamCallAnalysis.AverageColumn) -> String? {
        if case let .score(p, d) = sort, p == c.preset { return d ? "chevron.down" : "chevron.up" }
        return nil
    }

    private func header(_ text: String, on: Bool, arrow: String?) -> some View {
        HStack(spacing: 3) {
            Text(text).pnLabel().foregroundStyle(on ? PN.C.text : PN.C.text3)
            if let arrow { Image(systemName: arrow).font(.system(size: 9)).foregroundStyle(PN.C.text3) }
        }
        .contentShape(Rectangle())
    }
}

// MARK: overview

/// One row of the overview table; nil shares sort as -1 so they go last in a descending sort.
struct TeamOverviewRow: Identifiable {
    let id: String
    let name: String
    let n: TeamCalls.Numbers
    var calls: Int { n.calls }
    var hours: Double { n.hours }
    var sheet: Double { n.sheetShare ?? -1 }
    var tips: Int { n.tipsShown }
    var useful: Double { n.usefulShare ?? -1 }
    var asks: Int { n.askNow }
    var talk: Double { n.talkMedian ?? -1 }
    var topics: Double { n.topicsShare ?? -1 }
    var decisions: Int { n.decisions }
    var tasks: Int { n.tasksOpen }
    var risks: Int { n.risks }
    var recorded: Int { n.recorded }
}

struct TeamOverviewView: View {
    @ObservedObject var store = TeamStore.shared
    @State private var order = [KeyPathComparator(\TeamOverviewRow.calls, order: .reverse)]

    private var rows: [TeamOverviewRow] {
        (store.overview?.people ?? []).map { TeamOverviewRow(id: $0.id, name: $0.name.isEmpty ? store.person($0.id) : $0.name, n: $0.n) }
            .sorted(using: order)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let o = store.overview {
                summary(o.team).padding(.horizontal, 20).padding(.top, 12)
                weeks(o.weeks).padding(.horizontal, 20)
                // PB-15 A18: gated at draw time too, like the row chip, so a policy turned off hides it at once
                if let a = store.averages, !a.rows.isEmpty, TeamStore.analysisLevel(store.orgID) != nil {
                    TeamAnalysisAveragesView(averages: a).padding(.horizontal, 20)
                }
                Table(rows, sortOrder: $order) {
                    TableColumn(L("team.col.person"), value: \TeamOverviewRow.name)
                    TableColumn(L("team.col.calls"), value: \TeamOverviewRow.calls) { Text("\($0.calls)") + Text($0.n.privateCalls > 0 ? " (\($0.n.privateCalls))" : "").foregroundColor(PN.C.text3) }
                    TableColumn(L("team.col.hours"), value: \TeamOverviewRow.hours) { Text(TeamCalls.hours($0.hours)) }
                    TableColumn(L("team.col.rec"), value: \TeamOverviewRow.recorded) { Text("\($0.recorded)") }
                    TableColumn(L("team.col.sheet"), value: \TeamOverviewRow.sheet) { Text(TeamCalls.percent($0.n.sheetShare)) }
                    TableColumn(L("team.col.tips"), value: \TeamOverviewRow.useful) { Text("\($0.tips) / \(TeamCalls.percent($0.n.usefulShare)) / \($0.asks)") }
                    TableColumn(L("team.col.talk"), value: \TeamOverviewRow.talk) { Text(TeamCalls.percent($0.n.talkMedian)) }
                    TableColumn(L("team.col.topics"), value: \TeamOverviewRow.topics) { Text(TeamCalls.percent($0.n.topicsShare)) }
                    TableColumn(L("team.col.decisions"), value: \TeamOverviewRow.decisions) { Text("\($0.decisions) / \($0.risks)") }
                    TableColumn(L("team.col.tasks"), value: \TeamOverviewRow.tasks) { Text("\($0.n.tasksOpen) / \($0.n.tasksClosed)") }
                }
                .font(PN.Font.caption)
                Text(L("team.overview.note")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    .fixedSize(horizontal: false, vertical: true).padding(.horizontal, 20).padding(.bottom, 10)
            } else if !store.loading {
                Text(L("team.empty")).font(PN.Font.body).foregroundStyle(PN.C.text2).padding(20)
            }
        }
    }

    private func summary(_ n: TeamCalls.Numbers) -> some View {
        Text(L("team.overview.line", ["calls": "\(n.calls)", "private": "\(n.privateCalls)", "hours": TeamCalls.hours(n.hours),
                                      "sheet": TeamCalls.percent(n.sheetShare), "useful": TeamCalls.percent(n.usefulShare),
                                      "decisions": "\(n.decisions)", "open": "\(n.tasksOpen)", "risks": "\(n.risks)"]))
            .font(PN.Font.body).foregroundStyle(PN.C.text).fixedSize(horizontal: false, vertical: true)
    }

    /// Calls by week as small bars (the shape only; the numbers are in the table and on hover).
    private func weeks(_ w: [TeamCalls.Week]) -> some View {
        let top = max(w.map(\.n.calls).max() ?? 0, 1)
        return HStack(alignment: .bottom, spacing: 4) {
            ForEach(w) { x in
                RoundedRectangle(cornerRadius: PN.r(2)).fill(PN.C.brand)
                    .frame(width: 14, height: max(2, 40 * CGFloat(x.n.calls) / CGFloat(top)))
                    .help(L("team.week.help", ["week": x.week, "calls": "\(x.n.calls)", "hours": TeamCalls.hours(x.n.hours)]))
            }
        }
        .frame(height: 42, alignment: .bottom)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(L("team.weeks.a11y", ["n": "\(w.count)"]))
    }
}

// MARK: a colleague's call (read only)

struct TeamCallPage: View {
    let orgID: String
    let callID: String
    @State var section: String
    @State var detail: TeamCalls.Detail?
    /// PB-329: the notes read once into the owner's blocks when the call is loaded (never in `body`)
    @State var notes = TeamCallNotes.Page()
    /// PB-330: the server id of each task row of `notes.lists.tasks` (nil: no real id, no Comment)
    @State private var taskIDs: [String?] = []
    @ObservedObject var lead = LeadItemsStore.shared
    @State var owner = ""
    @State var problem: String?
    @State private var width: CGFloat = 1000
    /// Shot mode only (PB-329): a fixed call shown with no request, and whose it is.
    nonisolated(unsafe) static var shotDetail: (TeamCalls.Detail, String)?
    /// PB-15 A17: the analysis answer, read once when the Analysis tab is opened (a served read is a "Who viewed" line).
    @State private var analysisData: Data?
    @State private var analysisRules: CallAnalysisPresets.File?
    @State private var analysisAsked = false
    @State private var analysisDone = false
    @State private var analysisProblem: String?
    @ObservedObject private var sm = SalesMethods.shared
    // PB-122 app-T16: the call's files on the server, downloaded only when opened and wiped when the page closes
    @State private var remoteSession = RemoteOpen.newSession()
    @State var remotePicks: [RemoteOpen.Pick] = []
    @State private var remoteFiles: [String: String] = [:]
    @State var remoteNote: String?
    @State var remoteDown = false
    // the style Daybook (Daybook/DayTeamCall.swift): comments, who can open it, edits
    @StateObject var share = DayCallShare()
    @ObservedObject var nav = HomeNav.shared
    @Environment(\.pnTheme) var t

    /// PB-15 A17: the level the Team tab shows call analysis at here (nil: none).
    private var level: CallAnalysisTeamType.Policy? { TeamStore.analysisLevel(orgID) }

    /// PB-113 (SX6): a sales call also has its scorecard; PB-15 A17: the call analysis at `scores` and `evidence`.
    /// PB-329: one Analysis tab (the call's numbers and its analysis); the participants are in the header.
    func sections(_ d: TeamCalls.Detail) -> [String] {
        TeamCallNotes.tabs(d, notes, analysisAllowed: TeamCallAnalysis.tab(level: level, isPrivate: d.isPrivate))
    }

    /// The Sales method's criterion names by their run key ("method.<method>.<key>"), as on the person's own page.
    private var methodNames: [String: String] {
        var m: [String: String] = [:]
        for meth in sm.methods { for c in meth.criteria where !c.name.isEmpty { m["method.\(meth.key).\(c.key)"] = c.name } }
        return m
    }

    var body: some View {
        Group { if t.style == .daybook { dayTeamPage } else { page } }
        .task { await load(); await remoteList() }
        .onDisappear { remoteClose() }
        .onChange(of: section) { _, s in if s == "analysis" { Task { await loadAnalysis() } } }
        .trackScreen("team_call_page", sub: section, o: orgID)
    }

    private var page: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let d = detail {
                head(d).padding(.horizontal, 20).padding(.top, 14).padding(.bottom, 8)
                if d.isPrivate && d.title == nil {
                    Text(L("team.private.page")).font(PN.Font.body).foregroundStyle(PN.C.text2).padding(20)
                    Spacer()
                } else {
                    PNSegmented(selection: $section, options: sections(d).map { ($0, L("team.sec." + $0)) })
                        .labelsHidden().padding(.horizontal, 20).padding(.bottom, 8)
                    Divider()
                    ScrollView {
                        content(d).frame(maxWidth: .infinity, alignment: .leading).padding(20)
                            .environment(\.pageFlat, true)
                            .environment(\.pageWide, width >= 900)
                    }
                    .background(GeometryReader { g in
                        Color.clear.onAppear { width = g.size.width }.onChange(of: g.size.width) { _, w in width = w }
                    })
                }
            } else if let p = problem {
                Text(p).font(PN.Font.body).foregroundStyle(PN.C.danger).padding(20)
                Spacer()
            } else {
                PNSpinner(size: 24).padding(20)
                Spacer()
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(PN.C.bg)
    }

    /// PB-122 app-T16: list the call's files (metadata only, no "who viewed" row); with the server down say so.
    private func remoteList() async {
        guard Self.shotDetail == nil, let env = RemoteOpen.appEnv(), let project = RemoteOpen.project(ofCall: callID) else { return }
        let target = RemoteOpen.Target.colleague(projectID: project, callID: callID)
        remoteSession = RemoteOpen.newSession()          // a page shown again starts a new session (the old one was closed)
        remoteDown = false; remoteNote = nil
        RemoteOpen.activate(remoteSession)
        switch await RemoteOpen.list(target, env: env) {
        case .items(let items): remotePicks = RemoteOpen.picks(items, target: target)
        case .offline: remoteDown = true; remoteNote = L("storage.serverDown"); RemoteOpen.serverDown(session: remoteSession, env: env)
        case .refused: remotePicks = []
        }
    }

    /// Opening one file downloads it into the workspace (purpose open: the owner sees it in "Who viewed my calls").
    func remoteOpen(_ pick: RemoteOpen.Pick) {
        if let f = remoteFiles[pick.id] { openOpened(f, kind: pick.item.kind); return }
        guard let env = RemoteOpen.appEnv(), let project = RemoteOpen.project(ofCall: callID) else { return }
        let session = remoteSession
        Task {
            let out = await RemoteOpen.open(session: session, target: .colleague(projectID: project, callID: callID), picks: [pick], env: env)
            switch out {
            case .opened(let o):
                remoteFiles.merge(o.files) { _, b in b }
                remoteNote = o.failed.isEmpty ? nil : L("team.err.server", ["text": o.failed.values.sorted().joined(separator: ", ")])
                if let f = o.files[pick.id] { openOpened(f, kind: pick.item.kind) }
            case .serverDown: remoteFiles = [:]; remoteDown = true; remoteNote = L("storage.serverDown")
            case .refused(let r), .failed(let r): remoteNote = L("team.err.server", ["text": r])
            case .nothing: break
            }
        }
    }

    /// PB-122-int-H (BUG J): a colleague's recording plays inside Pacenote; the default app would keep a copy of it.
    private func openOpened(_ f: String, kind: String) {
        if kind == "recording" || RecordingPlayback.isMedia(f) { RecordingPlayerWindow.show(path: f) } else { NSWorkspace.shared.open(URL(fileURLWithPath: f)) }
    }

    private func remoteClose() {
        guard let env = RemoteOpen.appEnv() else { return }
        RemoteOpen.close(session: remoteSession, env: env)
        remoteFiles = [:]
    }

    func load() async {
        if let s = DayTeamShots.call, ShotDemo.active {
            if let x = TeamCalls.detail(s.call) { show(x, owner: CallSharing.info(s.call)?.ownerName ?? "") }
            share.shotState(s.call, comments: s.comments, access: s.access); return
        }
        if let s = Self.shotDetail { show(s.0, owner: s.1); return }
        do {
            let (d, c) = try await PacenoteAccount.shared.api("GET", "/v1/calls/" + callID + "?" + TeamCalls.query([("org_id", orgID)]))
            if c == 200, let x = TeamCalls.detail(d) {
                // a person the call was opened to may not read the people list: the call itself names its author
                let said = CallSharing.info(d)?.ownerName ?? ""
                let name = said.isEmpty ? await ownerName(x.ownerID) : said
                // PB-329: the notes are parsed once, off the main thread, before the page shows them
                notes = await Task.detached { TeamCallNotes.page(x, owner: name) }.value
                taskIDs = LeadItems.taskIDs(x)
                owner = name; detail = x
                if t.style == .daybook { await share.start(org: orgID, call: callID, data: d) }
            } else { problem = L("team.err.server", ["text": PacenoteServer.problem(d, status: c)]) }
        } catch { problem = L("team.err.network") }
        if let d = detail, !sections(d).contains(section) { section = "summary" }
        if section == "analysis" { await loadAnalysis() }
        // PB-330: the lead's tasks and comments; an older server (404), off or no right shows nothing, no error
        if let d = detail, !(d.isPrivate && d.title == nil) { await lead.load(call: callID, org: orgID) }
    }

    /// PB-330: the lead's tasks and Add task at the end of the tasks block (nil: the server offers nothing here). Items
    /// added before the right was switched off stay visible.
    var leadTasks: AnyView? {
        guard let l = lead.list(callID), l.enabled || !l.items.isEmpty else { return nil }
        return AnyView(LeadTasksLeadView(call: callID, org: orgID))
    }

    /// PB-330: the comments under a task of the call, and Comment where the task has a server id.
    private var taskFooter: ((Int) -> AnyView)? {
        guard lead.list(callID) != nil else { return nil }
        let ids = taskIDs, call = callID, org = orgID
        return { i in AnyView(LeadCommentsView(call: call, org: org, taskID: i < ids.count ? ids[i] : nil)) }
    }

    /// PB-329: the name of the person whose call it is. The call detail has only owner_id: the Team tab's people when
    /// they are loaded, else the organization's people list once (a page opened from Home before the Team tab).
    private func ownerName(_ id: String) async -> String {
        guard !id.isEmpty else { return "" }
        let known = TeamStore.shared.person(id)
        if !known.isEmpty { return known }
        guard let r = try? await PacenoteAccount.shared.api("GET", TeamCalls.peoplePath(org: orgID)), r.1 == 200,
              let p = TeamCalls.people(r.0) else { return "" }
        return p.people.first { $0.id == id }?.label ?? ""
    }

    private func show(_ x: TeamCalls.Detail, owner name: String) {
        notes = TeamCallNotes.page(x, owner: name); taskIDs = LeadItems.taskIDs(x); owner = name; detail = x
        if !sections(x).contains(section) { section = "summary" }
    }

    /// PB-15 A17: `GET /v1/calls/{id}/analysis`, once, only when the level allows it and the call is not private. Not
    /// served (404), the plan (403), an older server (405) or a gone call (410): "Nothing here", no error.
    private func loadAnalysis() async {
        guard !analysisAsked, let d = detail, TeamCallAnalysis.fetches(level: level, isPrivate: d.isPrivate) else { return }
        analysisAsked = true
        defer { analysisDone = true }
        if Self.shotDetail != nil { return }       // shot mode: no request
        if analysisRules == nil { analysisRules = await Task.detached { callAnalysisRules }.value }
        sm.load()
        do {
            let (data, c) = try await PacenoteAccount.shared.api("GET", TeamCallAnalysis.path(org: orgID, call: callID))
            if c == 200 { analysisData = data } else if !TeamCallAnalysis.quietMiss(c) {
                analysisProblem = L("team.err.server", ["text": PacenoteServer.problem(data, status: c)])
            }
        } catch { analysisProblem = L("team.err.network") }
    }

    /// PB-329: the one Analysis tab: the call's numbers (tips, Ask now, talk share, Sheet topics), then the call
    /// analysis where the level allows it (PB-15 A17, read only when this tab is opened).
    @ViewBuilder private func analysisTab(_ d: TeamCalls.Detail) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            if let a = d.analysis {
                Text(L("team.analysis", ["tips": "\(a.tipsShown)", "useful": TeamCalls.percent(a.usefulShare), "asks": "\(a.askNow)",
                                         "talk": TeamCalls.percent(a.talkMedian), "hit": "\(a.topicsHit)", "total": "\(a.topicsTotal)"]))
                    .font(PN.Font.body).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            }
            if TeamCallAnalysis.tab(level: level, isPrivate: d.isPrivate) {
                if d.analysis != nil { Divider() }
                analysis(d)
            }
        }
    }

    @ViewBuilder private func analysis(_ d: TeamCalls.Detail) -> some View {
        if let p = analysisProblem {
            Text(p).font(PN.Font.body).foregroundStyle(PN.C.danger)
        } else if let data = analysisData, let rules = analysisRules,
                  let v = TeamCallAnalysis.shown(data, level: level, isPrivate: d.isPrivate, rules: rules, lang: L10n.lang, methodNames: methodNames) {
            TeamAnalysisCard(v: v)
        } else if analysisDone || !TeamCallAnalysis.fetches(level: level, isPrivate: d.isPrivate) {
            muted(L("team.none"))
        } else {
            PNSpinner(size: 16)
        }
    }

    private func head(_ d: TeamCalls.Detail) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(d.title ?? L("team.private")).font(PN.sys(18, .semibold)).foregroundStyle(PN.C.text)
            // PB-329: whose call it is first, so the notes' "I" never reads as the lead; one length for the whole page
            let who = owner.isEmpty ? L("team.someone") : owner
            HStack(spacing: 8) {
                Text(L("team.page.whose", ["name": who])).foregroundStyle(PN.C.text2)
                if let s = d.start { Text(s.formatted(date: .abbreviated, time: .shortened)) }
                if notes.minutes > 0 { Text(TeamCalls.length(d.durationS)) }     // the same rounded words as the list row
                if !TeamCalls.kind(d.callType).isEmpty { Text(d.callType) }
                // PB-330: honest when the lead may add tasks and comments (the rest stays read only)
                Text(L(lead.list(callID)?.offersAdd == true ? "lead.readonlyExceptTasks" : "team.readonly"))
            }
            .font(PN.Font.caption).foregroundStyle(PN.C.text3)
            if !(d.isPrivate && d.title == nil) {
                let p = notes.people
                if !p.isEmpty {
                    Text([p.ours.isEmpty ? "" : L("team.page.ours", ["names": p.ours.joined(separator: ", ")]),
                          p.theirs.isEmpty ? "" : L("team.page.theirs", ["names": p.theirs.joined(separator: ", ")]),
                          p.other.isEmpty ? "" : L("team.page.people", ["names": p.other.joined(separator: ", ")])]
                        .filter { !$0.isEmpty }.joined(separator: " · "))
                        .font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                }
                if notes.notes != nil || !notes.rest.isEmpty {
                    Text(L("team.page.voice", ["name": who])).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            HStack(spacing: 8) {
                if let u = d.recording {
                    Button(L("team.drive.rec")) {
                        AnalyticsTracker.shared.action("open_drive_recording", scr: "team_call_page", o: orgID)
                        NSWorkspace.shared.open(u)
                    }
                    .buttonStyle(.pnSecondary)
                }
                if let u = d.transcript {
                    Button(L("team.drive.transcript")) {
                        AnalyticsTracker.shared.action("open_drive_transcript", scr: "team_call_page", o: orgID)
                        NSWorkspace.shared.open(u)
                    }
                    .buttonStyle(.pnSecondary)
                }
            }
            if d.recording != nil || d.transcript != nil {
                Text(L("team.drive.note")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
            if !remotePicks.isEmpty && !remoteDown {      // PB-122 app-T16: server down shows no file at all
                HStack(spacing: 8) {
                    ForEach(remotePicks) { pick in Button(pick.item.name) { remoteOpen(pick) }.buttonStyle(.pnSecondary) }
                }
            }
            if let n = remoteNote { Text(n).font(PN.Font.caption).foregroundStyle(PN.C.danger) }
        }
    }

    @ViewBuilder func content(_ d: TeamCalls.Detail) -> some View {
        switch section {
        case "decisions", "tasks", "risks": list(section)
        case "discussed": CallNotesTextBlocks(blocks: notes.rest)
        case "sheet": sheet(d.sheet)
        case "sales":
            if let c = d.sales { TeamSalesCard(card: c) } else { muted(L("team.none")) }
        case "analysis": analysisTab(d)
        default: summary()
        }
    }

    /// PB-329: the owner's Summary blocks, read only (no transcript, so the times are text): Decisions, Next steps,
    /// Risks, Open questions, Questions during the call on the left; In short, Recap, Topics on the right. Notes without
    /// Meeting notes are shown as formatted text.
    @ViewBuilder private func summary() -> some View {
        if let m = notes.notes {
            PageColumns(side: 380) {
                VStack(alignment: .leading, spacing: 26) {
                    CallNotesListBlocks(m: m, lists: notes.lists, taskDone: notes.taskDone, leadTasks: leadTasks, taskFooter: taskFooter)
                }
            } right: {
                VStack(alignment: .leading, spacing: 26) {
                    CallNotesSummaryBlocks(m: m, onTopics: notes.rest.isEmpty ? nil : { section = "discussed" })
                }
            }
        } else if !notes.rest.isEmpty {
            VStack(alignment: .leading, spacing: 26) {
                if !notes.lists.isEmpty || leadTasks != nil {
                    CallNotesListBlocks(m: nil, lists: notes.lists, taskDone: notes.taskDone, leadTasks: leadTasks, taskFooter: taskFooter)
                }
                CallNotesTextBlocks(blocks: notes.rest)
            }
        } else if !notes.lists.isEmpty || leadTasks != nil {
            CallNotesListBlocks(m: nil, lists: notes.lists, taskDone: notes.taskDone, leadTasks: leadTasks, taskFooter: taskFooter)
        } else {
            muted(L("team.none"))
        }
    }

    /// One list of the page (the server's rows, else the notes'), in the owner's rows. PB-330: the tasks list has the
    /// lead's tasks, Add task and the comments.
    private func list(_ part: String) -> some View {
        CallNotesListBlocks(m: nil, lists: notes.lists, taskDone: notes.taskDone, parts: [part], emptyText: L("team.none"),
                            leadTasks: part == "tasks" ? leadTasks : nil, taskFooter: part == "tasks" ? taskFooter : nil)
    }

    private func muted(_ s: String) -> some View { Text(s).font(PN.Font.body).foregroundStyle(PN.C.text3) }

    @ViewBuilder private func sheet(_ data: Data?) -> some View {
        if let data, let s = try? MeetingSheetIO.decode(data) {
            VStack(alignment: .leading, spacing: 12) {
                if let g = s.goal, !g.isEmpty { Text(g).font(PN.Font.body) }
                ForEach(s.blocks.filter(\.visible).sorted { $0.order < $1.order }) { b in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(b.title).pnSection()
                        ForEach(b.facts) { f in
                            Text((f.label.map { $0 + ": " } ?? "") + f.text).font(PN.Font.body).textSelection(.enabled)
                        }
                    }
                }
            }
        } else if data != nil {
            muted(L("team.sheet.unknown"))
        } else {
            muted(L("team.none"))
        }
    }

}

/// PB-113 (SX6): the scorecard of a colleague's sales call, read only: each criterion's score 0/1/2 (N/A when
/// skipped) with its time, plan vs fact, the next step's state and the kinds of the deal risks. No quotes (PB-15 A12,
/// Decision 15 (a)): the person's own Sales card on the Mac keeps them.
struct TeamSalesCard: View {
    let card: SalesScore.Card
    @ObservedObject private var sm = SalesMethods.shared
    var body: some View {
        let method = sm.methods.first { $0.key == card.method }
        let p = card.plan
        VStack(alignment: .leading, spacing: 8) {
            Text(L("team.sales.method", ["method": method?.name ?? card.method.uppercased()])).pnSection()
            ForEach(Array(card.rows.enumerated()), id: \.offset) { _, r in
                VStack(alignment: .leading, spacing: 2) {
                    Text(head(r, method)).font(PN.Font.body)
                    if !r.t.isEmpty {
                        Text(String(r.t.prefix(8))).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                    }
                }
            }
            Divider()
            Text(p.has ? L("sales.planFact", ["share": SalesScore.percent(p.share), "planned": "\(p.planned)", "covered": "\(p.covered)",
                                             "partly": "\(p.partly)", "bonus": "\(p.bonus)"]) : L("sales.noPlan"))
                .font(PN.Font.caption).foregroundStyle(PN.C.text2)
            Text(L("team.sales.next." + (["set", "no_owner", "no_date"].contains(card.nextStep) ? card.nextStep : "none")))
                .font(PN.Font.caption).foregroundStyle(card.nextStep == "set" ? PN.C.text2 : PN.C.onMe)
            if !card.risks.isEmpty {        // kinds only: the part carries no names or texts with them
                Text(L("team.sales.risks")).font(PN.Font.caption).foregroundStyle(PN.C.text)
                ForEach(card.risks, id: \.self) { k in
                    Text(L("team.sales.risk." + k)).font(PN.Font.caption).foregroundStyle(PN.C.onMe)
                }
            }
        }
        .onAppear { sm.load() }
    }

    private func head(_ r: SalesScore.Row, _ m: SalesMethods.Method?) -> String {
        let name: String = m?.criteria.first(where: { $0.key == r.key })?.name ?? r.key
        let score: String = r.score.map { L("sales.score", ["score": "\($0)"]) } ?? L("sales.score.na")
        return name + ": " + score
    }
}

/// PB-15 A17 (spec 7.2, 10.4): the Score chip of a team call row, "Support 78%" or "No score"; the standard's name on hover.
struct TeamAnalysisChipText: View {
    let chip: TeamCallAnalysis.Chip
    var body: some View {
        let name = chip.presetNameKey.map { L($0) } ?? chip.preset
        Text(L(chip.text(name: name))).monospacedDigit()
            .help(L("analysis.preset", ["preset": name]))
            .accessibilityLabel(L("teamtab.analysis.score") + ": " + L(chip.text(name: name)))
    }
}

/// PB-15 A17 (spec 7.2, 10.4): the analysis of a colleague's call, read only. The standard and its percent (or the state),
/// the criteria with their level marks and names. At `evidence`, for a call that carries it, a click on a criterion shows
/// its explanation, the quotes with their times as plain text (the lead has no transcript) and the better phrase; a call
/// read at `scores` under `evidence` says "Scores only for this call". What is shown comes from TeamCallAnalysis
/// (CoreChecks callAnalysisVisibilityPB15); this view only draws it.
struct TeamAnalysisCard: View {
    let v: TeamCallAnalysis.Shown
    @State private var open = Set<String>()

    var body: some View {
        let name = v.presetNameKey.map { L($0) } ?? v.preset
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline) {
                Text(L("analysis.preset", ["preset": name])).pnSection()
                Spacer()
                if v.score != nil, let h = v.headline { Text(L(h)).font(PN.Font.body).monospacedDigit() }
            }
            if v.score == nil, let h = v.headline { Text(L(h)).font(PN.Font.body).foregroundStyle(PN.C.text2) }
            if let n = v.note { Text(L(n)).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
            ForEach(v.rows, id: \.key) { r in row(r) }
        }
    }

    @ViewBuilder private func row(_ r: CallAnalysisSection.Row) -> some View {
        let more = v.withEvidence && (!r.explanation.isEmpty || !r.evidence.isEmpty || !r.better.isEmpty)
        let isOpen = open.contains(r.key)
        VStack(alignment: .leading, spacing: 4) {
            Button {
                if isOpen { open.remove(r.key) } else { open.insert(r.key) }
            } label: {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    AnalysisLevelMark(glyph: r.glyph)
                    Text(r.name).font(PN.Font.body).foregroundStyle(PN.C.text)
                    Spacer(minLength: 8)
                    if more {
                        Image(systemName: isOpen ? "chevron.up" : "chevron.down").font(.system(size: 10, weight: .semibold)).foregroundStyle(PN.C.text3)
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(!more)
            .accessibilityElement(children: .combine)
            .accessibilityValue(L(r.glyph.labelKey))
            if isOpen && more {
                VStack(alignment: .leading, spacing: 6) {
                    if !r.explanation.isEmpty { Text(r.explanation).font(PN.Font.caption).foregroundStyle(PN.C.text2) }
                    ForEach(Array(r.evidence.enumerated()), id: \.offset) { _, q in
                        VStack(alignment: .leading, spacing: 2) {
                            Text("\u{201C}" + q.quote + "\u{201D}").font(PN.Font.body).textSelection(.enabled)
                            if !q.t.isEmpty { Text(L(q.label)).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
                        }
                    }
                    if !r.better.isEmpty {
                        Text(L("analysis.better")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                        Text(r.better).font(PN.Font.body).textSelection(.enabled)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                .padding(.leading, 20)
            }
        }
    }
}

// MARK: Settings > Account > Who viewed my calls (D47.7)

struct AccountCallViewsSection: View {
    @ObservedObject private var acct = PacenoteAccount.shared
    @State private var views: [TeamCalls.View]?
    @State private var failed = false
    @State private var open = false
    /// The shot harness only (`callViewsScenes`): a fixed list shown open, nothing is loaded.
    nonisolated(unsafe) static var shotViews: [TeamCalls.View]?

    var body: some View {
        if acct.me?.orgs.contains(where: { !$0.visibleTo.isEmpty }) == true {
            Section {
                Text(L("views.note")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                if open || Self.shotViews != nil {
                    if let v = views ?? Self.shotViews {
                        if v.isEmpty { Text(L("views.none")).foregroundStyle(PN.C.text2) }
                        ForEach(v) { x in
                            VStack(alignment: .leading, spacing: 2) {
                                HStack {
                                    Text(x.viewer).lineLimit(1)
                                    Text(x.title.isEmpty ? L("team.untitled") : x.title).foregroundStyle(PN.C.text2).lineLimit(1)
                                    Spacer()
                                    if let at = x.at { Text(at.formatted(date: .abbreviated, time: .shortened)).foregroundStyle(PN.C.text3) }
                                }
                                if let k = x.reasonKey { Text(L(k)).foregroundStyle(PN.C.text3).lineLimit(1) }
                            }
                            .font(PN.Font.caption)
                        }
                    } else if failed {
                        Text(L("usage.failed")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    } else {
                        PNSpinner(size: 16)
                    }
                } else {
                    HStack {
                        Button(L("views.show")) { open = true; Task { await load() } }.buttonStyle(.pnTertiary)
                        Spacer()
                    }
                }
            } header: { Text(L("views.head")).settingsAnchor("acc.views") }
        }
    }

    private func load() async {
        AnalyticsTracker.shared.screen("call_views")
        guard let r = try? await acct.api("GET", "/v1/me/call-views?days=90"), r.1 == 200, let v = TeamCalls.views(r.0) else { failed = true; return }
        views = v; failed = false
    }
}

// PB-122 app-T15: the shot of Settings > Account > Who viewed my calls with purposes (`--render-sheet-shots`, prefix
// `settings-account-views`): a prep, a manager, an open row and a row from an older server without a purpose.
// Demo data only (Mike Carter, Emily Parker); nothing is loaded.
extension SheetShots {
    func callViewsScenes() -> [Scene] {
        [Scene(name: "settings-account-views", size: NSSize(width: 720, height: 1500), make: {
            let ses = PacenoteServer.Session(refreshToken: "demo", refreshExpires: ShotDemo.now.addingTimeInterval(50 * 86400),
                                             email: "mike@example.com", name: "Mike Carter")
            let me = PacenoteServer.me(["user": ["email": "mike@example.com", "name": "Mike Carter"], "organizations": [
                ["id": "o2", "name": "Northwind Studio", "kind": "team", "org_role": "member", "plan": "team", "visible_to": ["team_lead"]]]])
            PacenoteAccount.shared.shotState(session: ses, me: me)
            let iso = ISO8601DateFormatter()
            func at(_ h: Double) -> String { iso.string(from: ShotDemo.now.addingTimeInterval(-h * 3600)) }
            AccountCallViewsSection.shotViews = TeamCalls.views(try! JSONSerialization.data(withJSONObject: ["days": 90, "items": [
                ["call_id": "c1", "title": "Weekly sync", "viewer_name": "Emily Parker", "viewer_email": "emily@example.com", "at": at(3), "reason": "prep"],
                ["call_id": "c2", "title": "Pricing review", "viewer_name": "Emily Parker", "viewer_email": "emily@example.com", "at": at(26), "reason": "manager"],
                ["call_id": "c2", "title": "Pricing review", "viewer_name": "Emily Parker", "viewer_email": "emily@example.com", "at": at(26), "reason": "open"],
                ["call_id": "c3", "title": "Intro with Northwind", "viewer_name": "", "viewer_email": "emily@example.com", "at": at(50)]]]))
            return AnyView(AccountSettingsPane())
        })]
    }
}
