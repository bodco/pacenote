// The team's calls for the Calls screen in the style Daybook. One span (a day, a week, a month) is loaded at a time, from
// the endpoints of the Team tab and the team calendar. Everything stays in memory and goes at sign-out (D47.9): no file,
// no project name in project-colours.json. The rules are TeamBoard's (LiveTipsCore).

import LiveTipsCore
import SwiftUI

@MainActor
final class DayTeamStore: ObservableObject {
    static let shared = DayTeamStore()

    /// The team's own choice of organization. The screen takes it as a parameter, so another choice can stand in its place.
    @Published var org = ""
    @Published var day = Calendar.current.startOfDay(for: ShotDemo.now)
    @Published var picked = Set<String>()
    @Published private(set) var people: [TeamBoard.Person] = []
    @Published private(set) var entries: [TeamBoard.Entry] = []
    @Published private(set) var loading = false
    @Published private(set) var problem: String?
    /// The span has more calls than the screen reads: it says so.
    @Published private(set) var partial = false
    /// Organizations where a call was opened to me by name and I lead nobody.
    @Published private(set) var guestOrgs: [String] = []
    /// The pictures: fixed entries, nothing is asked from a server.
    private(set) var demo = false

    private struct Part { var entries: [TeamBoard.Entry]; var partial: Bool; var at: TimeInterval }
    private var parts: [String: Part] = [:]
    private var list: [TeamCalls.Person] = [], listOrg = ""
    private var colours: ProjectColours?
    private var generation = 0, asked = false
    private var granted = Set<String>()

    private init() {
        for n in [PacenoteAccount.orgsChanged, PacenoteAccount.sessionChanged] {
            NotificationCenter.default.addObserver(forName: n, object: nil, queue: .main) { _ in
                MainActor.assumeIsolated { DayTeamStore.shared.clear() }
            }
        }
    }

    func clear() {
        generation += 1
        parts = [:]; list = []; listOrg = ""; people = []; entries = []; picked = []; problem = nil; partial = false; loading = false
        guestOrgs = []; granted = []; asked = false; colours = nil
    }

    // MARK: who has it

    private var me: String { PacenoteAccount.shared.me?.userID ?? "" }
    static func shares(_ org: String) -> Bool { PacenoteAccount.shared.me?.org(org)?.callSharing == true }
    static func leads(_ org: String) -> Bool { TeamStore.orgs.contains { $0.id == org } }

    /// The organizations with a Team side: those I lead in, then those where a call was opened to me.
    var orgs: [PacenoteServer.Org] {
        let lead = TeamStore.orgs
        return lead + (PacenoteAccount.shared.me?.orgs ?? []).filter { o in guestOrgs.contains(o.id) && !lead.contains { $0.id == o.id } }
    }
    var visible: Bool { demo || !orgs.isEmpty }

    /// A call that was opened to me by name: no Meeting Sheet and no analysis there.
    func isGranted(_ call: String, org: String) -> Bool { granted.contains(call) || (!demo && !Self.leads(org)) }

    /// Once a session: is there a call opened to someone who leads nobody? Only where the server shares calls.
    func askGuest() async {
        guard !asked, !demo, let m = PacenoteAccount.shared.me else { return }
        asked = true
        let gen = generation
        for o in m.orgs where o.callSharing && !Self.leads(o.id) {
            var f = TeamCalls.Filter(from: ShotDemo.now.addingTimeInterval(-360 * 86400), to: ShotDemo.now.addingTimeInterval(86400))
            f.scope = "shared"
            guard let r = try? await PacenoteAccount.shared.api("GET", TeamCalls.listPath(org: o.id, filter: f, limit: 1)), r.1 == 200,
                  gen == generation, TeamCalls.page(r.0)?.items.isEmpty == false else { continue }
            guestOrgs.append(o.id)
        }
    }

    // MARK: load

    private func key(_ org: String, _ r: DateInterval, _ owners: [String]) -> String {
        [org, "\(r.start.timeIntervalSince1970)", "\(r.end.timeIntervalSince1970)", owners.joined(separator: ",")].joined(separator: "|")
    }

    /// The span around `day`. What was read less than two minutes ago is shown again; older data shows while it is read anew.
    func load(org: String, span: TeamBoard.Span, force: Bool = false) async {
        guard !demo, !org.isEmpty else { return }
        generation += 1
        let gen = generation, range = TeamBoard.range(span, day), whole = key(org, range, [])
        // everyone at once, so a click on a person needs no server; only where that is too much are the chosen asked for
        let owners = parts[whole]?.partial == true ? picked.sorted() : []
        let k = key(org, range, owners), known = parts[k] ?? parts[whole]
        entries = known?.entries ?? []; partial = known?.partial ?? false; problem = nil
        refreshPeople(org)
        if !force, let p = parts[k], ProcessInfo.processInfo.systemUptime - p.at < 120 { loading = false; return }
        loading = true
        defer { if gen == generation { loading = false } }

        let lead = Self.leads(org)
        async let events = lead ? calendar(org, range) : []
        async let names: Void = lead ? loadPeople(org, gen) : ()
        var calls: [TeamCalls.Item] = [], byName: [TeamCalls.Item] = [], more = false
        do {
            if lead { (calls, more) = try await pages(org, range, owners, "team") }
        } catch let e as Trouble {
            if gen == generation, !Task.isCancelled { problem = e.text }
            return
        } catch {
            if gen == generation, !Task.isCancelled { problem = L("team.err.network") }
            return
        }
        if Self.shares(org) {      // an extra: without it the team's own calls still show
            if let s = try? await pages(org, range, owners, "shared") { byName = s.0; more = more || s.1 }
            else if !lead, gen == generation, !Task.isCancelled { problem = L("team.err.network"); return }
        }
        let shared = await events
        await names
        guard gen == generation, !Task.isCancelled else { return }
        let all = TeamBoard.merge(org: org, calls: calls, granted: byName, events: shared, me: me)
        if parts.count > 11 { parts = parts.filter { $0.key == whole } }
        parts[k] = Part(entries: all, partial: more, at: ProcessInfo.processInfo.systemUptime)
        show(all, partial: more)
        refreshPeople(org)
    }

    private func show(_ all: [TeamBoard.Entry], partial p: Bool) {
        granted.formUnion(all.filter(\.granted).compactMap(\.callID))
        entries = all; partial = p
    }

    private func refreshPeople(_ org: String) {
        let now = TeamBoard.people(listOrg == org ? list : [], entries, me: me)
        if now != people { people = now }
    }

    private struct Trouble: Error { let text: String }

    private func pages(_ org: String, _ r: DateInterval, _ owners: [String], _ scope: String) async throws -> ([TeamCalls.Item], Bool) {
        var f = TeamCalls.Filter(from: r.start, to: r.end)
        f.owners = owners; f.scope = scope
        var out: [TeamCalls.Item] = [], cursor: String?
        for _ in 0..<TeamBoard.maxPages {
            let (d, c) = try await PacenoteAccount.shared.api("GET", TeamCalls.listPath(org: org, filter: f, cursor: cursor))
            if scope == "shared", CallSharing.absent(c) || c == 400 || c == 403 || c == 422 { return ([], false) }     // the server does not have it
            guard c == 200, let p = TeamCalls.page(d) else {
                throw Trouble(text: c == 403 ? L("team.err.plan") : c == 429 ? L("team.err.slow") : L("team.err.server", ["text": PacenoteServer.problem(d, status: c)]))
            }
            out += p.items
            guard let n = p.next, !n.isEmpty else { return (out, false) }
            cursor = n
        }
        return (out, true)
    }

    /// The shared calendars. Without them (an older server, a refusal) the recorded calls still show.
    private func calendar(_ org: String, _ r: DateInterval) async -> [TeamCalendar.Shared] {
        func ask(_ i: DateInterval) async -> (Data, Int)? {
            try? await PacenoteAccount.shared.api("GET", TeamCalendar.teamPath(org: org, from: i.start, to: i.end))
        }
        guard var a = await ask(r) else { return [] }
        if a.1 == 400 || a.1 == 422, let near = TeamBoard.nearCalendar(r, now: ShotDemo.now), let b = await ask(near) { a = b }
        return a.1 == 200 ? TeamCalendar.shared(a.0, org: org) ?? [] : []
    }

    private func loadPeople(_ org: String, _ gen: Int) async {
        guard listOrg != org, let r = try? await PacenoteAccount.shared.api("GET", TeamCalls.peoplePath(org: org)), r.1 == 200,
              let p = TeamCalls.people(r.0), gen == generation else { return }
        list = p.people; listOrg = org
    }

    // MARK: colours

    /// The colour a project has on my own day, by its name; a project I do not have gets one for this session only.
    func colour(_ project: String) -> Int? {
        guard !project.isEmpty else { return nil }
        let k = ProjectRegistryStore.shared.registry.projects.first { $0.name == project }.map { "project:" + $0.slug } ?? "name:" + project
        if let s = DayModel.shared.colours.slot(k) { return s }
        var c = colours ?? DayModel.shared.colours
        c.assign([k]); colours = c
        return c.slot(k)
    }

    // MARK: open

    func open(_ e: TeamBoard.Entry) {
        guard let id = e.callID else { return }
        AnalyticsTracker.shared.action("open_team_call", scr: "team_calls", o: e.orgID)
        RemoteOpen.remember(call: id, project: e.projectID)
        HomeNav.shared.open(.teamCall(e.orgID, id, "summary"))
    }

    /// The pictures only.
    func shotState(people p: [TeamBoard.Person], entries e: [TeamBoard.Entry]) {
        guard ShotDemo.active else { return }
        demo = true; people = p; show(e, partial: false); picked = []; problem = nil; loading = false
        day = Calendar.current.startOfDay(for: ShotDemo.now)
    }
    func shotEnd() { demo = false; clear() }
}
