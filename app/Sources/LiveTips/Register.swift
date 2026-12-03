import AppKit
import LiveTipsCore

/// Pacenote 0.8 (F5, idea 01): the commitments register for Home and the windows. The file format and the fold
/// live in LiveTipsCore (CommitmentRegister, rules/commitments.yaml); this reads every project's live folder,
/// caches by file date and writes the PM's ticks. Nothing leaves the Mac.
@MainActor
final class Register: ObservableObject {
    static let shared = Register()
    @Published private(set) var version = 0
    private var cache: [String: (mtime: Date, checkedAt: Date, items: [Commitment])] = [:]
    private var loading = Set<String>()

    /// The live folders of every active project and workspace (each once).
    var folders: [String] {
        let reg = ProjectRegistryStore.shared.registry
        var roots = reg.projects.filter { $0.status != "archived" && !$0.root.isEmpty }.map { $0.root }
        roots += reg.workspaces.map { $0.root }
        var seen = Set<String>(), out: [String] = []
        for r in roots {
            let f = (r as NSString).appendingPathComponent("live")
            if seen.insert(f).inserted { out.append(f) }
        }
        return out
    }

    func items(in folder: String) -> [Commitment] {
        if let c = cache[folder] {
            if Date().timeIntervalSince(c.checkedAt) >= 5 { loadInBackground(folder) }
            return c.items
        }
        loadInBackground(folder)
        return []
    }

    private func loadInBackground(_ folder: String, force: Bool = false) {
        guard !folder.isEmpty else { return }
        if !force, loading.contains(folder) { return }
        loading.insert(folder)
        let prevMtime = force ? nil : cache[folder]?.mtime
        let prevItems = cache[folder]?.items

        BackgroundIO.registerQueue.async {
            let p = CommitmentRegister.path(folder: folder)
            let m = ((try? FileManager.default.attributesOfItem(atPath: p))?[.modificationDate] as? Date) ?? .distantPast
            if let pm = prevMtime, pm == m {
                DispatchQueue.main.async {
                    MainActor.assumeIsolated {
                        self.loading.remove(folder)
                        if var c = self.cache[folder] {
                            c.checkedAt = Date()
                            self.cache[folder] = c
                        }
                    }
                }
                return
            }
            let loaded = m == .distantPast ? [] : CommitmentRegister.load(folder: folder)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.loading.remove(folder)
                    let changed = prevItems == nil || prevItems != loaded
                    self.cache[folder] = (m, Date(), loaded)
                    if changed { self.version += 1 }
                }
            }
        }
    }

    /// Open items, sorted by rules/commitments.yaml > order. `mine`: nil both, true the PM's, false on them.
    func open(mine: Bool? = true, folder: String? = nil, series: String? = nil) -> [Commitment] {
        let all = (folder.map { [$0] } ?? folders).flatMap { items(in: $0) }
        var seen = Set<String>()
        let open = all.filter { c in
            c.status == "open" && (mine == nil || c.mine == mine!) && (series == nil || c.series == series!) && seen.insert(c.id).inserted
        }
        return CommitmentRegister.sorted(open)
    }

    func mark(_ c: Commitment, _ op: String = "done", source: String = "manual", call: String = "") {
        let folder = c.folder, id = c.id
        if var entry = cache[folder] {
            entry.items = entry.items.map { item in
                guard item.id == id else { return item }
                var copy = item
                copy.status = op == "reopen" ? "open" : op
                return copy
            }
            cache[folder] = entry
        }
        version += 1
        BackgroundIO.registerQueue.async {
            CommitmentRegister.mark(folder: folder, id: id, op: op, source: source, call: call)
            DispatchQueue.main.async { MainActor.assumeIsolated { self.loadInBackground(folder, force: true) } }
        }
    }

    /// 0.8.7 (E): the call page changed an item's text, owner or due date.
    func edit(_ c: Commitment, text: String? = nil, owner: String? = nil, due: String? = nil) {
        let folder = c.folder, id = c.id
        let newText = text == c.text ? nil : text
        let newOwner = owner == c.owner ? nil : owner
        let newDue = due == c.due ? nil : due
        if var entry = cache[folder] {
            entry.items = entry.items.map { item in
                guard item.id == id else { return item }
                var copy = item
                if let t = newText { copy.text = t }
                if let o = newOwner { copy.owner = o }
                if let d = newDue { copy.due = d }
                return copy
            }
            cache[folder] = entry
        }
        version += 1
        BackgroundIO.registerQueue.async {
            CommitmentRegister.edit(folder: folder, id: id, text: newText, owner: newOwner, due: newDue)
            DispatchQueue.main.async { MainActor.assumeIsolated { self.loadInBackground(folder, force: true) } }
        }
    }

    /// 0.8.7 (E2): "+ Add" on the call page.
    func add(folder: String, text: String, owner: String, project: String, title: String, call: String, by: String = "app") {
        version += 1
        BackgroundIO.registerQueue.async {
            CommitmentRegister.add(folder: folder, text: text, owner: owner, project: project, title: title, call: call, by: by)
            DispatchQueue.main.async { MainActor.assumeIsolated { self.loadInBackground(folder, force: true) } }
        }
    }

    /// The register next to a call's transcript, for the tips window (Mark done on a "Done?" card).
    func markDone(id: String, callFile: String) {
        let folder = CallLayout.liveFolder(of: callFile)
        if var entry = cache[folder] {
            entry.items = entry.items.map { item in
                guard item.id == id else { return item }
                var copy = item
                copy.status = "done"
                return copy
            }
            cache[folder] = entry
        }
        version += 1
        BackgroundIO.registerQueue.async {
            CommitmentRegister.mark(folder: folder, id: id, op: "done", source: "detected", call: callFile)
            DispatchQueue.main.async { MainActor.assumeIsolated { self.loadInBackground(folder, force: true) } }
        }
    }

    /// 0.8.6: the file changed outside mark() (link, unlink): read it again off the main thread.
    func touch(_ folder: String) {
        loadInBackground(folder, force: true)
    }

    /// 0.8.6: the call's title for "From the call <title>" (the history's title, else the file name).
    func callTitle(_ c: Commitment) -> String? {
        let key = CommitmentRegister.callKey(c.call)
        return CallHistory.shared.visible.first { CommitmentRegister.callKey($0.file) == key }?.title
    }

    /// The project's display name for a register item.
    func projectName(_ c: Commitment) -> String {
        let reg = ProjectRegistryStore.shared.registry
        if let p = reg.projects.first(where: { $0.slug == c.project }) { return p.name }
        if let w = reg.workspaces.first(where: { $0.name.lowercased() == c.project.lowercased() }) { return w.name }
        return c.project
    }

    /// The transcript the item came from, when it is still there (checked from cached history, no main-thread stat).
    func transcript(_ c: Commitment) -> String? {
        let p = (c.folder as NSString).appendingPathComponent(c.call)
        let key = CommitmentRegister.callKey(c.call)
        if let rec = CallHistory.shared.existingRecords.first(where: { $0.file == p || CommitmentRegister.callKey($0.file) == key }) {
            return rec.file
        }
        return nil
    }

    /// The due date as people say it: an ISO date becomes "27 Oct"; free text ("Friday") stays as it is.
    nonisolated static func dueText(_ due: String) -> String {
        guard due.range(of: "^\\d{4}-\\d{2}-\\d{2}$", options: .regularExpression) != nil else { return due }
        let i = DateFormatter(); i.dateFormat = "yyyy-MM-dd"; i.locale = Locale(identifier: "en_US_POSIX")
        guard let d = i.date(from: due) else { return due }
        let o = DateFormatter(); o.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US"); o.setLocalizedDateFormatFromTemplate("dMMM")
        return o.string(from: d)
    }

    func copyText(_ c: Commitment) {
        var s = c.mine ? c.text : c.owner + ": " + c.text
        if !c.due.isEmpty { s += " (" + Self.dueText(c.due) + ")" }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(s, forType: .string)
    }

    /// One time, when 0.8 first runs: what the PM took on in the calls of the last two weeks (read from their call
    /// picture until now) goes into the register, so On you keeps its items. Ticks made on Home before stay closed.
    func importOnce() {
        guard !UserDefaults.standard.bool(forKey: "registerImported") else { return }
        UserDefaults.standard.set(true, forKey: "registerImported")
        let since = Date().addingTimeInterval(-14 * 86400)
        let ticked = Set(UserDefaults.standard.stringArray(forKey: "homeOnYouDone") ?? [])
        let reg = ProjectRegistryStore.shared.registry
        let recent = CallHistory.shared.visible.filter { $0.start > since }
        BackgroundIO.registerQueue.async {
            let f = ISO8601DateFormatter(); f.timeZone = .current
            var touchedFolders = Set<String>()
            for r in recent {
                guard let o = CallOutcome.read(transcript: r.file), !o.onMe.isEmpty else { continue }
                let folder = CallLayout.liveFolder(of: r.file)
                let have = CommitmentRegister.load(folder: folder)
                let slug = reg.projects.first { $0.name == r.project || $0.slug == r.project || ($0.root as NSString).lastPathComponent == r.project }?.slug ?? r.project
                var ev: [[String: Any]] = []
                for t in o.onMe {
                    let id = CommitmentRegister.makeID(call: r.file, owner: "me", text: t)
                    guard !have.contains(where: { $0.id == id || (CommitmentRegister.callKey($0.call) == CommitmentRegister.callKey(r.file) && CommitmentRegister.similar($0.text, t)) }) else { continue }
                    ev.append(["op": "add", "id": id, "text": String(t.prefix(120)), "owner": "me", "project": slug,
                               "series": CommitmentRegister.seriesKey(project: slug, title: r.title), "call": (r.file as NSString).lastPathComponent,
                               "t": "", "created": f.string(from: r.start), "due": "", "by": "app"])
                    if ticked.contains(r.file + "|" + t.lowercased().trimmingCharacters(in: .whitespaces)) {
                        ev.append(["op": "done", "id": id, "at": CommitmentRegister.nowISO(), "source": "manual"])
                    }
                }
                if !ev.isEmpty {
                    CommitmentRegister.append(folder: folder, ev)
                    touchedFolders.insert(folder)
                }
            }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    for folder in touchedFolders { self.loadInBackground(folder, force: true) }
                    self.version += 1
                }
            }
        }
    }
}
