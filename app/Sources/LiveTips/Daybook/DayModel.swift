// The Day screen (style Daybook): what a day holds. The rules (which days, columns, which call to open, which recording
// belongs to which call) are DayPlan in LiveTipsCore, checked by CoreChecks; this file gathers the data of the app for them.
// Up next, reminders and the team's calendar keep reading CalendarService.events; the week shown here is read apart.

import AppKit
import SwiftUI
import LiveTipsCore

/// One call of a day: a calendar event, a planned call, a recording, or several of them for the same call.
struct DayRow: Identifiable {
    var slot: DayPlan.Slot
    var title: String
    var event: CalendarService.CalEvent?
    var model: StartCallModel?
    var record: CallHistory.Record?
    var live = false
    /// The project ("project:<slug>", "workspace:<name>" or "name:<name>") the colour belongs to; nil = no project, grey.
    var project: String?
    var projectName = ""
    var id: String { slot.id }
    /// What Home's own functions (state, actions, menus) take.
    var ahead: Ahead { Ahead(id: slot.id, event: event, model: model, start: slot.start) }
    @MainActor var people: [String] { event?.attendees ?? model?.participants ?? [] }
}

@MainActor
final class DayModel: ObservableObject {
    static let shared = DayModel()

    /// The day on screen; nil = today, so the screen moves to the new day at midnight by itself.
    @Published private(set) var picked: Date?
    /// The call the PM clicked; nil = the one DayPlan.opening gives.
    @Published var selected: String?
    /// Which call the PM joins where several are at the same time.
    @Published private(set) var choices = DayPlan.Choices()
    @Published private(set) var colours = ProjectColours()
    @Published private(set) var events: [CalendarService.CalEvent] = []

    private var google: (week: Date, at: Date, events: [CalendarService.CalEvent])?
    private var googleBusy = false
    private var week: Date?
    private var readAt = Date.distantPast

    private static var choicesURL: URL { AppPaths.support.appendingPathComponent("day-choices.json") }
    private static var coloursURL: URL { AppPaths.support.appendingPathComponent("project-colours.json") }

    private init() {
        if let d = try? Data(contentsOf: Self.choicesURL), let c = try? JSONDecoder().decode(DayPlan.Choices.self, from: d) { choices = c }
        if let d = try? Data(contentsOf: Self.coloursURL), let c = try? JSONDecoder().decode(ProjectColours.self, from: d) { colours = c }
        choices.prune(now: Date())
        foldColours()
    }

    private func save<T: Encodable>(_ v: T, to url: URL) {
        let enc = JSONEncoder(); enc.outputFormatting = [.prettyPrinted, .sortedKeys]
        guard let d = try? enc.encode(v) else { return }
        BackgroundIO.saveQueue.async { try? d.write(to: url, options: .atomic) }
    }

    // MARK: the day

    var day: Date { picked ?? Calendar.current.startOfDay(for: ShotDemo.now) }

    func open(_ d: Date) {
        let s = Calendar.current.startOfDay(for: d)
        picked = ShotDemo.isToday(s) ? nil : s
        selected = nil
        load(force: true)
    }
    /// Opens the day of a call with the call on it (a call that is not saved yet has no row and changes nothing else).
    func reveal(_ m: StartCallModel) {
        if !Calendar.current.isDate(m.callDate, inSameDayAs: day) { open(m.callDate) }
        selected = events.first { $0.has(m.calEventID) }?.id ?? m.id.uuidString
    }
    func today() { open(ShotDemo.now) }
    func move(weeks: Int) { open(Calendar.current.date(byAdding: .day, value: 7 * weeks, to: day) ?? day) }

    /// Monday to Monday around the open day.
    private var span: DateInterval {
        let cal = Calendar.current
        let back = (cal.component(.weekday, from: day) + 5) % 7
        let from = cal.date(byAdding: .day, value: -back, to: cal.startOfDay(for: day)) ?? day
        return DateInterval(start: from, end: cal.date(byAdding: .day, value: 7, to: from) ?? from.addingTimeInterval(7 * 86400))
    }

    /// Reads the week: the Mac's calendars at once, the connected Google accounts in the background (at most every
    /// 5 minutes for one week, or right after Refresh).
    func load(force: Bool = false) {
        let s = span, cal = CalendarService.shared
        if !force && week == s.start && Date().timeIntervalSince(readAt) < 60 { return }
        week = s.start; readAt = Date()
        rebuild(s)
        guard !cal.isDemo, GoogleService.shared.connected, !googleBusy else { return }
        if let g = google, g.week == s.start, Date().timeIntervalSince(g.at) < 300, (cal.lastSync ?? .distantPast) <= g.at { return }
        googleBusy = true
        Task { @MainActor in
            let got = await GoogleService.shared.fetchChecked(from: s.start, to: s.end)
            googleBusy = false
            let kept = google.flatMap { $0.week == s.start ? $0.events : nil } ?? []
            google = (s.start, Date(), got.complete ? got.events : got.events + kept.filter { k in !got.events.contains { $0.id == k.id } })
            if span.start == s.start { rebuild(s) } else { load(force: true) }     // the PM moved on while it was read
        }
    }

    private func rebuild(_ s: DateInterval) {
        let cal = CalendarService.shared
        let g = google.flatMap { $0.week == s.start ? $0.events : nil } ?? []
        var rows = CalendarService.dedup(CalendarService.merge(ek: cal.window(from: s.start, to: s.end), google: g))
        // what Up next already knows is on the day at once, before Google answers
        rows += cal.events.filter { e in e.start < s.end && e.end > s.start && !rows.contains { $0.has(e.id) || e.has($0.id) } }
        rows.sort { $0.start < $1.start }
        if rows.map(\.id) != events.map(\.id) || zip(rows, events).contains(where: { $0.title != $1.title || $0.end != $1.end || $0.attendees != $1.attendees || $0.link != $1.link }) {
            events = rows
        }
    }

    // MARK: rows

    /// Every call of the shown week, one row per call.
    func rows(live: Bool, liveInfo: HomeView.LiveInfo?) -> [DayRow] {
        let s = span, cal = CalendarService.shared, now = ShotDemo.now, ce = CallEngine.shared
        var out: [DayRow] = []
        var used = Set<ObjectIdentifier>()
        let items = UpNext.shared.items
        let liveKey = live ? EditLog.seriesKey(liveInfo?.title ?? "") : ""
        var liveShown = false
        for e in events where !cal.isHidden(e) && e.start < s.end && e.start >= s.start {
            let m = items.first { e.has($0.calEventID) }
            if let m { used.insert(ObjectIdentifier(m)) }
            var r = DayRow(slot: .init(id: e.id, start: e.start, end: max(e.end, e.start.addingTimeInterval(60))), title: m?.effectiveTitle ?? e.title, event: e, model: m)
            // the same test as Up next: the call being recorded is its event, or one with its title that has begun
            if live, !liveShown, e.has(ce.liveEventID) || (ce.liveEventID == nil && !liveKey.isEmpty && EditLog.seriesKey(e.title) == liveKey
                && e.start <= now.addingTimeInterval(15 * 60) && e.end > now.addingTimeInterval(-2 * 3600)) { r.live = true; liveShown = true }
            out.append(r)
        }
        for m in items where !used.contains(ObjectIdentifier(m)) && m.callDate >= s.start && m.callDate < s.end {
            let isLive = live && !liveShown && UpNext.shared.isLive(m, callLive: true)
            if isLive { liveShown = true }
            let end = m.callEnd.flatMap { $0 > m.callDate ? $0 : nil } ?? m.callDate.addingTimeInterval(1800)
            out.append(DayRow(slot: .init(id: m.id.uuidString, start: m.callDate, end: end), title: m.effectiveTitle, model: m, live: isLive))
        }
        if live, !liveShown, let li = liveInfo {
            let from = li.since ?? now
            if from >= s.start && from < s.end {
                out.append(DayRow(slot: .init(id: "live", start: from, end: max(now, from.addingTimeInterval(1800))), title: li.title, live: true))
            }
        }
        // recordings of the week; one without a call here is a row of its own
        let recs = CallHistory.shared.existingRecords.filter { $0.start >= s.start && $0.start < s.end }
        let named = out.filter { !$0.live }.map { (slot: $0.slot, title: StartCallModel.slugify($0.title)) }
        let match = DayPlan.recordings(recs.map { .init(file: $0.file, title: StartCallModel.slugify($0.title), start: $0.start) }, of: named)
        let byFile = Dictionary(recs.map { ($0.file, $0) }, uniquingKeysWith: { a, _ in a })
        for i in out.indices { out[i].record = match[out[i].id].flatMap { byFile[$0] } }
        let taken = Set(match.values)
        let liveFile = live ? LiveStatusStore.shared.status.file : nil
        for r in recs where !taken.contains(r.file) && r.file != liveFile {
            let end = r.end ?? r.start.addingTimeInterval(max(1, r.minutes ?? 30) * 60)
            out.append(DayRow(slot: .init(id: r.file, start: r.start, end: max(end, r.start.addingTimeInterval(60))), title: r.title, record: r))
        }
        let reg = ProjectRegistryStore.shared.registry
        for i in out.indices { (out[i].project, out[i].projectName) = Self.project(of: out[i], reg) }
        return out.sorted { ($0.slot.start, $0.slot.end, $0.id) < ($1.slot.start, $1.slot.end, $1.id) }
    }

    /// The project a recording was filed under, as the key its colour belongs to; nil = no project.
    static func projectKey(_ r: CallHistory.Record) -> String? { colourKey(r.project) }

    private static var registryNames: (projects: [(slug: String, name: String)], workspaces: [String]) {
        let reg = ProjectRegistryStore.shared.registry
        return (reg.projects.map { ($0.slug, $0.name) }, reg.workspaces.map(\.name))
    }

    /// PB-373: the one key a project's colour belongs to, whatever a call or a task holds: the project's name or its slug
    /// (case, spaces and dashes do not matter). The same function serves DayTasks, DayStats and DayTeamStore.
    static func colourKey(_ nameOrSlug: String) -> String? {
        let r = registryNames
        return ProjectColours.key(nameOrSlug, projects: r.projects, workspaces: r.workspaces)
    }

    /// The same for a key of ProjectKey (what the statistics group by).
    static func colourKey(ofStatsKey k: String) -> String? { ProjectColours.key(ofProjectKey: k) }

    /// An old file keeps its colours, with one key per project and no second blue or second green (PB-373).
    /// Safe to repeat: a key the registry does not know yet stays as it is.
    private func foldColours() {
        let r = Self.registryNames
        var c = colours
        if c.fold(canonical: { ProjectColours.canonical($0, projects: r.projects, workspaces: r.workspaces) }) {
            colours = c; save(c, to: Self.coloursURL)
        }
    }

    /// The PM's colour for a project (nil = Automatic). Shown at once everywhere: every screen reads `colours`.
    func setColour(_ key: String, to slot: Int?) {
        var c = colours
        c.set(key, to: slot)
        guard c != colours else { return }
        colours = c; save(c, to: Self.coloursURL)
    }

    /// The project of a call: what was recorded, what the PM set, the last call of the series, a project named in the
    /// title, the project last used with this calendar. The same order as a new call's setup (StartCallModel.applyEvent).
    private static func project(of r: DayRow, _ reg: ProjectRegistry) -> (String?, String) {
        func known(_ target: String?) -> (String?, String)? {
            guard let t = target, !t.isEmpty else { return nil }
            if let p = reg.projects.first(where: { "project:" + $0.slug == t }) { return (t, p.name) }
            if let w = reg.workspaces.first(where: { "workspace:" + $0.name == t }) { return (t, w.name) }
            return nil
        }
        if let rec = r.record, let k = projectKey(rec) { return (k, rec.project) }
        if let k = known(r.model?.target) { return k }
        guard let e = r.event else { return (nil, "") }
        if let k = known(SeriesMemory.shared.lookup(seriesKey: e.seriesKey, title: e.title)?.target) { return k }
        let t = (e.title + " " + e.calendar).lowercased()
        if let p = reg.projects.filter({ $0.status != "archived" }).first(where: { t.contains($0.name.lowercased()) || t.contains($0.slug.lowercased()) }) {
            return ("project:" + p.slug, p.name)
        }
        return known(SeriesMemory.shared.projectFor(calendarKey: e.account + "|" + e.calendar)) ?? (nil, "")
    }

    // MARK: choices and colours

    /// The PM said which of the calls at the same time they join (also Swap).
    func join(_ r: DayRow, among rows: [DayRow]) {
        choices.join(r.slot, among: rows.map(\.slot))
        selected = r.id
        save(choices, to: Self.choicesURL)
    }

    /// Gives new projects a colour; called when the rows change, never while a body is drawn.
    func colour(_ projects: [String]) {
        foldColours()
        var c = colours
        if c.assign(projects) { colours = c; save(c, to: Self.coloursURL) }
    }
}
