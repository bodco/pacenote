import AppKit
import LiveTipsCore
import PacenoteCallsCore

/// 2026-10-27 (owner): a regular meeting remembers how it was set up last time (project, audience, type,
/// languages, the "What matters on this call" text that drives the preparation, folders, role, model), so the
/// PM only corrects it. Keyed by the calendar series (recurring events) and by the call title.
@MainActor
final class SeriesMemory {
    static let shared = SeriesMemory()

    struct Entry: Codable {
        var title: String; var target: String; var audience: String; var callType: String; var language: String
        var context: String; var folders: [String]; var useProjectFolder: Bool; var hiringRole: String
        var tipModel: String; var publicCall: Bool; var savedAt: Date
        var languageKept: Bool?     // PB-266: saved with the new language rules; older entries have none
    }

    private var map: [String: Entry] = [:]
    private var path: URL { AppPaths.support.appendingPathComponent("series.json") }

    private init() {
        let dec = JSONDecoder(); dec.dateDecodingStrategy = .iso8601
        if let d = try? Data(contentsOf: path), let m = try? dec.decode([String: Entry].self, from: d) { map = m }
    }

    static func titleKey(_ title: String) -> String { "title:" + StartCallModel.slugify(title) }

    func keys(for m: StartCallModel) -> [String] {
        var k: [String] = []
        if let s = m.seriesKey, !s.isEmpty { k.append(s) }
        let t = Self.titleKey(m.effectiveTitle)
        if !k.contains(t) { k.append(t) }
        return k
    }

    /// Called when a call starts: these are the settings that were actually used.
    func remember(_ m: StartCallModel) {
        let e = Entry(title: m.effectiveTitle, target: m.target, audience: m.audience, callType: m.callType, language: m.language,
                      context: m.context, folders: m.folders, useProjectFolder: m.useProjectFolder, hiringRole: m.hiringRole,
                      tipModel: m.tipModel, publicCall: m.publicCall, savedAt: Date(), languageKept: true)
        for k in keys(for: m) { map[k] = e }
        // The calendar remembers its project too: a new meeting in the same calendar starts with it (2026-10-28).
        if let ck = m.calendarKey, !m.target.isEmpty { map["calendar:" + ck] = e }
        if map.count > 400 {       // keep the newest
            map = Dictionary(uniqueKeysWithValues: map.sorted { $0.value.savedAt > $1.value.savedAt }.prefix(400).map { ($0.key, $0.value) })
        }
        persist()
    }

    var count: Int { Set(map.values.map { $0.title.lowercased() }).count }

    func forgetAll() {
        map = [:]
        let url = path
        BackgroundIO.saveQueue.async { try? FileManager.default.removeItem(at: url) }
    }

    /// PB-164 (fix round 8): encoded here, written on the ordered save queue (a call start, a project change, Forget all
    /// land in the order they were made).
    private func persist() {
        let enc = JSONEncoder(); enc.dateEncodingStrategy = .iso8601; enc.outputFormatting = [.prettyPrinted, .sortedKeys]
        guard let d = try? enc.encode(map) else { return }
        let url = path
        BackgroundIO.saveQueue.async { try? d.write(to: url, options: .atomic) }
    }

    /// The project of the last call that came from this calendar.
    func projectFor(calendarKey: String) -> String? { map["calendar:" + calendarKey]?.target }

    /// 0.10.1 (A2): the remembered setup of a title (and of its calendar series) points at another project.
    func setTarget(forTitleKey key: String, _ target: String) {
        guard let e = map[key] else { return }
        for (k, v) in map where k == key || (!k.hasPrefix("title:") && !k.hasPrefix("calendar:") && v.title == e.title && v.savedAt == e.savedAt) {
            map[k]?.target = target
        }
        persist()
    }

    func lookup(seriesKey: String?, title: String) -> Entry? {
        if let s = seriesKey, let e = map[s] { return e }
        if let e = map[Self.titleKey(title)] { return e }
        // PB-109: a series the PM put together carries the last settings of its newest call with a remembered setup
        // (only when one project has a series with this title: never another project's settings)
        let store = CallSeriesStore.shared
        let mans = store.book.series.filter { $0.titles.contains(CallSeriesBook.titleKey(title)) }
        guard mans.count == 1 else { return nil }
        let reg = ProjectRegistryStore.shared.registry, p = mans[0].project
        let targets = Set(reg.projects.filter { $0.name == p }.map { "project:" + $0.slug } + reg.workspaces.filter { $0.name == p }.map { "workspace:" + $0.name })
        for r in store.earlier(title: title, projects: [p]) {
            if let e = map[Self.titleKey(r.title)], targets.contains(e.target) { return e }       // only this project's settings
        }
        return nil
    }
}

extension StartCallModel {
    /// The settings of the last call of this series, applied over the current ones.
    func apply(_ e: SeriesMemory.Entry) {
        if !e.target.isEmpty, registry.projects.contains(where: { "project:" + $0.slug == e.target }) || registry.workspaces.contains(where: { "workspace:" + $0.name == e.target }) {
            target = e.target
        }
        // PB-266: a language switch in the tips window after the series' last call started wins over its start language;
        // an older entry's "en" of a project with an English client was the old default, not a pick
        let r = rememberedLanguage
        let base = CallLanguageDefaults.seriesLanguage(e.language, marked: e.languageKept ?? false,
                                                       settings: AppConfigStore.shared.config.callLanguage,
                                                       englishClient: project?.clientLanguage.lowercased().hasPrefix("english") ?? false)
        audience = e.audience; callType = e.callType; languageTouched = true
        language = CallLanguageDefaults.newer(base, setAt: e.savedAt, remembered: r?.value, rememberedAt: r?.at)
        languageAt = e.savedAt
        context = e.context; folders = e.folders
        let candidateFolders = e.folders
        if !candidateFolders.isEmpty {
            BackgroundIO.workQueue.async { [weak self] in
                let existing = candidateFolders.filter { FileManager.default.fileExists(atPath: $0) }
                guard existing.count != candidateFolders.count else { return }
                DispatchQueue.main.async {
                    MainActor.assumeIsolated {
                        guard let self, self.folders == candidateFolders else { return }
                        self.folders = existing
                    }
                }
            }
        }
        useProjectFolder = e.useProjectFolder; hiringRole = e.hiringRole; tipModel = e.tipModel; publicCall = e.publicCall
        let f = DateFormatter(); f.dateFormat = "d MMM"
        appliedFrom = L("call.appliedLast", ["title": e.title, "date": f.string(from: e.savedAt)])
        carryNotRaised(title: e.title)
    }

    /// Pacenote 0.8 (rules/agenda.yaml > wrapup): agenda items not raised on the last call of this series go into
    /// "What matters" as one line, so the next preparation and the tips pick them up. Same project only.
    func carryNotRaised(title: String) {
        let names = Set([project?.name, project?.slug, workspace?.name, root.map { ($0 as NSString).lastPathComponent }].compactMap { $0 })
        // PB-109: the last call of the series (a series the PM put together too; a call taken out is not its last call)
        let store = CallSeriesStore.shared
        let manual = names.contains { store.book.manual(title: effectiveTitle, project: $0) != nil }
        guard !names.isEmpty, let last = store.earlier(title: manual ? effectiveTitle : title, projects: names, before: ShotDemo.now).first else { return }
        let lastFile = last.file
        BackgroundIO.workQueue.async { [weak self] in
            let left = Self.notRaised(transcript: lastFile)
            guard !left.isEmpty else { return }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self else { return }
                    let line = L("call.notRaisedLast", ["items": left.joined(separator: "; ")])
                    if self.context.contains(line) { return }
                    let prefix = L("call.notRaisedLast", ["items": ""])
                    let kept = self.context.split(separator: "\n", omittingEmptySubsequences: false).filter { !$0.hasPrefix(prefix) }.joined(separator: "\n")
                    self.context = (kept.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "" : kept.trimmingCharacters(in: .newlines) + "\n") + line
                }
            }
        }
    }

    /// The items of the last agenda strip of a call that were never raised (state todo).
    nonisolated static func notRaised(transcript file: String) -> [String] {
        agenda(transcript: file).filter { $0.state == "todo" }.map { $0.text }
    }

    /// The last agenda strip of a call: each item and its state (todo, now, done).
    nonisolated static func agenda(transcript file: String) -> [(text: String, state: String)] {
        let stem = file.hasSuffix(".md") ? String(file.dropLast(3)) : file
        for p in [CallLayout.sidecar(file, ".tips.jsonl"), CallLayout.sidecar(stem, ".tips.jsonl")] {
            guard let s = try? String(contentsOfFile: p, encoding: .utf8) else { continue }
            for ln in s.split(separator: "\n").reversed() where ln.contains("\"agenda\"") {
                guard let o = (try? JSONSerialization.jsonObject(with: Data(ln.utf8))) as? [String: Any], (o["kind"] as? String) == "agenda",
                      let items = o["items"] as? [Any] else { continue }
                return items.compactMap { x -> (text: String, state: String)? in
                    guard let d = x as? [String: Any], let t = d["text"] as? String, !t.isEmpty else { return nil }
                    let st = (d["state"] as? String) ?? ((d["done"] as? Bool) == true ? "done" : (d["cur"] as? Bool) == true ? "now" : "todo")
                    return (text: t, state: st)
                }
            }
        }
        return []
    }

    /// A calendar event: its title, time and people; the project and the rest from the last call of the series
    /// or, the first time, a project whose name is in the title.
    func applyEvent(_ ev: CalendarService.CalEvent, scanDisk: Bool = true) {
        calEventID = ev.id
        seriesKey = ev.seriesKey
        calendarKey = ev.account + "|" + ev.calendar
        title = ev.title
        callDate = ev.start
        callEnd = ev.end
        if let e = SeriesMemory.shared.lookup(seriesKey: ev.seriesKey, title: ev.title) {
            apply(e)
        } else {
            appliedFrom = nil
            let t = (ev.title + " " + ev.calendar).lowercased()
            if let p = registry.projects.filter({ $0.status != "archived" }).first(where: { t.contains($0.name.lowercased()) || t.contains($0.slug.lowercased()) }) {
                target = "project:" + p.slug
            } else if let t = SeriesMemory.shared.projectFor(calendarKey: ev.account + "|" + ev.calendar),
                      registry.projects.contains(where: { "project:" + $0.slug == t }) || registry.workspaces.contains(where: { "workspace:" + $0.name == t }) {
                target = t           // the project last used with this calendar
                appliedFrom = L("call.appliedCal", ["cal": ev.calendar])
            } else {
                target = ""          // owner: never the last used project by default; Start and Prepare ask
            }
            applyProjectDefaults()
        }
        setParticipants(ev.attendees)
        if scanDisk {
            scanPrep()
            adoptExistingPrepAsync()
        }
    }

    /// Background-safe occurrence check for a prep base path.
    nonisolated static func prepFitsOnDisk(base: String, effectiveTitle: String, callDate: Date,
                                           calEventID: String?, seriesKey: String?,
                                           heldRecords: [CallHistory.Record],
                                           upcomingEvents: [CalendarService.CalEvent]) -> Bool {
        let n = (base as NSString).lastPathComponent
        let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd-HHmm"; f.locale = Locale(identifier: "en_US_POSIX")
        guard n.hasPrefix("prep-"), n.count > 20, let pd = f.date(from: String(n.dropFirst(5).prefix(15))) else { return true }
        switch CallBriefFreshness.occurrence(prepDate: pd, callDate: callDate) {
        case .fits: return true
        case .later: return false
        case .earlier: break
        }
        let key = EditLog.seriesKey(effectiveTitle)
        let made = (try? FileManager.default.attributesOfItem(atPath: CallLayout.sidecar(base, ".brief.md")))?[.modificationDate] as? Date
        if CallBriefFreshness.belongsToHeld(prepDate: pd, made: made, held: heldRecords.filter { EditLog.seriesKey($0.title) == key }
                                        .map { (start: $0.start, end: $0.end ?? $0.start.addingTimeInterval(($0.minutes ?? 120) * 60)) },
                                  before: callDate) { return false }
        let earlier = upcomingEvents.contains { e in
            e.id != calEventID && e.start < callDate.addingTimeInterval(-3600)
                && ((seriesKey != nil && e.seriesKey == seriesKey) || EditLog.seriesKey(e.title) == key)
        }
        return !earlier
    }

    /// Background-safe search for an existing fresh preparation matching this call.
    nonisolated static func findExistingPrepOnDisk(currentBase: String?, root: String, effectiveTitle: String,
                                                   callDate: Date, calEventID: String?, seriesKey: String?,
                                                   heldRecords: [CallHistory.Record],
                                                   upcomingEvents: [CalendarService.CalEvent], now: Date = ShotDemo.now) -> String? {
        let fm = FileManager.default
        if let b = currentBase, fm.fileExists(atPath: CallLayout.sidecar(b, ".brief.md")) { return b }
        let live = (root as NSString).appendingPathComponent("live")
        let slug = Self.slugify(effectiveTitle)
        let key = EditLog.seriesKey(effectiveTitle)
        let lastHeld = heldRecords.filter { EditLog.seriesKey($0.title) == key && $0.start < now }.map(\.start).max()
        var best: (String, Date)?
        for p in CallLayout.prepFiles(live: live, suffix: "-" + slug + ".brief.md") {
            let attrs = try? fm.attributesOfItem(atPath: p)
            guard let made = (attrs?[.creationDate] as? Date) ?? (attrs?[.modificationDate] as? Date) else { continue }
            guard CallBriefFreshness.isCurrent(made: made, lastHeld: lastHeld, now: now) else { continue }
            let base = String(p.dropLast(".brief.md".count))
            guard prepFitsOnDisk(base: base, effectiveTitle: effectiveTitle, callDate: callDate,
                                 calEventID: calEventID, seriesKey: seriesKey,
                                 heldRecords: heldRecords, upcomingEvents: upcomingEvents) else { continue }
            if best == nil || made > best!.1 { best = (base, made) }
        }
        return best?.0
    }

    func prepFits(_ base: String) -> Bool {
        Self.prepFitsOnDisk(base: base, effectiveTitle: effectiveTitle, callDate: callDate,
                            calEventID: calEventID, seriesKey: seriesKey,
                            heldRecords: CallHistory.shared.records, upcomingEvents: CalendarService.shared.upcoming())
    }

    func adoptExistingPrepAsync() {
        guard let root = root else { return }
        let currentBase = prepBase
        let title = effectiveTitle
        let date = callDate
        let evID = calEventID
        let sKey = seriesKey
        let held = CallHistory.shared.records
        let upcoming = CalendarService.shared.upcoming()
        BackgroundIO.workQueue.async { [weak self] in
            guard let found = Self.findExistingPrepOnDisk(currentBase: currentBase, root: root, effectiveTitle: title,
                                                          callDate: date, calEventID: evID, seriesKey: sKey,
                                                          heldRecords: held, upcomingEvents: upcoming) else { return }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self else { return }
                    LiveStatusStore.shared.markBriefExists(found, exists: true)
                    if self.prepBase == nil {
                        self.prepBase = found
                        self.prepFailed = false
                    }
                }
            }
        }
    }

    @discardableResult
    func adoptExistingPrep() -> Bool {
        if let b = prepBase, LiveStatusStore.shared.briefExists[b] == true { return true }
        guard let root = root else { return false }
        guard let found = Self.findExistingPrepOnDisk(currentBase: prepBase, root: root, effectiveTitle: effectiveTitle,
                                                      callDate: callDate, calEventID: calEventID, seriesKey: seriesKey,
                                                      heldRecords: CallHistory.shared.records, upcomingEvents: CalendarService.shared.upcoming()) else { return false }
        prepBase = found
        prepFailed = false
        LiveStatusStore.shared.markBriefExists(found, exists: true)
        return true
    }

    /// PB-164 (fix round 8): what a call start needs from the files of the project (the preparation to use, the people
    /// of earlier calls), looked up off the main thread from values taken on it.
    struct StartLookup: @unchecked Sendable {
        let chosenPrep: String?
        let prepBase: String?
        let briefKnown: Bool
        let root: String?
        let title: String
        let date: Date
        let eventID: String?
        let seriesKey: String?
        let held: [CallHistory.Record]
        let upcoming: [CalendarService.CalEvent]
        let people: PeopleLookup
        let folders: [String]        // review round 10: sorted into folders and files here, off the main thread
        let matchedPrep: String?     // the planned preparation's file when it matches this call (PrepDocWindow.path)
    }
    struct StartFound: @unchecked Sendable {
        let prepBase: String?        // a preparation found on disk for this call (adoptExistingPrep)
        let briefName: String?       // the brief to use by name (chosenPrep)
        let participants: [String]
        let folderDirs: Set<String>  // the added paths that are folders
        let prepFile: String?        // review round 10: the chosen preparation's file (chosenPrepPath), looked up here
        let briefPath: String?       // the brief PrepDocWindow.path finds, for crm_base
        let sheet: MeetingSheet?     // PB-314: the call's own saved sheet, for the names added to it by hand
    }

    var startLookup: StartLookup {
        StartLookup(chosenPrep: chosenPrep, prepBase: prepBase,
                    briefKnown: prepBase.map { LiveStatusStore.shared.briefExists[$0] == true } ?? false,
                    root: root, title: effectiveTitle, date: callDate, eventID: calEventID, seriesKey: seriesKey,
                    held: CallHistory.shared.records, upcoming: CalendarService.shared.upcoming(), people: peopleLookup,
                    folders: folders, matchedPrep: prep.flatMap { $0.matches ? $0.file : nil })
    }

    /// The file side of the start's preparation choice (as launchChecked did it on the main thread before): a finished
    /// preparation of this call is adopted, and its brief is used by name when it exists.
    nonisolated static func lookUp(_ l: StartLookup) -> StartFound {
        var found: String?, brief: String?
        if l.chosenPrep == nil, let root = l.root {
            if !l.briefKnown {
                found = findExistingPrepOnDisk(currentBase: l.prepBase, root: root, effectiveTitle: l.title, callDate: l.date,
                                               calEventID: l.eventID, seriesKey: l.seriesKey, heldRecords: l.held, upcomingEvents: l.upcoming)
            }
            if let b = found ?? l.prepBase {
                let name = (b as NSString).lastPathComponent + ".brief.md"
                if CallLayout.prepPath(live: (root as NSString).appendingPathComponent("live"), name: name) != nil { brief = name }
            }
        }
        // what adopt(_:) leaves in the model: the found preparation and, with none chosen, the brief by name
        let base = found ?? l.prepBase, chosen = l.chosenPrep ?? brief
        let prepFile = chosen.flatMap { c in l.root.flatMap { CallLayout.prepPath(live: ($0 as NSString).appendingPathComponent("live"), name: c) } }
        let sheetPath = base.map { CallLayout.sidecar($0, ".sheet.json") }
        let sheet = sheetPath.flatMap { FileManager.default.fileExists(atPath: $0) ? (try? MeetingSheetIO.load($0)) : nil }
        return StartFound(prepBase: found, briefName: brief, participants: previousPeople(l.people),
                          folderDirs: Set(l.folders.filter { isDir($0) }), prepFile: prepFile,
                          briefPath: PrepDocWindow.briefPath(prepBase: base, chosenPath: prepFile, matchedFile: l.matchedPrep, root: l.root), sheet: sheet)
    }

    /// Back on the main thread: what `lookUp` found goes into the model, as adoptExistingPrep did.
    func adopt(_ f: StartFound) {
        guard chosenPrep == nil else { return }
        if let b = f.prepBase {
            prepBase = b
            prepFailed = false
            LiveStatusStore.shared.markBriefExists(b, exists: true)
        }
        if let n = f.briefName { chosenPrep = n }
    }

    /// Writes the calendar's people into the "Participants:" line (the speakers offered on the call).
    func setParticipants(_ names: [String]) {
        guard !names.isEmpty else { return }
        let header = StartCallModel.uiLang == "uk" ? "Учасники:" : "Participants:"
        var lines = context.components(separatedBy: "\n")
        // Merge (2026-10-28): the names already there (a regular meeting's last setup) stay; the calendar adds the rest.
        // PB-319: one person under two spellings ("M. Carter", "M Carter"; "Emily R.", "Emily Ross") is written once
        let all = PeopleSides.merge(participants + names)
        let line = header + " " + all.joined(separator: ", ")
        if let i = lines.firstIndex(where: { $0.trimmingCharacters(in: .whitespaces).range(of: "^(учасники|participants|attendees)\\s*:", options: [.regularExpression, .caseInsensitive]) != nil }) {
            lines[i] = line
        } else {
            lines.insert(line, at: min(1, lines.count))
        }
        context = lines.joined(separator: "\n")
    }

    /// 2026-10-28 (owner): a regular meeting offers the speakers named on its last 3 calls (their speakers.json),
    /// next to the participants typed or taken from the calendar, so the voice library's names are offered again.
    /// PB-164 (fix round 8): what `previousPeople` needs from the main thread, as values.
    struct PeopleLookup: @unchecked Sendable {
        let typed: [String]
        let seriesFiles: [String]       // PB-109: the last 3 calls of a series the PM put together (any title)
        let root: String?
        let want: String
        let skip: Set<String>
        let me: Set<String>
    }

    var peopleLookup: PeopleLookup {
        let names = Set([project?.name, workspace?.name].compactMap { $0 })
        var series: [String] = []
        if names.contains(where: { CallSeriesStore.shared.book.manual(title: effectiveTitle, project: $0) != nil }) {
            series = CallSeriesStore.shared.earlier(title: effectiveTitle, projects: names, before: ShotDemo.now).prefix(3).map(\.file)
        }
        // PB-109: a call taken out of the series (or picked into another one) does not bring its people
        let projects = Set([project?.name, project?.slug, workspace?.name, root.map { ($0 as NSString).lastPathComponent }].compactMap { $0 })
        return PeopleLookup(typed: participants, seriesFiles: series, root: root,
                            want: Self.slugify(effectiveTitle).replacingOccurrences(of: "-", with: ""),
                            skip: root == nil ? [] : CallSeriesStore.shared.book.excluded(projects: projects),
                            me: Set(AppConfigStore.shared.config.nameAliases.map { $0.lowercased() }))
    }

    /// The participants plus the speakers of the series' last calls; reads speakers files, so never on the main thread.
    nonisolated static func previousPeople(_ l: PeopleLookup) -> [String] {
        var out = l.typed
        for file in l.seriesFiles {
            for f in CallSeriesStore.people(file, me: []) where !out.contains(where: { $0.caseInsensitiveCompare(f) == .orderedSame }) { out.append(f) }
        }
        guard let root = l.root else { return out }
        let live = (root as NSString).appendingPathComponent("live")
        let fm = FileManager.default
        let want = l.want, skip = l.skip
        var seen = 0
        for sp in CallLayout.files(live: live, includeWork: true).sorted(by: { ($0 as NSString).lastPathComponent > ($1 as NSString).lastPathComponent }) {
            let n = (sp as NSString).lastPathComponent
            guard n.hasSuffix(".speakers.json"), n.range(of: "^\\d{4}-\\d\\d-\\d\\d-\\d{4}-", options: .regularExpression) != nil else { continue }
            let core = String(n.dropFirst(16)).replacingOccurrences(of: ".app.speakers.json", with: "").replacingOccurrences(of: ".speakers.json", with: "").replacingOccurrences(of: "-", with: "")
            guard !want.isEmpty, core == want else { continue }
            if !skip.isEmpty, skip.contains(CommitmentRegister.callKey(String(n.dropLast(".speakers.json".count)))) { continue }
            guard let d = fm.contents(atPath: sp),
                  let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { continue }
            var found: [String] = ((o["roster"] as? [[String: Any]]) ?? []).compactMap { $0["name"] as? String }
            found += ((o["clusters"] as? [String: [String: Any]]) ?? [:]).values.compactMap { $0["name"] as? String }
            for f in found where !f.isEmpty && !out.contains(where: { $0.caseInsensitiveCompare(f) == .orderedSame }) { out.append(f) }
            seen += 1
            if seen == 3 { break }
        }
        return out.filter { !l.me.contains($0.lowercased()) }
    }

    /// Before typing everything again: a remembered call with the same title (no calendar needed).
    var rememberedForTitle: SeriesMemory.Entry? {
        guard appliedFrom == nil, !title.trimmingCharacters(in: .whitespaces).isEmpty else { return nil }
        return SeriesMemory.shared.lookup(seriesKey: seriesKey, title: title)
    }
}

/// 2026-10-27 (owner): the calls already held, for Home: transcript, Notion page, folder. Built from the
/// app's own records and from the transcripts found in the projects' live folders (the skill's too).
/// Removing a call from the list only hides it; no file is deleted.
@MainActor
final class CallHistory: ObservableObject {
    static let shared = CallHistory()

    struct Record: Codable, Identifiable {
        var id: String { file }
        var file: String
        var title: String
        var project: String
        var start: Date
        var end: Date?
        var lines: Int?
        var notionURL: String?
        // PB-6 T3: the page id and whether Pacenote created the page, from the wrapup_notion line (CallDelete.notionKind);
        // nil for a call written before (an older history.json decodes as before)
        var notionPageID: String?
        var notionCreated: Bool?
        var costUSD: Double?
        var hidden = false
        // PB-6 T6: deleted with its files ("Delete call…" with local files). The record stays hidden for good (it is the
        // ignore list of the disk scan, so a Put Back from the Trash does not bring the call back, owner decision D1);
        // nil for every other record (an older history.json decodes as before)
        var deleted: Bool?
        var minutes: Double?       // from the first to the last line of the transcript
        var prepared: Bool?        // a preparation (<stem>.brief.md) was there
        var source: String?        // 0.8.6 (B): "file" or "link" for a transcribed recording, nil for a call
        // PB-130 (Continue call): the parts' recorded time without the gaps (the server's duration) and the continue count;
        // nil for a call never continued (an older history.json decodes as before)
        var recordedSeconds: Double?
        var resumed: Int?
        /// 0.34.2: the Pacenote account the call belongs to; nil when it is not known (an older history.json, signed out)
        var owner: String?
        /// The Google Meet code of the call's calendar event, for the Meet record days later; nil when there was none
        var meetCode: String?
    }

    @Published private(set) var records: [Record] = []
    /// Cached visible calls (up to 40 newest existing non-hidden records), updated from background scans with zero main-thread I/O.
    @Published private(set) var visible: [Record] = []
    /// All existing non-hidden records, newest first, updated from background scans with zero main-thread I/O.
    @Published private(set) var existingRecords: [Record] = []
    private var existingPaths = Set<String>()
    private var scanning = false
    private var scanAgain = false
    private var path: URL { AppPaths.support.appendingPathComponent("history.json") }

    private init() {
        let dec = JSONDecoder(); dec.dateDecodingStrategy = .iso8601
        if let d = try? Data(contentsOf: path), let r = try? dec.decode([Record].self, from: d) {
            records = r
            existingPaths = Set(r.map(\.file))
        }
        rebuildVisible()
        scan()
        // 0.34.2: another account signed in or out: Home lists that account's calls. Later, not now: the account reads
        // its session on its own, and this init must not wait for it.
        for n in [PacenoteAccount.sessionChanged, PacenoteAccount.orgsChanged] {
            NotificationCenter.default.addObserver(forName: n, object: nil, queue: .main) { _ in
                MainActor.assumeIsolated { CallHistory.shared.accountChanged() }
            }
        }
    }

    private var me = ""
    private func accountChanged() {
        let now = CallSyncService.myID
        guard now != me else { return }
        me = now
        rebuildVisible()
    }

    /// 0.34.2: whose call it is, once the sync knows.
    func setOwner(file: String, _ owner: String) {
        accountChanged()
        guard let r = records.first(where: { $0.file == file }), r.owner != owner else { return }
        update(file) { $0.owner = owner }
    }

    private func rebuildVisible() {
        let existing = records.filter { !$0.hidden && existingPaths.contains($0.file) }.sorted { $0.start > $1.start }
        existingRecords = existing
        visible = Array(existing.filter { CallOwner.listed(ownerID: $0.owner, me: me) }.prefix(40))
    }

    func hide(_ r: Record) {
        update(r.file) { $0.hidden = true }
        EvidenceService.shared.hiddenChanged(file: r.file)     // PB-52 G2 (S5): the state-only pass at once, also during a call
    }

    /// PB-6 T6: the record step of "Delete call…": hidden like "Hide here", and with `full` (the call's files are
    /// deleted) marked `deleted`. Every record of the key (the app's `.app.md` and the skill's `.md` of one call).
    /// Returns their transcript paths; the caller (CallDeletePacenote) sends the hide's state-only pass for each.
    func markDeleted(key: String, full: Bool) -> [String] {
        let files = records.map(\.file).filter { CallDeleteLocal.key($0) == key }
        for f in files { update(f) { $0.hidden = true; if full { $0.deleted = true } } }
        return files
    }

    /// A call that has just ended.
    func recordEnd(file: String, title: String, project: String, lines: Int, cost: Double?,
                   recordedSeconds: Double? = nil, resumed: Int? = nil, meetCode: String? = nil) {
        guard !file.isEmpty else { return }
        existingPaths.insert(file)
        let start = Self.startFromName(file) ?? Date()
        accountChanged()
        let owner = me.isEmpty ? nil : me          // 0.34.2: who is signed in when the call ends owns it
        if records.contains(where: { $0.file == file }) {
            update(file) {
                $0.title = title; $0.project = project; $0.lines = lines; $0.end = Date(); $0.costUSD = cost
                if let r = recordedSeconds { $0.recordedSeconds = r; $0.resumed = resumed }     // PB-130: a continued call
                if $0.owner == nil { $0.owner = owner }
                if let c = meetCode { $0.meetCode = c }
            }
        } else {
            records.append(Record(file: file, title: title, project: project, start: start, end: Date(), lines: lines, costUSD: cost,
                                  recordedSeconds: recordedSeconds, resumed: resumed, owner: owner, meetCode: meetCode))
            persist()
            rebuildVisible()
        }
        fillDetails()            // QA: Home's numbers count the call just ended
    }

    /// 2026-10-28 (owner): a call renamed during the call keeps the new name everywhere (Home, insights, history).
    /// The tips window writes the rename to <stem>.inbox.jsonl, so it survives a restart or an app update mid-call.
    nonisolated static func renamedTitle(_ file: String) -> String? {
        let stem = file.hasSuffix(".md") ? String(file.dropLast(3)) : file
        guard let s = try? String(contentsOfFile: CallLayout.sidecar(stem, ".inbox.jsonl"), encoding: .utf8) else { return nil }
        var t: String?
        for ln in s.split(separator: "\n") where ln.contains("\"title\"") {
            if let o = (try? JSONSerialization.jsonObject(with: Data(ln.utf8))) as? [String: Any],
               (o["key"] as? String) == "title", let v = (o["value"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines), !v.isEmpty { t = v }
        }
        return t
    }

    func rename(file: String, title: String) {
        if records.contains(where: { $0.file == file }) { update(file) { $0.title = title } }
        DriveRecordings.shared.renamed(file: file, title: title)       // 0.11.0 (B7b): the Drive copies take the new name
    }

    /// Renames found in the calls' inbox files (calls of the last 60 days).
    func applyRenames() {
        var changed = false
        let since = ShotDemo.now.addingTimeInterval(-60 * 86400)
        for i in records.indices where records[i].start > since {
            if let t = Self.renamedTitle(records[i].file), t != records[i].title {
                records[i].title = t; changed = true
                let f = records[i].file
                // Later, not now: this runs inside CallHistory's init (scan), and the Drive side reads CallHistory.shared.
                DispatchQueue.main.async { MainActor.assumeIsolated { DriveRecordings.shared.renamed(file: f, title: t) } }
            }
        }
        if changed { persist() }
    }

    /// PB-130: a continued part that ended in the orphan finish (no callEnded): the whole call's recorded time.
    func setRecorded(file: String, seconds: Double, resumed: Int) {
        if records.contains(where: { $0.file == file }) { update(file) { $0.recordedSeconds = seconds; $0.resumed = resumed } }
    }

    /// The call's Notion page. All three fields are written every time, so a new or cleared url never keeps an old
    /// page id or `created` (a stale true could archive a page that is not Pacenote's, PB-6).
    func setNotion(file: String, url: String, pageID: String? = nil, created: Bool? = nil) {
        if records.contains(where: { $0.file == file }) {
            update(file) {
                let keep = CallDelete.keepCreated(oldPageID: $0.notionPageID, oldCreated: $0.notionCreated, pageID: pageID, created: created)
                $0.notionURL = url; $0.notionPageID = pageID; $0.notionCreated = keep
            }
        }
    }

    /// PB-6 T7a: after the Notion place of "Delete call…" is deleted (or found in Notion's trash), every record of the
    /// key that links that page loses the link: url, page id and created together, so the call page shows no Notion
    /// line. The ids stay in the deleted-call ledger. A record that links another page keeps it.
    func clearNotion(key: String, pageID: String) {
        let page = CallDelete.notionID(pageID)
        let files = records.filter {
            CallDeleteLocal.key($0.file) == key && !page.isEmpty
                && (CallDelete.notionID($0.notionURL ?? "") == page || CallDelete.notionID($0.notionPageID ?? "") == page)
        }.map(\.file)
        for f in files { update(f) { $0.notionURL = nil; $0.notionPageID = nil; $0.notionCreated = nil } }
    }

    /// PB-6 T3: the page a wrapup_notion write reported (CallDelete.notionCapture).
    func setNotion(file: String, capture c: NotionPageCapture) {
        setNotion(file: file, url: c.url, pageID: c.pageID, created: c.created)
    }

    func addCost(file: String, _ usd: Double) {
        guard usd > 0, records.contains(where: { $0.file == file }) else { return }
        update(file) { $0.costUSD = ($0.costUSD ?? 0) + usd }
    }

    /// Length and preparation of each call, read once from its files (in the background).
    func fillDetails() {
        let todo = records.filter { $0.minutes == nil || $0.prepared == nil }.map(\.file)
        guard !todo.isEmpty else { return }
        DispatchQueue.global(qos: .utility).async {
            var found: [String: (Double, Bool)] = [:]
            for f in todo { found[f] = (Self.duration(of: f), Self.wasPrepared(f)) }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    for (f, v) in found { if let i = self.records.firstIndex(where: { $0.file == f }) { self.records[i].minutes = v.0; self.records[i].prepared = v.1 } }
                    self.persist()
                }
            }
        }
    }

    nonisolated static func duration(of file: String) -> Double {
        guard let text = try? String(contentsOfFile: file, encoding: .utf8) else { return 0 }
        let re = try? NSRegularExpression(pattern: "^\\[(\\d\\d):(\\d\\d):(\\d\\d)\\]", options: .anchorsMatchLines)
        let ns = text as NSString
        let ms = re?.matches(in: text, range: NSRange(location: 0, length: ns.length)) ?? []
        func secs(_ m: NSTextCheckingResult) -> Int {
            (1...3).map { Int(ns.substring(with: m.range(at: $0))) ?? 0 }.enumerated().reduce(0) { $0 + $1.element * [3600, 60, 1][$1.offset] }
        }
        guard let a = ms.first, let b = ms.last else { return 0 }
        var d = secs(b) - secs(a)
        if d < 0 { d += 86400 }
        return Double(d) / 60
    }

    nonisolated static func wasPrepared(_ file: String) -> Bool {
        let stem = file.hasSuffix(".md") ? String(file.dropLast(3)) : file
        return FileManager.default.fileExists(atPath: CallLayout.sidecar(stem, ".brief.md"))
    }

    func replace(at i: Int, with r: Record) {
        guard records.indices.contains(i) else { return }
        existingPaths.insert(r.file)
        records[i] = r
        records = records.enumerated().filter { $0.offset == i || $0.element.file != r.file }.map(\.element)
        persist()
        rebuildVisible()
    }

    private func update(_ file: String, _ change: (inout Record) -> Void) {
        guard let i = records.firstIndex(where: { $0.file == file }) else { return }
        change(&records[i])
        persist()
        rebuildVisible()
    }

    /// 0.26.2 (call folders, B6): a migration moved transcripts into call folders: the records follow (same metadata).
    func relocate(_ moves: [CallLayout.Move]) {
        let to = Dictionary(moves.map { ($0.from, $0.to) }, uniquingKeysWith: { a, _ in a })
        var movedIDs = Set<Int>()
        for i in records.indices {
            if let n = to[records[i].file] {
                existingPaths.remove(records[i].file)
                existingPaths.insert(n)
                records[i].file = n
                movedIDs.insert(i)
            }
        }
        guard !movedIDs.isEmpty else { return }
        // PB-122-int-I: a bare record the disk scan added for the new place before this move ran gives way to the moved
        // one (it keeps the Notion page, the cost and the hidden flag)
        let movedFiles = Set(movedIDs.map { records[$0].file })
        records = records.enumerated().filter { i, r in movedIDs.contains(i) || !movedFiles.contains(r.file) }.map(\.element)
        persist(); rebuildVisible()
    }

    private func persist() {
        if records.count > 600 { records = Array(records.sorted { $0.start > $1.start }.prefix(600)) }
        let enc = JSONEncoder(); enc.dateEncodingStrategy = .iso8601; enc.outputFormatting = [.prettyPrinted]
        // PB-164 (fix round 7): encoded on main, written in order on the save queue (flushed when the app quits)
        guard let d = try? enc.encode(records) else { return }
        let url = path
        BackgroundIO.saveQueue.async { try? d.write(to: url, options: .atomic) }
    }

    /// "2026-10-27-1657-weekly-sync.app.md" -> 27 Oct 2026 16:57.
    nonisolated static func startFromName(_ file: String) -> Date? {
        let n = (file as NSString).lastPathComponent
        guard let r = n.range(of: "^\\d{4}-\\d\\d-\\d\\d-\\d{4}", options: .regularExpression) else { return nil }
        let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd-HHmm"
        return f.date(from: String(n[r]))
    }

    /// PB-122-int-G (BUG F): a call of a project on the server (M2, M3) or one whose file lies under <support>/workspace/
    /// stays in the history after its files were wiped (the server confirmed them); opening it reads the call from the server.
    /// PB-328: the rule is CallHistoryPlaces.keepsWithoutFile (a workspace path is never dropped because of a mode).
    nonisolated static func keepsWithoutFile(_ r: Record, reg: ProjectRegistry, flagOn: Bool, workspaceRoot: String) -> Bool {
        CallHistoryPlaces.keepsWithoutFile(r.file, project: r.project,
                                           places: reg.projects.map { ($0.name, CallSync.mode(of: $0, flagOn: flagOn)) },
                                           workspaceRoot: workspaceRoot)
    }

    /// PB-122-int-I (BUG M): the moves that bring the records' paths to where the project's files are now (off the main thread).
    nonisolated static func placeMoves(records: [Record], reg: ProjectRegistry) -> [CallLayout.Move] {
        let flagOn = SX3Flag.on(AppConfig.load(from: AppPaths.config))
        let fm = FileManager.default
        return CallHistoryPlaces.moves(files: records.map(\.file), places: CallHistoryPlaces.places(reg.projects, flagOn: flagOn),
                                       workspaceRoot: WorkspaceService.root(support: AppPaths.support.path),
                                       exists: { fm.fileExists(atPath: $0) })
    }

    private nonisolated static func scanDisk(records snapshot: [Record], reg: ProjectRegistry) -> (added: [Record], existing: Set<String>, renames: [(file: String, title: String)], kept: Int) {
        var roots: [(String, String)] = reg.projects.filter { $0.status != "archived" }.map { ($0.root, $0.name) }
        roots += reg.workspaces.map { ($0.root, $0.name) }
        let fm = FileManager.default
        var known = Set(snapshot.map(\.file))
        var existing = Set<String>()
        let flagOn = SX3Flag.on(AppConfig.load(from: AppPaths.config))
        let workspaceRoot = WorkspaceService.root(support: AppPaths.support.path)
        var kept = 0         // PB-328: calls listed from their server copy (the worker wiped the files here)
        for r in snapshot {
            if fm.fileExists(atPath: r.file) { existing.insert(r.file) }
            else if keepsWithoutFile(r, reg: reg, flagOn: flagOn, workspaceRoot: workspaceRoot) {
                existing.insert(r.file)
                if !r.hidden { kept += 1 }
            }
        }
        var added: [Record] = []
        let now = ShotDemo.now
        for (root, name) in roots {
            let live = (root as NSString).appendingPathComponent("live")
            for file in CallLayout.files(live: live) {
                let n = (file as NSString).lastPathComponent
                guard n.range(of: "^\\d{4}-\\d\\d-\\d\\d-\\d{4}-[^.]+(\\.app)?\\.md$", options: .regularExpression) != nil else { continue }
                guard !known.contains(file), let start = Self.startFromName(file), now.timeIntervalSince(start) < 45 * 86400 else { continue }
                if !n.hasSuffix(".app.md"), fm.fileExists(atPath: String(file.dropLast(3)) + ".app.md") { continue }
                var title = String(n.dropFirst(16).dropLast(n.hasSuffix(".app.md") ? 7 : 3)).replacingOccurrences(of: "-", with: " ")
                var source: String?
                if let h = try? FileHandle(forReadingFrom: URL(fileURLWithPath: file)) {
                    let head = String(data: h.readData(ofLength: 800), encoding: .utf8) ?? ""
                    if head.contains("\n- source: link") { source = "link" } else if head.contains("\n- source: file") { source = "file" }
                    try? h.close()
                    if let first = head.split(separator: "\n").first, first.hasPrefix("#"), let c = first.firstIndex(of: ":") {
                        let t = first[first.index(after: c)...].trimmingCharacters(in: .whitespaces)
                        if !t.isEmpty { title = t }
                    }
                }
                added.append(Record(file: file, title: title, project: name, start: start, source: source))
                known.insert(file)
                existing.insert(file)
            }
        }
        let since = now.addingTimeInterval(-60 * 86400)
        var renames: [(String, String)] = []
        for r in snapshot + added where r.start > since {
            if let t = Self.renamedTitle(r.file), t != r.title {
                renames.append((r.file, t))
            }
        }
        return (added, existing, renames, kept)
    }

    /// PB-328: the last count logged of calls listed without local files (-1: none logged yet in this run).
    private var keptLogged = -1

    private func applyScanResult(added: [Record], existing: Set<String>, renames: [(file: String, title: String)], kept: Int = 0) {
        // PB-328: the worker wipes a call's files once the server confirmed every one (sx3 upload_pending); the history
        // says how many calls it now lists from the server copy. Counts only, never a title.
        if kept != keptLogged {
            AppLog.app("history: \(kept) call(s) listed from the server copy (files wiped on this Mac)" + (keptLogged >= 0 ? ", was \(keptLogged)" : ""))
            keptLogged = kept
        }
        var changed = false
        var known = Set(records.map(\.file))
        for r in added where !known.contains(r.file) {
            records.append(r)
            known.insert(r.file)
            changed = true
        }
        let renameMap = Dictionary(renames, uniquingKeysWith: { _, latest in latest })
        for i in records.indices {
            let f = records[i].file
            if let t = renameMap[f], t != records[i].title {
                records[i].title = t
                changed = true
                DispatchQueue.main.async { MainActor.assumeIsolated { DriveRecordings.shared.renamed(file: f, title: t) } }
            }
        }
        let prevExisting = existingPaths
        existingPaths = existing
        if changed { persist() }
        if changed || prevExisting != existing { rebuildVisible() }
    }

    /// Transcripts of the last 45 days in every project's live folder (runs off the main thread).
    func scan() {
        guard !scanning else { scanAgain = true; return }     // PB-122-int-I: a switch that lands during a scan is looked at next
        scanning = true
        let snapshot = records
        BackgroundIO.workQueue.async {
            let reg = ProjectRegistry.load(from: AppPaths.projects)
            // PB-122-int-I (BUG M): history paths follow the project's mode first, so the scan below sees the new places
            // and does not add a second, bare record for a call that only moved
            let moves = Self.placeMoves(records: snapshot, reg: reg)
            var seen = snapshot
            if !moves.isEmpty {
                let to = Dictionary(moves.map { ($0.from, $0.to) }, uniquingKeysWith: { a, _ in a })
                for i in seen.indices { if let n = to[seen[i].file] { seen[i].file = n } }
            }
            let result = Self.scanDisk(records: seen, reg: reg)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.scanning = false
                    if !moves.isEmpty { self.relocate(moves) }
                    self.applyScanResult(added: result.added, existing: result.existing, renames: result.renames, kept: result.kept)
                    if self.scanAgain { self.scanAgain = false; self.scan() }
                }
            }
        }
    }

    /// Synchronous scan used only by offscreen ShotMode setup.
    func scanSync() {
        let reg = ProjectRegistry.load(from: AppPaths.projects)
        let result = Self.scanDisk(records: records, reg: reg)
        applyScanResult(added: result.added, existing: result.existing, renames: result.renames, kept: result.kept)
    }
}

/// 2026-10-27 (owner): Claude spend by day for Home's week (the shared ledger keeps months only). Counted from
/// 0.6.8 on: the tips of each call, the Notion summary and preparations paid with the API key.
enum SpendDays {
    private static let lock = NSLock()
    private nonisolated(unsafe) static var cache: [String: Double] = [:]
    private nonisolated(unsafe) static var loaded = false
    private nonisolated(unsafe) static var loading = false

    static var path: URL { AppPaths.support.appendingPathComponent("spend-days.json") }

    static func load() -> [String: Double] {
        lock.lock()
        let isLoaded = loaded
        let current = cache
        let isLoading = loading
        lock.unlock()
        if isLoaded { return current }
        if Thread.isMainThread {
            if !isLoading {
                lock.lock(); loading = true; lock.unlock()
                let url = path
                BackgroundIO.pollQueue.async {
                    let m: [String: Double]
                    if let d = try? Data(contentsOf: url), let decoded = try? JSONDecoder().decode([String: Double].self, from: d) {
                        m = decoded
                    } else {
                        m = [:]
                    }
                    lock.lock()
                    for (k, v) in m where cache[k] == nil { cache[k] = v }
                    loaded = true
                    loading = false
                    lock.unlock()
                }
            }
            return current
        }
        let m: [String: Double]
        if let d = try? Data(contentsOf: path), let decoded = try? JSONDecoder().decode([String: Double].self, from: d) {
            m = decoded
        } else {
            m = [:]
        }
        lock.lock()
        cache = m
        loaded = true
        lock.unlock()
        return m
    }

    static func key(_ d: Date) -> String { let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"; return f.string(from: d) }
    static func add(_ usd: Double, on day: Date = Date()) {
        guard usd > 0 else { return }
        let k = key(day)
        let url = path
        lock.lock()
        cache[k, default: 0] += usd
        let updated = cache
        lock.unlock()
        BackgroundIO.pollQueue.async {
            var disk: [String: Double] = [:]
            if let d = try? Data(contentsOf: url), let decoded = try? JSONDecoder().decode([String: Double].self, from: d) { disk = decoded }
            disk[k, default: 0] += usd
            lock.lock()
            cache = disk
            loaded = true
            lock.unlock()
            if let d = try? JSONEncoder().encode(disk) { try? d.write(to: url, options: .atomic) }
            _ = updated
        }
    }
    static func total(from: Date, to: Date) -> Double {
        let m = load()
        var sum = 0.0, d = Calendar.current.startOfDay(for: from)
        while d < to { sum += m[key(d)] ?? 0; d = Calendar.current.date(byAdding: .day, value: 1, to: d) ?? to }
        return sum
    }
}

extension StartCallModel: Identifiable {}
