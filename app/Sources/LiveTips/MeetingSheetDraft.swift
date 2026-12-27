import AppKit
import LiveTipsCore
import SwiftUI

// 0.10.0 (Meeting Sheet, phase 4): the state of one preparation before the run, shared by Quick (S1a) and Expert
// (S1-S5): the meeting, the blocks, the sources with their access, the size and the route. It turns into the request
// of `python -m livetips_m0.sheet sources|candidates|size|build`. Nothing is taken without a tick, nothing is cut
// silently, the route is shown before the run and never switched without asking.

struct DraftBlock: Identifiable, Equatable {
    var type: String
    var title: String
    var visible = true
    var onlyIfData = false
    var method: String?
    /// PB-102: a Verbatim block has its own id (several per call) and its settings: the source and the sections
    var uid: String? = nil
    var verbatim: SheetVerbatim? = nil
    /// PB-101: a custom block's settings (instruction, sources, format, length); its own id like a Verbatim block
    var custom: SheetCustom? = nil
    var id: String { uid ?? type }

    /// PB-101: the call's copy of a library block (or a new one): per-call changes stay in the call until Save to library.
    static func newCustom(_ def: CustomBlockDef?, title: String) -> DraftBlock {
        DraftBlock(type: BlockType.custom.rawValue, title: def?.title ?? title,
                   uid: "b-custom-" + String(UUID().uuidString.prefix(8)).lowercased(), custom: def?.settings ?? SheetCustom())
    }

    /// PB-102 and PB-101: a block that belongs to this call (its own id and settings), never to a preset
    var isOwn: Bool { type == BlockType.verbatim.rawValue || type == BlockType.custom.rawValue }

    static func newVerbatim(title: String) -> DraftBlock {
        DraftBlock(type: BlockType.verbatim.rawValue, title: title, uid: "b-verbatim-" + String(UUID().uuidString.prefix(8)).lowercased(),
                   verbatim: SheetVerbatim(source: nil))
    }

    /// The request's form of a Verbatim block's settings (sheet/verbatim.py settings_of). No source chosen = no key.
    var verbatimRequest: [String: Any] {
        var out: [String: Any] = ["sections": (verbatim?.sections ?? "").trimmingCharacters(in: .whitespaces)]
        if let s = verbatim?.source {
            var src: [String: Any] = ["kind": s.kind]
            if s.kind == "text" { src["text"] = s.text ?? "" } else if let p = s.path { src["path"] = p }
            out["source"] = src
        }
        return out
    }
}

struct DraftPerson: Identifiable, Equatable {
    var id = UUID()
    var name: String
    var role = ""
    var company = ""
    var domain = ""
    var you = false      // 0.14.0 (D1): you are always on our side and never dragged
}

struct DraftSource: Identifiable, Equatable {
    var id: String = "u" + String(UUID().uuidString.prefix(8)).lowercased()
    var type: String
    var path: String?
    var uri: String?
    var title: String
    var text: String?
    var auto = false
    var why: [String] = []
    var checked = true
    var access = "pending"
    var reason: String?
    var fix: String?
    var tokens: Int?
    var deck = false
    var deckMinutes: Double?
    var deckQA: Double?
    // 0.10.0 (Meeting Sheet, folders): a folder's own days (nil = Settings > Meeting Sheet) and its counts from the check
    var days: Int?
    var folder: SheetFolderInfo?
    // PB-37 (G6, Research this website): a page read from a site points to the site's link; the site row counts its pages
    var parentURI: String?
    // PB-37: the read state of a researched page travels to the build: an empty page is reported, never sent to the model;
    // a cut page is reported as truncated
    var empty = false
    var cutRead: Int?
    // PB-116: what the check read of the source (full, cut with how much, not read with why)
    var read: SourceRead?
    var cutLimit: Int?
    // PB-37: a suggested link's anchor text, shown in its suggestion row only; never in the request or the sheet
    var anchor: String?
}

@MainActor
final class SheetDraft: ObservableObject {
    let model: StartCallModel
    @Published var mode: SheetMode = .quick
    /// 0.10.1 (A4, roadmap п.8): opened during the call; Prepare refreshes the live call's sheet with the transcript so far.
    var live = false
    @Published var step = 1
    @Published var presetID = "blank"
    @Published var presetSuggested = true
    @Published var blocks: [DraftBlock] = []
    @Published var sources: [DraftSource] = []
    @Published var candidates: [DraftSource] = []
    @Published var candidateNote = ""
    @Published var goal = ""
    @Published var special = ""
    /// PB-32 (FB2, D56): the PM's choice for this call only. PB-381 (owner 24.12): any language of the list, offered for
    /// every call, kept with the call: when its languages change and when the preparation is opened again.
    @Published var outputLanguage: String? {
        didSet { model.briefLanguage = outputLanguage; UpNext.shared.touch(model) }
    }
    /// The language the Sheet is written in: the choice, else the call language (not the interface language, not the series).
    var language: String { PrepRunner.outputLanguage(callLanguages, explicit: outputLanguage) }
    var callLanguages: [String] { CallLanguage.toggleLanguages(nil, startLangs: model.language.split(separator: "+").map(String.init), afterCall: false) }
    /// The call's languages picked in the preparation. PB-381: a brief language picked by hand stays (the default follows
    /// the call's first language while nothing is picked).
    func setCallLanguages(_ codes: [String]) {
        model.pickLanguages(codes)
        objectWillChange.send()
    }
    var isMultiLanguage: Bool { CallLanguage.isMulti(callLanguages) }
    @Published var route = SheetRoutes.preferred
    @Published var remind = SheetPrefs.shared.remindMinutes
    @Published var withEvent = true
    @Published var ours: [DraftPerson] = [] {
        didSet { SheetPeopleStore.recordOurs(model, current: ours) }      // PB-314: a move to the other side is kept too
    }
    @Published var theirs: [DraftPerson] = [] {
        // PB-314: every change on their side (add, remove, move) is kept with the call, so a new draft starts from it
        didSet { SheetPeopleStore.record(model, current: theirs) }
    }
    @Published var size: SizeReport?
    @Published var plan = "one"
    @Published var checking = false
    // 0.10.0 (Meeting Sheet): the real access check of Google links, read through the connected accounts with a time limit
    private var googleCopies: [String: String] = [:]
    private var googleStatus: [String: String] = [:]
    private var googleProbing = Set<String>()
    private var googleTried = Set<String>()
    func retryGoogle() { googleTried.removeAll(); checkSources() }
    @Published var note = ""
    /// PB-430 (part 2): the note the last failed size or sources check left (the engine stopped, the components were
    /// missing), one per check. A later run of that check that works takes it away, and the form checks again when it is
    /// opened again or the components are installed, so "(The sheet engine stopped (code 127).)" never stays after the
    /// install.
    private var sizeNote = "", sourcesNote = ""
    /// The folders of a project folder listing that failed (empty: the project folder), nil when it worked.
    private var candidatesFailed: [String]?
    var sizeFailed: Bool { !sizeNote.isEmpty }
    private func checkFailed(_ text: String, size: Bool) {
        note = text
        if size { sizeNote = text } else { sourcesNote = text }
    }
    private func checkWorked(size: Bool) {
        let old = size ? sizeNote : sourcesNote
        if !old.isEmpty && note == old { note = "" }
        if size { sizeNote = "" } else { sourcesNote = "" }
    }
    /// PB-430 (part 2): the components were installed, or the open form was asked for again: a check the engine could
    /// not run runs again (nothing runs when every check worked).
    func checkAgain() {
        if EngineGate.isSentence(candidateNote) { candidateNote = "" }
        if let folders = candidatesFailed { candidateNote = ""; candidatesFailed = nil; loadCandidates(folders: folders) }
        let sizeToo = sizeFailed
        guard sizeToo || !sourcesNote.isEmpty || EngineGate.isSentence(note) else { return }
        if EngineGate.isSentence(note) { note = "" }
        checkSources()
        if sizeToo || size != nil { checkSize() }
    }
    @Published var needsProject = false    // PB-208: Prepare brief was pressed with no project: the footer offers "New project"
    @Published var keptLink: Set<String> = []
    @Published var job: SheetJob?
    /// PB-37 (G6): the research panel of each website source (by source id)
    @Published var research: [String: SiteResearchSession] = [:]
    /// The series had a Quick setup before (Quick says "Same as last time"); false = first time in the series.
    @Published var remembered = false
    /// PB-53 G3 (S3, spec 9.2): related evidence from the project memory, only with the flag evidence_store on. The
    /// preview's items live here, never in `sources` or `candidates`; unticks go by item id, never by position.
    @Published var evidence: EvidencePreview?
    @Published var evidenceOff = false
    @Published var evidenceUnticked: [String] = []
    @Published var evidenceLoading = false
    /// PB-430: the last preview ended without a result (the row stops "Looking for related items"), or the components
    /// are not installed (the row says so, with Install).
    @Published var evidenceFailed = false
    @Published var evidenceMissing = false
    private var evidencePaths: [String] = []         // files unticked in an earlier sheet of the series
    private var evidenceGen = 0
    var evidenceOn: Bool { EvidenceService.shared.on }

    /// PB-164 (fix round 2): `preload` is what SheetCache.preload read off the main thread for Get ready (the sheet,
    /// the earlier sheet); without it (screenshot mode) the cached lookups answer as before.
    init(model: StartCallModel, preload: SheetCache.Preload? = nil) {
        self.model = model
        outputLanguage = model.briefLanguage
        let mem = SheetSeriesMemory.shared.lookup(model)
        if EvidenceService.shared.on, let e = mem?.evidence {
            evidenceOff = e.off == true
            evidenceUnticked = e.unticked ?? []
            evidencePaths = e.excludePaths ?? []
        }
        let lib = SheetLibrary.shared
        presetID = mem?.preset ?? Self.suggestedPreset(model, hasEarlier: preload.map { $0.earlier != nil })
        presetSuggested = mem == nil
        remembered = mem != nil
        let preset = lib.preset(presetID)
        mode = mem.map { SheetMode(rawValue: $0.mode) } ?? SheetPrefs.shared.mode(for: model, preset: preset)
        if let r = mem?.route, !r.isEmpty { route = AppConfig.AIRoutes.migratedRoute(r) }
        applyPreset(presetID)
        let saved: MeetingSheet? = preload.map { $0.sheet } ?? SheetFiles.path(for: model).flatMap { SheetCache.shared.load($0) }
        restoreVerbatim(saved)
        SheetPeopleStore.seed(model, from: saved)      // PB-314 fix round 1: the hand-added names of the saved sheet, after a restart
        goal = Self.goalLine(model.cleanContext)
        // 0.14.0 (D1 smoke): an internal call has no other side; a team member is found under any spelling
        // ("Olena S.", "O. Starodubtseva"), and one person written two ways is one chip.
        ours = [DraftPerson(name: L("sheet.ui.you"), you: true)] + Self.ourPeople(model).map { DraftPerson(name: $0) }
        theirs = Self.theirPeople(model).map { DraftPerson(name: $0.name, company: $0.company ?? "", domain: $0.domain ?? "") }
        withEvent = model.calEventID != nil
        // The files and folders already added in Start call, and the call's text, are sources from the start.
        for f in model.folders {
            sources.append(DraftSource(type: "file", path: f, title: (f as NSString).lastPathComponent))
        }
        if let m = mem {
            for s in m.sources where !sources.contains(where: { $0.path == s["path"] && $0.uri == s["uri"] }) {
                sources.append(DraftSource(type: s["type"] ?? "file", path: s["path"], uri: s["uri"], title: s["title"] ?? (s["path"] ?? s["uri"] ?? ""), auto: true,
                                           why: [L("sheet.ui.why.lastTime")], days: s["days"].flatMap { Int($0) }))
            }
        }
        let pathsToCheck = sources.compactMap { s -> (String, String, String)? in
            guard let p = s.path else { return nil }
            return (s.id, p, s.type)
        }
        if !pathsToCheck.isEmpty {
            BackgroundIO.sheetQueue.async { [weak self] in
                let results = pathsToCheck.map { ($0.0, SheetFolders.migrate(type: $0.2, isDir: StartCallModel.isDir($0.1))) }
                DispatchQueue.main.async {
                    MainActor.assumeIsolated {
                        guard let self else { return }
                        for (id, migrated) in results {
                            if let idx = self.sources.firstIndex(where: { $0.id == id }), self.sources[idx].type != migrated {
                                self.sources[idx].type = migrated
                            }
                        }
                    }
                }
            }
        }
        if model.callType == "presentation", let p = model.deck.path, !sources.contains(where: { $0.path == p }) {
            sources.append(DraftSource(type: "file", path: p, title: (p as NSString).lastPathComponent, deck: true,
                                       deckMinutes: Double(model.deck.talkMin), deckQA: model.deck.qaOn ? Double(model.deck.qaMin) : 0))
        }
    }

    // MARK: presets and blocks

    static func suggestedPreset(_ m: StartCallModel, hasEarlier: Bool? = nil) -> String {
        SheetPresetRule.suggested(callType: m.callType, title: m.effectiveTitle, salesActive: m.salesActive,
                                  hasEarlierSheet: { hasEarlier ?? (SheetFiles.earlier(for: m) != nil) }, audience: m.audience)
    }

    /// Their side: names from the call's participants that are not on the team, with the company of the project.
    struct TheirPerson { var name: String; var company: String?; var domain: String? }

    /// 0.14.0 (D1 smoke): the call's people on our side: everyone on an internal call, otherwise the project's team
    /// under the config's name.
    /// PB-314 fix round 2: both sides of the call, built in Core (CallSides.build) from one argument set, so the
    /// sheet, the preparation's request and Start call read the same lists. `edits: false` is the baseline the PM's
    /// hand edits are measured against.
    static func sides(_ m: StartCallModel, edits: Bool = true) -> CallSides {
        if edits { SheetPeopleStore.seedFromSavedSheet(m) }      // fix round 1: after a restart the saved sheet brings the hand-added names back
        return CallSides.build(participants: m.participants, team: m.peopleTeam, internalCall: m.audience == "team",
                               own: AppConfigStore.shared.config.nameAliases, company: m.project?.crmCompanyName ?? "",
                               theirEdits: edits ? SheetPeopleStore.edits[m.id] : nil,
                               ourEdits: edits ? SheetPeopleStore.oursEdits[m.id] : nil)
    }

    /// 0.14.0 (D1 smoke): the call's people on our side: everyone on an internal call, otherwise the project's team
    /// under the config's name. PB-314: a person the PM moved to the other side stays there.
    static func ourPeople(_ m: StartCallModel) -> [String] { sides(m).ours }

    /// PB-314: their side with the PM's hand edits kept (added and removed names); the one list the draft, the
    /// preparation and Start call use. Also on an internal call: a hand-added outsider stays.
    static func theirPeople(_ m: StartCallModel) -> [TheirPerson] { sides(m).theirs.map(person) }

    private static func person(_ h: HandPerson) -> TheirPerson {
        TheirPerson(name: h.name, company: h.company.nilIfEmpty, domain: CallSides.domain(h.name))
    }

    static func goalLine(_ ctx: String) -> String {
        for l in ctx.split(separator: "\n") {
            let t = l.trimmingCharacters(in: .whitespaces)
            if let r = t.range(of: "^(goal|мета)\\s*:", options: [.regularExpression, .caseInsensitive]) { return String(t[r.upperBound...]).trimmingCharacters(in: .whitespaces) }
        }
        return ""
    }

    /// The PM picks a preset (Quick: Setup > Preset; Expert: a chip of step 1): it is theirs from now on, so the library
    /// that loads later does not put the suggested one's blocks back. The view (Quick or Expert) does not change.
    func pickPreset(_ id: String) {
        applyPreset(id)
        presetSuggested = false
    }

    func applyPreset(_ id: String) {
        let lib = SheetLibrary.shared
        presetID = id
        let p = lib.preset(id) ?? SheetLibrary.fallback.last!
        let verbatim = blocks.filter(\.isOwn)    // PB-102, PB-101: Verbatim and custom blocks kept when the preset changes
        blocks = p.blocks.map { t in
            DraftBlock(type: t, title: lib.title(t), visible: true, onlyIfData: ["signals", "tech_stack", "fit"].contains(t),
                       method: t == "qualification" ? qualificationMethod(preset: p.method) : nil)
        } + verbatim
    }

    /// PB-111 (SX4): with Sales on the Qualification block shows the call's method (a preset does not beat it);
    /// with Sales off the preset's method, else the project's saved method (as before), else the one default.
    func qualificationMethod(preset: String? = nil) -> String {
        SalesMethod.forBlock(call: SalesMethod.forCall(enabled: model.salesActive, chosen: model.salesMethod),
                             preset: preset ?? model.salesMethod.nilIfEmpty)
    }

    /// PB-111: a method picked in the Qualification block header is the call's method too while Sales is on and the
    /// call has not started (during the call the header is read only, see methodLocked).
    func setQualificationMethod(_ m: String, block id: String) {
        guard !methodLocked else { return }
        if let i = blocks.firstIndex(where: { $0.id == id }) { blocks[i].method = m }
        if SalesMethod.pickChangesCall(salesOn: model.salesActive, live: model.isLiveCall) { model.salesMethod = m; model.salesTouched = true }
    }

    /// PB-111: the running call with Sales on keeps the method it started with; the wizard shows it, read only.
    var methodLocked: Bool { !SalesMethod.headerPickable(salesOn: model.salesActive, live: model.isLiveCall) }

    var preset: SheetPresetInfo? { SheetLibrary.shared.preset(presetID) }

    /// PB-102: the Verbatim blocks of the call's sheet come back into the wizard with their settings, at their place
    /// (after the block that was before them), so preparing again keeps them. PB-101: the custom blocks too (a
    /// Verbatim block made from a custom block comes back as that custom block).
    /// PB-164 (fix round 2): the sheet comes in (read off the main thread), never from disk here.
    func restoreVerbatim(_ sheet: MeetingSheet?) {
        guard let s = sheet else { return }
        let old = s.blocks.sorted { $0.order < $1.order }
        let own: (SheetBlock) -> Bool = { $0.type == .verbatim || $0.type == .custom }
        for (i, b) in old.enumerated() where own(b) && !blocks.contains(where: { $0.id == b.id }) {
            var d = DraftBlock(type: b.type.rawValue, title: b.title, visible: b.visible, uid: b.id,
                               verbatim: SheetVerbatim(source: b.verbatim?.source, sections: b.verbatim?.sections))
            if let c = b.custom {
                var cs = c
                cs.sourceIDs = nil
                d = DraftBlock(type: BlockType.custom.rawValue, title: b.title, visible: b.visible, uid: b.id, custom: cs)
            }
            d.onlyIfData = false
            let prev = old[..<i].reversed().first { p in blocks.contains { $0.id == p.id || (!own(p) && $0.type == p.type.rawValue) } }
            let at = prev.flatMap { p in blocks.firstIndex { $0.id == p.id || (!own(p) && $0.type == p.type.rawValue) } }.map { $0 + 1 } ?? 0
            blocks.insert(d, at: min(at, blocks.count))
        }
    }

    /// PB-102: the call's sources that are files on this Mac (a Verbatim block can copy one of them).
    var fileSources: [DraftSource] {
        sources.filter { $0.checked && $0.path != nil && $0.type != SourceType.folder.rawValue && !StartCallModel.isDir($0.path ?? "") }
    }

    // MARK: sources

    /// A pasted line: a link becomes a typed source (its access is checked at once), anything else a text source.
    func add(pasted raw: String) {
        let t = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return }
        if let u = URL(string: t), let host = u.host, u.scheme?.hasPrefix("http") == true {
            let type = Self.linkType(t)
            if !sources.contains(where: { $0.uri == t }) { sources.append(DraftSource(type: type, uri: t, title: host + u.path.prefix(40))) }
        } else {
            sources.append(DraftSource(type: "text", title: L("sheet.ui.src.pasted", ["n": "\(t.count)"]), text: t, access: "ok", tokens: max(1, t.count / 4)))
        }
        checkSources()
    }

    static func linkType(_ s: String) -> String {
        let l = s.lowercased()
        if l.contains("docs.google.com/document") { return "gdoc" }
        if l.contains("docs.google.com/spreadsheets") { return "gsheet" }
        if l.contains("docs.google.com/presentation") { return "gslides" }
        if l.contains("drive.google.com/file") || l.contains("drive.google.com/open") { return "drive_file" }
        if l.contains("notion.so") || l.contains("notion.site") { return "notion" }
        if l.contains("linkedin.com/") { return "linkedin" }
        return "web"
    }

    /// Files and folders become sources. 0.10.0 (Meeting Sheet, folders): a folder is a source of its own: the
    /// preparation reads its recent files (Settings > Meeting Sheet, or the folder's own days), the call searches all of it.
    func add(paths: [String]) {
        for p in paths where !sources.contains(where: { $0.path == p }) {
            let dir = StartCallModel.isDir(p)
            let isDeck = !dir && model.callType == "presentation" && ["pptx", "pdf", "key"].contains((p as NSString).pathExtension.lowercased()) && !sources.contains { $0.deck }
            sources.append(DraftSource(type: SheetFolders.sourceType(isDir: dir), path: p, title: (p as NSString).lastPathComponent, deck: isDeck))
        }
        checkSources()
    }

    func chooseFiles() {
        let p = NSOpenPanel()
        p.canChooseDirectories = true; p.canChooseFiles = true; p.allowsMultipleSelection = true
        p.message = L("call.pickMessage")
        if let r = model.root { p.directoryURL = URL(fileURLWithPath: r) }
        guard p.runModal() == .OK else { return }
        add(paths: p.urls.map(\.path))
    }

    /// Links typed into the goal or "Anything special today?" that are not sources yet: offered, never moved silently.
    var linksInText: [String] {
        let text = goal + "\n" + special + "\n" + model.cleanContext
        let found = text.split(whereSeparator: { $0 == " " || $0 == "\n" || $0 == "\t" })
            .map { String($0).trimmingCharacters(in: CharacterSet(charactersIn: ".,;()<>\"'")) }
            .filter { $0.hasPrefix("http://") || $0.hasPrefix("https://") }
        var seen = Set<String>()
        return found.filter { l in seen.insert(l).inserted && !keptLink.contains(l) && !sources.contains { $0.uri == l } }
    }

    var hasLinkedIn: Bool { sources.contains { $0.type == "linkedin" || $0.type == "linkedin_manual" } }

    // MARK: Research this website (PB-37, G6)

    var effectiveGoal: String { goal.isEmpty ? Self.goalLine(model.cleanContext) : goal }

    /// Plans the site of a `web` source: only its start page is read; nothing else is fetched before the person ticks pages.
    func researchSite(sourceID: String) {
        guard let s = sources.first(where: { $0.id == sourceID }), s.type == "web", let u = s.uri else { return }
        let ses = research[sourceID] ?? SiteResearchSession(sourceID: sourceID, url: u)
        research[sourceID] = ses
        ses.loadPlan(request: SiteResearch.planRequest(url: u, goal: effectiveGoal, callType: model.callType, audience: model.audience, route: route))
    }

    /// Reads the ticked pages; each page becomes a child `web_page` source under the site row (one per page: a re-read replaces).
    func readPages(sourceID: String) {
        guard let ses = research[sourceID], let site = sources.first(where: { $0.id == sourceID }) else { return }
        ses.read(outDir: siteFolder(for: ses.url)) { rep in
            self.addResearched(rep, parent: site.id)
        }
    }

    /// Pages read from this website (the child rows); a site with pages is not fetched again at build time.
    func pagesRead(of s: DraftSource) -> Bool { SiteResearch.hasPagesRead(uri: s.uri, parentURI: s.parentURI, among: sources.map { ($0.uri, $0.parentURI) }) }

    func cancelResearch(sourceID: String) { research[sourceID]?.cancel() }

    func closeResearch(sourceID: String) { research[sourceID] = nil }

    /// Page copies: a call folder's hidden `.work/web/<site>` (not searched, not a call file; see docs), else the app's state.
    func siteFolder(for url: String) -> String {
        let host = SiteResearch.host(url)
        var base = (SheetCLI.stateDir as NSString).appendingPathComponent("web")
        if let live = SheetFiles.liveFolder(model) {
            let folder = CallLayout.folder(live: live, date: SheetFiles.dayFormat.string(from: model.callDate), slug: StartCallModel.slugify(model.effectiveTitle), create: true)
            base = ((folder as NSString).appendingPathComponent(CallLayout.workDir) as NSString).appendingPathComponent("web")
        }
        return (base as NSString).appendingPathComponent(host)
    }

    func addResearched(_ rep: SiteReadReport, parent: String) {
        guard let pi = sources.firstIndex(where: { $0.id == parent }) else { return }
        let parentURI = sources[pi].uri
        let keys = Set(rep.children.map { SiteResearch.key($0.uri) })
        sources.removeAll { $0.parentURI != nil && $0.parentURI == parentURI && keys.contains(SiteResearch.key($0.uri ?? "")) }
        let at = (sources.firstIndex(where: { $0.id == parent }) ?? sources.count - 1) + 1
        let kids = rep.children.map { c in
            DraftSource(id: "u" + c.id + String(UUID().uuidString.prefix(4)).lowercased(), type: "web_page", path: c.path, uri: c.uri, title: c.title, auto: false,
                        why: c.why, checked: c.used != "not_used", access: c.used == "not_used" ? "denied" : "ok", reason: c.reason, tokens: c.tokens, parentURI: parentURI,
                        empty: c.empty, cutRead: c.cutRead, cutLimit: c.cutLimit)
        }
        sources.insert(contentsOf: kids, at: min(at, sources.count))
        for e in rep.suggested where !candidates.contains(where: { $0.uri == e.url }) && !sources.contains(where: { $0.uri == e.url }) {
            var c = DraftSource(type: SheetDraft.linkType(e.url), uri: e.url, title: SiteResearch.suggestedTitle(e.url), auto: true,
                                why: [L("sheet.ui.web.linkedFrom", ["domain": SiteResearch.host(parentURI ?? "")])], checked: false, access: "pending")
            c.anchor = e.text.isEmpty ? nil : e.text
            candidates.append(c)
        }
        checkSize()
    }

    /// Removes a source and, for a website, the pages read from it.
    func removeSource(id: String) {
        guard let s = sources.first(where: { $0.id == id }) else { return }
        let isSite = s.parentURI == nil
        research[id]?.cancel()                 // a running plan or read stops before its session goes
        sources.removeAll { $0.id == id || (isSite && $0.parentURI != nil && $0.parentURI == s.uri) }
        research[id] = nil
    }

    // MARK: the request

    func request(out: String?) -> [String: Any] {
        let f = ISO8601DateFormatter()
        var meeting: [String: Any] = ["start": f.string(from: model.callDate), "title": model.effectiveTitle, "tz": TimeZone.current.identifier]
        if withEvent, let e = model.calEventID { meeting["event_id"] = e }
        let person: (DraftPerson) -> [String: Any] = { p -> [String: Any] in
            var d: [String: Any] = ["name": p.name]
            if !p.role.isEmpty { d["role"] = p.role }
            if !p.company.isEmpty { d["company"] = p.company }
            if !p.domain.isEmpty { d["domain"] = p.domain }
            return d
        }
        // PB-37 (G6): a site whose pages were read is not fetched again at build time: its pages are the sources
        // an empty researched page is listed (the report shows it) though unticked: the build keeps it out of the model input
        let src: [[String: Any]] = sources.filter { s in (s.checked || (s.empty && s.parentURI != nil)) && !pagesRead(of: s) }.map { s -> [String: Any] in
            var d: [String: Any] = ["id": s.id, "type": s.type, "title": s.title, "auto": s.auto]
            if let p = s.path { d["path"] = p }
            if let u = s.uri { d["uri"] = u }
            if let t = s.text { d["text"] = t }
            if let parent = s.parentURI { d["parent_uri"] = parent }
            if s.empty { d["empty"] = true }
            if let r = s.cutRead, let l = s.cutLimit { d["cut"] = ["read_bytes": r, "limit_bytes": l] }
            if !s.why.isEmpty { d["why"] = s.why }
            if s.type == SourceType.folder.rawValue, let days = s.days { d["days"] = days }     // 0.10.0 (Meeting Sheet, folders)
            if s.deck {
                var dk: [String: Any] = [:]
                if s.deckMinutes != nil || model.callType == "presentation" {
                    dk["minutes"] = s.deckMinutes ?? Double(model.deck.talkMin)
                    dk["qa_minutes"] = s.deckQA ?? (model.deck.qaOn ? Double(model.deck.qaMin) : 0)
                    dk["owners"] = Dictionary(uniqueKeysWithValues: model.deck.owners.map { (String($0.key), $0.value) })
                }
                d["deck"] = dk
            }
            return d
        }
        let blockList: [[String: Any]] = blocks.enumerated().map { i, b -> [String: Any] in
            var d: [String: Any] = ["type": b.type, "title": b.title, "visible": b.visible, "only_if_data": b.onlyIfData, "order": i]
            if let m = b.method { d["method"] = m }
            if b.type == BlockType.verbatim.rawValue { d["id"] = b.id; d["verbatim"] = b.verbatimRequest }   // PB-102
            if b.type == BlockType.custom.rawValue { d["id"] = b.id; d["custom"] = (b.custom ?? SheetCustom()).request }   // PB-101
            return d
        }
        let people: [String: Any] = ["ours": ours.filter { !$0.name.isEmpty }.map(person), "theirs": theirs.filter { !$0.name.isEmpty }.map(person)]
        let options: [String: Any] = ["plan": plan, "special": special, "remind_minutes": remind, "stale_months": SheetPrefs.shared.staleMonths,
                                      "folder_days": SheetPrefs.shared.folderDays,
                                      "use_project_folder": false, "sales": model.salesActive, "hiring_role": model.hiringRole]
        var r: [String: Any] = [
            "project": ["slug": model.project?.slug ?? model.workspace?.name.lowercased() ?? "", "root": model.root ?? ""],
            "meeting": meeting, "preset": presetID, "mode": mode.rawValue, "language": language, "route": route,
            "blocks": blockList,
            "sources": src, "focus": SheetPrefs.shared.focus, "goal": goal.isEmpty ? Self.goalLine(model.cleanContext) : goal,
            "participants": people,
            "call_type": model.callType, "audience": model.audience, "app_root": SheetCLI.appRoot,
            "options": options, "plan": plan.isEmpty ? "one" : plan,
            "context": [model.cleanContext, special].filter { !$0.isEmpty }.joined(separator: "\n"),
            "use_project_folder": false, "folders": [String](),
        ]
        if let m = blocks.first(where: { $0.type == "qualification" })?.method { r["method"] = m }
        // 0.10.0 (Meeting Sheet, Google Picker): Google's state and the Drive files already confirmed in Google Picker
        r["google"] = ["connected": GoogleService.shared.connected,
                       // PB-116: a Docs link may have a Picker copy too now; what the API just read wins over it
                       "copies": GooglePicker.copies(for: sources.compactMap(\.uri), root: model.root).merging(googleCopies) { _, api in api },
                       "status": googleStatus] as [String: Any]
        if let o = out { r["out"] = o }
        if let e = SheetFiles.earlier(for: model) { r["earlier_sheet"] = e }
        if evidenceOn { r["evidence"] = evidenceChoices.request }       // PB-53 G3: only with the flag on
        return r
    }

    // MARK: PB-53 G3 (S3): related evidence

    /// The PM's choices for this sheet: the block switch, the unticked items and every source unticked here.
    var evidenceChoices: EvidencePrep.Choices {
        let refs = sources.map { EvidencePrep.DraftRef(type: $0.type, path: $0.path, uri: $0.uri, checked: $0.checked) }
        return EvidencePrep.Choices(off: evidenceOff ? true : nil, unticked: evidenceUnticked,
                                    excludePaths: EvidencePrep.excludePaths(sources: refs, remembered: evidencePaths))
    }

    func evidenceTicked(_ id: String) -> Bool { EvidencePrep.isTicked(id, unticked: Set(evidenceUnticked)) }

    func setEvidence(_ id: String, ticked: Bool) {
        evidenceUnticked = EvidencePrep.toggled(evidenceUnticked, itemID: id, ticked: ticked)
    }

    /// `evidence related --preview` with the wizard's sources (the same selection the build runs, no write), when the
    /// sources step opens and after the sources change. Nothing runs with the flag off.
    func loadEvidence() {
        guard evidenceOn, let root = model.root, !root.isEmpty else { return }
        evidenceGen += 1
        let gen = evidenceGen
        var req = request(out: nil)
        req["evidence"] = evidenceChoices.previewRequest       // the ticks stay here, by item id
        req["live"] = SheetFiles.liveFolder(model) ?? ""
        req["tracker_folders"] = SheetRunner.trackerFolders(root: root)
        // the call's own files are excluded by its stem: the build's base (newBase would create the call folder)
        if let b = model.prepBase, !b.isEmpty { req["base"] = b }
        evidenceLoading = true
        evidenceFailed = false; evidenceMissing = false
        EvidenceService.shared.preview(req, root: root) { [weak self] p, missing in
            guard let self = self, gen == self.evidenceGen else { return }
            self.evidenceLoading = false
            self.evidence = p
            self.evidenceFailed = p == nil
            self.evidenceMissing = p == nil && missing
        }
    }

    // MARK: sidecar calls

    /// Access and size of every source, before any model (the same on every route).
    func checkSources() {
        checking = true
        SheetCLI.run("sources", request: request(out: nil)) { r in
            self.checking = false
            guard let list = r.json?["sources"] as? [[String: Any]] else {
                self.checkFailed(SheetCLI.formError(r, key: "sheet.ui.err.sources", what: "sources") ?? "", size: false)      // PB-430
                self.localCheck()
                return
            }
            self.checkWorked(size: false)        // PB-430 (part 2): the engine answered: an earlier failure's note goes
            defer { self.probeGoogle() }
            for o in list {
                guard let id = o["id"] as? String, let i = self.sources.firstIndex(where: { $0.id == id }) else { continue }
                self.sources[i].access = o["access"] as? String ?? self.sources[i].access
                self.sources[i].reason = o["access_reason"] as? String ?? o["reason"] as? String
                self.sources[i].fix = o["fix_action"] as? String
                self.sources[i].read = SourceRead(json: o["read"])
                self.sources[i].tokens = o["size_tokens"] as? Int ?? self.sources[i].tokens
                if let t = o["title"] as? String, !t.isEmpty { self.sources[i].title = t }
                // 0.10.0 (Meeting Sheet, folders): the folder's counts; its size is the files taken, its line not a problem
                if let t = o["type"] as? String, t == SourceType.folder.rawValue { self.sources[i].type = t }
                if let f = o["folder"] as? [String: Any] {
                    let info = SheetFolderInfo(json: f)
                    self.sources[i].folder = info
                    self.sources[i].tokens = SheetFolders.tokens(info)
                    self.sources[i].reason = nil
                }
            }
            self.note = ""
            self.loadEvidence()                    // PB-53 G3: the preview follows the sources (flag on only)
        }
    }

    /// A Google link is opened for real (at most 25 s each): ok with its text kept as the copy, or denied with the reason.
    /// Without this the link stayed "Checking access" until the sheet was built.
    private func probeGoogle() {
        guard GoogleService.shared.connected, let live = SheetFiles.liveFolder(model) else { return }
        let folder = (live as NSString).appendingPathComponent("google")
        for s in sources where s.access == "pending" && ["gdoc", "gsheet", "gslides"].contains(s.type) {
            guard let u = s.uri, let l = GoogleLink.parse(u), !googleProbing.contains(l.id), !googleTried.contains(l.id) else { continue }
            googleProbing.insert(l.id); googleTried.insert(l.id)
            Task { @MainActor in
                let res = await withTaskGroup(of: (files: [(GoogleLink, String)], problems: [String], notNative: Set<String>)?.self) { g in
                    g.addTask { await GoogleService.shared.readLinks(in: l.url, folder: folder) }
                    g.addTask { try? await Task.sleep(nanoseconds: 25_000_000_000); return nil }
                    let first = await g.next() ?? nil
                    g.cancelAll()
                    return first
                }
                self.googleProbing.remove(l.id)
                if let r = res, let f = r.files.first { self.googleCopies[l.id] = f.1; self.googleStatus[l.id] = "ok" }
                else if let r = res, !r.problems.isEmpty { self.googleStatus[l.id] = r.notNative.contains(l.id) ? "not_native" : "denied" }
                // a timeout stays pending: it is read when the sheet is built, Retry tries again
                self.checkSources()
            }
        }
    }

    /// Without the sidecar: files on this Mac are checked off the main thread, links wait for the check.
    private func localCheck() {
        let pending = sources.compactMap { s -> (String, String)? in
            guard s.access == "pending", let p = s.path else { return nil }
            return (s.id, p)
        }
        guard !pending.isEmpty else { return }
        BackgroundIO.sheetQueue.async { [weak self] in
            let fm = FileManager.default
            let results: [(id: String, readable: Bool, tokens: Int?)] = pending.map { id, p in
                let full = (p as NSString).expandingTildeInPath
                guard fm.isReadableFile(atPath: full) else { return (id, false, nil) }
                let sz = (try? fm.attributesOfItem(atPath: full))?[.size] as? Int ?? 0
                let tok = StartCallModel.isDir(full) ? nil : max(1, sz / 4)
                return (id, true, tok)
            }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self else { return }
                    for r in results {
                        guard let i = self.sources.firstIndex(where: { $0.id == r.id }), self.sources[i].access == "pending" else { continue }
                        if r.readable {
                            self.sources[i].access = "ok"
                            if let tok = r.tokens { self.sources[i].tokens = tok }
                        } else {
                            self.sources[i].access = "denied"
                            self.sources[i].reason = L("sheet.ui.access.noFile")
                        }
                    }
                }
            }
        }
    }

    /// From the project folder: the candidates with why; nothing is taken without a tick.
    func loadCandidates(folders: [String] = []) {
        guard model.root != nil || !folders.isEmpty else { return }
        var req = request(out: nil)
        req["use_project_folder"] = folders.isEmpty
        req["folders"] = folders
        req["live"] = SheetFiles.liveFolder(model) ?? ""
        SheetCLI.run("candidates", request: req) { r in
            guard let list = r.json?["candidates"] as? [[String: Any]] else {
                self.candidateNote = SheetCLI.formError(r, key: "sheet.ui.err.candidates", what: "candidates") ?? ""      // PB-430
                self.candidatesFailed = folders        // PB-430 (part 2): listed again by checkAgain()
                return
            }
            self.candidatesFailed = nil
            self.candidates = list.map { o in
                DraftSource(id: o["id"] as? String ?? UUID().uuidString, type: o["type"] as? String ?? "folder_file", path: o["path"] as? String,
                            uri: o["uri"] as? String, title: o["title"] as? String ?? (o["path"] as? String ?? ""), auto: true,
                            why: o["why"] as? [String] ?? [], checked: o["suggested"] as? Bool ?? false, access: o["access"] as? String ?? "ok",
                            tokens: o["size_tokens"] as? Int)
            } + (folders.isEmpty ? [] : self.candidates)
            if let n = r.json?["total_files"] as? Int {
                self.candidateNote = L("sheet.ui.s3.folderCount", ["n": "\(n)", "k": "\(self.candidates.filter(\.checked).count)"])
            }
        }
    }

    /// One suggestion taken by its own button (Daybook); the ticks of the others stay.
    func take(candidate id: String) {
        guard let i = candidates.firstIndex(where: { $0.id == id }) else { return }
        var c = candidates.remove(at: i)
        c.checked = true
        if !sources.contains(where: { $0.id == c.id || ($0.path != nil && $0.path == c.path) }) { sources.append(c) }
        checkSources()
    }

    func addTickedCandidates() {
        for c in candidates where c.checked && !sources.contains(where: { $0.id == c.id || ($0.path != nil && $0.path == c.path) }) { sources.append(c) }
        candidates.removeAll { $0.checked }
        checkSources()
    }

    /// The size against one pass of the chosen route; the sidecar counts tokens per file, the local sum is a fallback.
    func checkSize() {
        checking = true
        SheetCLI.run("size", request: request(out: nil)) { r in
            self.checking = false
            if let j = r.json, j["error"] == nil, let d = try? JSONSerialization.data(withJSONObject: (j["size_report"] as? [String: Any]) ?? j),
               let s = try? JSONDecoder().decode(SizeReport.self, from: d) {
                self.size = s
                self.checkWorked(size: true)        // PB-430 (part 2): the engine counted: an earlier failure's note goes
            } else {
                let total = self.sources.filter(\.checked).compactMap(\.tokens).reduce(0, +)
                let w = SheetRoutes.window(self.route), reserve = 12_000
                let st: SizeState = total > w - reserve ? .tooMuch : total > Int(Double(w - reserve) * 0.85) ? .near : .fits
                self.size = try? JSONDecoder().decode(SizeReport.self, from: JSONSerialization.data(withJSONObject: [
                    "route": self.route, "window": w, "reserve": reserve, "total_tokens": total, "state": st.rawValue]))
                // PB-430: the components sentence alone (the form adds Install), never the raw engine output
                self.checkFailed(SheetCLI.formError(r, key: "sheet.ui.size.local", what: "size") ?? "", size: true)
            }
            if self.size?.state == .tooMuch && self.plan == "one" { self.plan = "" }
        }
    }

    /// Prepare / Build: through Up next and SheetRunner (pipeline) like every preparation, with the wizard's choices
    /// laid over its request; the job mirrors the runner's progress. The series remembers the setup.
    @discardableResult
    func build() async -> String? {
        if let p = SheetRoutes.problem(route) { return p }
        // PB-208: no project is not a silent stop: the sheet offers to create one in place (footer button)
        guard model.root != nil else { needsProject = true; return L("sheet.noProject.offer") }
        needsProject = false
        var o = request(out: nil)
        for k in ["project", "meeting", "app_root", "call_type", "audience", "earlier_sheet"] { o.removeValue(forKey: k) }
        SheetRunner.overrides[model.id] = o
        if live {
            // 0.10.1 (A4): the same run as Prepare again in the tips window (the transcript so far joins the sources),
            // with what the PM chose here; the live call adopts the result when it is ready
            if let e = await LivePrep.start() { return e }
        } else {
            if !UpNext.shared.contains(model) { UpNext.shared.save(model) }
            if let e = UpNext.shared.prepare(model) { return e }
        }
        job = SheetJobs.shared.follow(kind: SheetFiles.path(for: model) == nil ? "build" : "refresh", call: model)
        let keep = sources.filter { $0.checked && $0.type != "text" && $0.parentURI == nil }.map { s -> [String: String] in
            var d = ["type": s.type, "title": s.title]
            if let p = s.path { d["path"] = p }
            if let days = s.days { d["days"] = "\(days)" }          // 0.10.0 (Meeting Sheet, folders): the folder's own days
            if let u = s.uri { d["uri"] = u }
            return d
        }
        // PB-53 G3 (spec 9.2): the series remembers unticked item ids, unticked files and the block switch, never a
        // block row as a source; nothing new with the flag off
        let c = evidenceChoices
        let ev = EvidencePrep.remembered(on: evidenceOn, off: evidenceOff, unticked: c.unticked ?? [], excludePaths: c.excludePaths ?? [])
        SheetSeriesMemory.shared.remember(model, .init(preset: presetID, mode: mode.rawValue, route: route, sources: EvidencePrep.memorySources(keep),
                                                       language: nil, savedAt: Date(), evidence: ev))
        return nil
    }

    /// About how long a build takes, for "Prepare · ~40 s".
    var estimateSeconds: Int {
        let t = sources.filter(\.checked).compactMap(\.tokens).reduce(0, +)
        return max(20, min(900, 20 + t / 600))
    }
}

/// PB-314: the PM's hand edits of the other side, by call id (the id SheetRunner.overrides uses), kept while the app
/// runs: the sheet opened again, the preparation and Start call read the same list.
@MainActor
enum SheetPeopleStore {
    static var edits: [UUID: PeopleEdits] = [:]        // their side
    static var oursEdits: [UUID: PeopleEdits] = [:]    // our side (a person moved over)
    /// Calls whose their-side edits are known in this run (edited, or read back from the saved sheet), so an edit the
    /// PM cleared is not read back again.
    static var known: Set<UUID> = []

    /// Fix round 1: the edits live in memory, so after a restart the call's saved sheet (its `participants.theirs`, the
    /// list the PM left) brings the hand-added names back. Only additions; our side is not read back (it holds "You").
    static func seed(_ m: StartCallModel, from sheet: MeetingSheet?) {
        guard !known.contains(m.id), let saved = sheet?.participants?.theirs else { return }
        known.insert(m.id)
        let e = PeopleEdits.seedFromSheet(saved: saved.map { HandPerson(name: $0.name, company: $0.company ?? "") },
                                          participants: m.participants, team: m.peopleTeam, own: AppConfigStore.shared.config.nameAliases)
        if !e.isEmpty { edits[m.id] = e }
    }

    /// The same, from the cache (Start call and the preparation read the list before any sheet is opened). A sheet
    /// not loaded yet is tried again on the next read.
    static func seedFromSavedSheet(_ m: StartCallModel) {
        guard !known.contains(m.id), let path = SheetCache.shared.cachedPath(for: m) else { return }
        seed(m, from: SheetCache.shared.load(path))
    }

    static func record(_ m: StartCallModel, current: [DraftPerson]) {
        known.insert(m.id)
        let now = current.filter { !$0.name.isEmpty }.map { HandPerson(name: $0.name, company: $0.company) }
        // fix round 2: measured against the same Core baseline the lists are built from (CallSides.build, no edits)
        store(PeopleEdits.diff(current: now, invited: SheetDraft.sides(m, edits: false).theirs), for: m, ours: false)
    }

    static func recordOurs(_ m: StartCallModel, current: [DraftPerson]) {
        let now = current.filter { !$0.you && !$0.name.isEmpty }.map { HandPerson(name: $0.name, company: $0.company) }
        store(PeopleEdits.diff(current: now, invited: SheetDraft.sides(m, edits: false).ours.map { HandPerson(name: $0) }), for: m, ours: true)
    }

    /// The Start call row reads these lists, so it is told when an edit really changed (on the next turn of the main
    /// queue: an edit can come from inside a view update).
    private static func store(_ e: PeopleEdits, for m: StartCallModel, ours: Bool) {
        let old = ours ? oursEdits[m.id] : edits[m.id]
        let new = e.isEmpty ? nil : e
        guard old != new else { return }
        if ours { oursEdits[m.id] = new } else { edits[m.id] = new }
        DispatchQueue.main.async { [weak m] in MainActor.assumeIsolated { m?.objectWillChange.send() } }
    }
}

extension String {
    var nilIfEmpty: String? { isEmpty ? nil : self }
}
