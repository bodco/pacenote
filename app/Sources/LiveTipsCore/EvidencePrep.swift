import Foundation

// PB-53 G3 (S3): related evidence in call preparation, the app side (docs/specs/PB-53-g3-related-evidence-in-preparation.md,
// sections 7.2, 8, 9 and 16 S3). Everything here is pure, for CoreChecks; the wiring is in LiveTips (SheetRunner,
// MeetingSheetDraft, MeetingSheetPrep, MeetingSheetView, EvidenceService). With the flag `evidence_store` off no row is
// built, no CLI is called and no request byte changes.

/// The request fields of a Meeting Sheet build (spec 4.2, 5.1, 9.2), one helper for every sender (SheetRunner and
/// the CLI refresh), so a refresh never goes out without the flag and silently drops the block.
public enum EvidencePrep {
    public static let parentID = "s-evidence"
    public static let childPrefix = "s-ev-"
    /// At most this many unticked item ids are remembered per series (oldest go first).
    public static let maxUnticked = 200

    /// A row of the related evidence block (the parent or an item), as the sidecar's `is_ev_row`.
    public static func isEvidenceRow(id: String?, type: String?) -> Bool {
        let i = id ?? ""
        return i == parentID || i.hasPrefix(childPrefix) || type == "evidence" || type == "evidence_item"
    }

    /// An item id as the sidecar writes it: 16 lowercase hex characters (the hash of the store key, never the key).
    public static func validItemID(_ s: String) -> Bool {
        s.count == 16 && s.allSatisfy { ("0"..."9").contains($0) || ("a"..."f").contains($0) }
    }

    /// The PM's choices for one sheet, remembered per series (by item id and path, never as `s-ev-*` rows).
    public struct Choices: Codable, Equatable {
        public var off: Bool?
        public var unticked: [String]?
        public var excludePaths: [String]?
        public init(off: Bool? = nil, unticked: [String]? = nil, excludePaths: [String]? = nil) {
            self.off = off; self.unticked = unticked; self.excludePaths = excludePaths
        }
        public var isEmpty: Bool { off != true && (unticked ?? []).isEmpty && (excludePaths ?? []).isEmpty }

        /// The request's `evidence` field: only valid values (the build notes and ignores anything else).
        public var request: [String: Any] {
            var d: [String: Any] = ["exclude_paths": (excludePaths ?? []).filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty },
                                    "exclude_items": EvidencePrep.excludeItems(unticked: Set(unticked ?? []))]
            if off == true { d["off"] = true }
            return d
        }

        /// The `evidence` field of the wizard's preview: the unticked files only. The switch and the unticked items
        /// stay in the wizard (by item id), so an unticked item stays listed and can be ticked again, and a series
        /// remembered as off still shows what the block would hold.
        public var previewRequest: [String: Any] {
            ["exclude_paths": (excludePaths ?? []).filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty }]
        }
    }

    /// The keys G3 adds to a request: removed again with the flag off, so a request file written while it was on and
    /// sent again later (a refresh from `.sheet.request.json`) changes nothing.
    public static func apply(_ req: inout [String: Any], on: Bool, uid: String?, choices: Choices?) {
        guard on, let uid = uid, !uid.isEmpty else {
            if req["features"] != nil { req.removeValue(forKey: "features") }
            if req["evidence"] != nil { req.removeValue(forKey: "evidence") }
            if var p = req["project"] as? [String: Any], p["evidence_uid"] != nil {
                p.removeValue(forKey: "evidence_uid")
                req["project"] = p
            }
            return
        }
        var f = (req["features"] as? [String: Any]) ?? [:]
        f[EvidenceFlag.key] = true
        req["features"] = f
        var p = (req["project"] as? [String: Any]) ?? [:]
        p["evidence_uid"] = uid
        req["project"] = p
        // the wizard's own choices (already in the request) win; otherwise the remembered ones of the series
        if !(req["evidence"] is [String: Any]) {
            req["evidence"] = (choices ?? Choices()).request
        }
    }

    /// The environment of a sheet process: the evidence store lives under Application Support (never under the app root
    /// `LT_AI_STATE` points to); with the flag off nothing is added.
    public static func env(_ e: inout [String: String], on: Bool, support: String) {
        guard on else { return }
        e["LT_SUPPORT_DIR"] = support
    }

    /// A source of the wizard, as far as the block needs it.
    public struct DraftRef: Equatable {
        public var type: String?
        public var path: String?
        public var uri: String?
        public var checked: Bool
        public init(type: String? = nil, path: String?, uri: String?, checked: Bool) {
            self.type = type; self.path = path; self.uri = uri; self.checked = checked
        }
        /// The form the build's converter reads (spec 5.1 step 6): the path; an empty path counts as none, so a
        /// researched page goes by its link; a pathless Tracker is the literal "tracker". A LinkedIn profile has no
        /// key: the store never holds it, and its link (no ext_id) would take out every stored web page.
        var key: String? {
            let p = (path ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if !p.isEmpty { return p }
            if type == "tracker" { return "tracker" }
            if type == "linkedin" || type == "linkedin_manual" { return nil }
            let u = (uri ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if u.isEmpty || EvidencePrep.isLinkedIn(u) { return nil }
            return u
        }
    }

    static func isLinkedIn(_ s: String) -> Bool { s.lowercased().contains("linkedin.com/") }

    /// `evidence.exclude_paths`: every source the PM unticked in the wizard (a path, or the link of a pathless source,
    /// or "tracker"), plus the remembered ones of the series that are not ticked now. Never a source that was only never
    /// ticked (a candidate the PM did not take), so the block is not cut down to nothing, and never a LinkedIn link
    /// (also not one remembered by an earlier build).
    public static func excludePaths(sources: [DraftRef], remembered: [String] = []) -> [String] {
        let ticked = Set(sources.filter(\.checked).compactMap(\.key))
        var out = Set(sources.filter { !$0.checked }.compactMap(\.key))
        for r in remembered {
            let k = r.trimmingCharacters(in: .whitespacesAndNewlines)
            if !k.isEmpty && !ticked.contains(k) && !isLinkedIn(k) { out.insert(k) }
        }
        return out.sorted()
    }

    /// `evidence.exclude_items`: every remembered unticked id (valid ids only), sorted. An id the build does not
    /// select changes nothing there (the matcher below).
    public static func excludeItems(unticked: Set<String>) -> [String] {
        unticked.filter(validItemID).sorted()
    }

    /// An item is ticked unless the PM unticked its id; an item the preview did not show arrives ticked.
    public static func isTicked(_ itemID: String, unticked: Set<String>) -> Bool { !unticked.contains(itemID) }

    /// The build's items against the PM's unticks, by item id, never by position: which of the selected items are
    /// ticked and unticked, and which unticked ids the build did not select (ignored, kept for the next build).
    public static func match(selected: [String], unticked: Set<String>) -> (ticked: [String], unticked: [String], ignored: [String]) {
        let sel = Set(selected)
        return (selected.filter { !unticked.contains($0) }, selected.filter { unticked.contains($0) },
                unticked.subtracting(sel).sorted())
    }

    /// One tick change, kept in order (newest last) and capped.
    public static func toggled(_ unticked: [String], itemID: String, ticked: Bool) -> [String] {
        var u = unticked.filter { $0 != itemID }
        if !ticked && validItemID(itemID) { u.append(itemID) }
        return Array(u.suffix(maxUnticked))
    }

    /// The sources a series remembers: never a row of the block (the build drops them anyway, spec 9.2).
    public static func memorySources(_ keep: [[String: String]]) -> [[String: String]] {
        keep.filter { !isEvidenceRow(id: $0["id"], type: $0["type"]) }
    }

    /// The choices to remember for the series: nil when there is nothing to remember (so the memory file does not
    /// change for a PM who never touched the block, and never with the flag off).
    public static func remembered(on: Bool, off: Bool, unticked: [String], excludePaths: [String]) -> Choices? {
        guard on else { return nil }
        let c = Choices(off: off ? true : nil, unticked: unticked.isEmpty ? nil : Array(unticked.suffix(maxUnticked)),
                        excludePaths: excludePaths.isEmpty ? nil : excludePaths)
        return c.isEmpty ? nil : c
    }
}

/// The answer of `evidence related --preview --json` (spec 9.2): the readiness and the items the build would select.
public struct EvidencePreview: Equatable {
    public struct Item: Equatable, Identifiable {
        public var itemID: String
        public var n: String
        public var section: String
        public var reason: String
        public var text: String
        public var id: String { itemID }
        public init(itemID: String, n: String, section: String, reason: String, text: String) {
            self.itemID = itemID; self.n = n; self.section = section; self.reason = reason; self.text = text
        }
    }
    public var readiness: EvidenceReadiness
    public var items: [Item]

    public static func parse(_ o: [String: Any]?) -> EvidencePreview? {
        guard let o = o, (o["ok"] as? Bool) == true else { return nil }
        let items: [Item] = ((o["items"] as? [[String: Any]]) ?? []).compactMap { i in
            guard let id = i["item_id"] as? String, EvidencePrep.validItemID(id) else { return nil }
            return Item(itemID: id, n: (i["n"] as? String) ?? "", section: (i["section"] as? String) ?? "",
                        reason: (i["reason"] as? String) ?? "", text: (i["text"] as? String) ?? "")
        }
        var rd = EvidenceReadiness.parse(o["readiness_info"]) ?? EvidenceReadiness(cls: (o["readiness"] as? String) ?? "")
        if rd.cls.isEmpty { rd.cls = (o["readiness"] as? String) ?? "" }
        return EvidencePreview(readiness: rd, items: items)
    }
}

/// The readiness of the store for one selection (spec 8), as the snapshot and the preview carry it.
public struct EvidenceReadiness: Equatable {
    public var cls: String
    public var classes: [String] = []
    public var done: Int?
    public var total: Int?
    public var lastPass: String?
    public var reason: String?
    public var scopeStale = false
    public init(cls: String, classes: [String] = [], done: Int? = nil, total: Int? = nil, lastPass: String? = nil,
                reason: String? = nil, scopeStale: Bool = false) {
        self.cls = cls; self.classes = classes; self.done = done; self.total = total; self.lastPass = lastPass
        self.reason = reason; self.scopeStale = scopeStale
    }

    public static func parse(_ o: Any?) -> EvidenceReadiness? {
        guard let d = o as? [String: Any], let c = d["class"] as? String else { return nil }
        return EvidenceReadiness(cls: c, classes: (d["classes"] as? [String]) ?? [], done: (d["done"] as? NSNumber)?.intValue,
                                 total: (d["total"] as? NSNumber)?.intValue, lastPass: d["last_pass"] as? String,
                                 reason: d["reason"] as? String, scopeStale: (d["scope_stale"] as? Bool) ?? false)
    }
}

/// The snapshot of a build as `evidence related --stem --changes` returns it (spec 7.1, 7.3): loaded with every
/// pending hide, revoke and rejection applied (the loader, never the raw file), plus how many items changed in their
/// files since. The quotes the Sources tab opens come from here, never from the sheet (spec 9.1).
public struct EvidenceSnapshot: Equatable {
    public struct Quote: Equatable {
        public var quote: String
        public var uri: String
        public var lines: String
        public var saidAt: String?
    }
    public struct Item: Equatable {
        public var itemID: String
        public var n: String
        public var reason: String
        public var quotes: [Quote]
    }
    public struct Removed: Equatable {
        public var itemID: String
        public var why: String
    }
    public var stem: String
    public var readiness: EvidenceReadiness
    public var client: String?
    public var truncated: Bool
    public var items: [Item]
    public var removed: [Removed]
    public var changed: Int?

    public static func parse(_ o: [String: Any]?) -> EvidenceSnapshot? {
        guard let o = o, (o["ok"] as? Bool) == true, let s = o["snapshot"] as? [String: Any],
              (s["schema"] as? String) == "pacenote.evidence.snapshot/1" else { return nil }
        let items: [Item] = ((s["items"] as? [[String: Any]]) ?? []).compactMap { i in
            guard let id = i["item_id"] as? String else { return nil }
            let qs: [Quote] = ((i["quotes"] as? [[String: Any]]) ?? []).compactMap { q in
                guard let t = q["quote"] as? String, !t.isEmpty else { return nil }
                let loc = (q["locator"] as? [String: Any]) ?? [:]
                let ln = ((loc["lines"] as? [NSNumber]) ?? []).map(\.intValue)
                let lines = ln.count == 2 ? (ln[0] == ln[1] ? "\(ln[0])" : "\(ln[0])-\(ln[1])") : ""
                return Quote(quote: t, uri: (q["uri"] as? String) ?? "", lines: lines, saidAt: q["said_at"] as? String)
            }
            return Item(itemID: id, n: (i["n"] as? String) ?? "", reason: (i["reason"] as? String) ?? "", quotes: qs)
        }
        let removed: [Removed] = ((s["removed"] as? [[String: Any]]) ?? []).compactMap { r in
            (r["item_id"] as? String).map { Removed(itemID: $0, why: (r["why"] as? String) ?? "") }
        }
        let scope = s["scope"] as? [String: Any]
        return EvidenceSnapshot(stem: (s["stem"] as? String) ?? "",
                                readiness: EvidenceReadiness.parse(s["readiness"]) ?? EvidenceReadiness(cls: ""),
                                client: scope?["client"] as? String,
                                truncated: ((s["budget"] as? [String: Any])?["truncated"] as? Bool) ?? false,
                                items: items, removed: removed, changed: (o["changed"] as? NSNumber)?.intValue)
    }

    /// The quotes of a sheet's item row, read from the snapshot only: the sheet holds no quote, and a row whose item
    /// the snapshot no longer has (removed, hidden, older build) shows none.
    public static func quotes(for source: SheetSource, in snap: EvidenceSnapshot?) -> [Quote] {
        guard let snap = snap, source.type.rawValue == "evidence_item" else { return [] }
        let id = source.itemID ?? (source.id.hasPrefix(EvidencePrep.childPrefix) ? String(source.id.dropFirst(EvidencePrep.childPrefix.count)) : "")
        return snap.items.first { $0.itemID == id }?.quotes ?? []
    }

    /// The snapshot's stem for a sheet base (`.../prep-<stem>`), as the sidecar's `call_stem`.
    public static func stem(base: String) -> String {
        let b = (base as NSString).lastPathComponent
        return b.hasPrefix("prep-") ? String(b.dropFirst(5)) : b
    }
}

/// The texts of the block in Sources and the wizard (spec 8, 9.1), as i18n keys with values.
public enum EvidenceSourcesText {
    public typealias Line = AIStatus.Line

    /// The class code of a `removed` entry's why (the sidecar's WHY map).
    public static func whyCode(_ why: String) -> String {
        switch why {
        case "hidden call": return "hidden"
        case "no longer shared": return "revoked"
        case "file deleted": return "deleted"
        case "you rejected it": return "rejected"
        default: return "unknown"
        }
    }

    /// "Nov 20, 14:10" in the PM's language.
    public static func when(_ iso: String, locale: String = "en", tz: TimeZone = .current) -> String {
        let f = ISO8601DateFormatter()
        let f2 = ISO8601DateFormatter(); f2.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        guard let d = f.date(from: iso) ?? f2.date(from: iso) else { return iso }
        let out = DateFormatter()
        out.locale = Locale(identifier: locale)
        out.timeZone = tz
        out.dateFormat = locale.hasPrefix("uk") ? "d MMM, HH:mm" : "MMM d, HH:mm"
        return out.string(from: d)
    }

    /// The readiness lines of section 8, in its order: one class line (links only wins over partial), partial and
    /// stale both when both hold, then the scope line.
    public static func readiness(_ r: EvidenceReadiness, client: String?, locale: String = "en", tz: TimeZone = .current) -> [Line] {
        switch r.cls {
        case "off": return [Line("ev.src.off")]
        case "unavailable": return [Line("ev.src.unavailable", ["reason": r.reason ?? ""])]
        case "empty": return [Line("ev.src.empty")]
        default: break
        }
        var out: [Line] = []
        let classes = r.classes.isEmpty ? [r.cls] : r.classes
        if classes.contains("links_only") { out.append(Line("ev.src.linksOnly")) }
        else if classes.contains("partial"), let d = r.done, let t = r.total {
            out.append(Line("ev.src.partial", ["done": "\(d)", "total": "\(t)"]))
        }
        if classes.contains("stale") { out.append(Line("ev.src.stale", ["when": when(r.lastPass ?? "", locale: locale, tz: tz)])) }
        if r.scopeStale, let c = client, !c.isEmpty { out.append(Line("ev.src.scope", ["client": c.prefix(1).uppercased() + c.dropFirst()])) }
        return out
    }

    /// The parent row's lines after a build (spec 9.1): readiness, the count, and when they apply "left out", the time
    /// stop, "not saved", "changed" and "removed". `snap` nil: the snapshot could not be read (not saved, the flag
    /// went off); the row then says what the sheet holds.
    public static func parent(snap: EvidenceSnapshot?, parent: SheetSource, children: [SheetSource], locale: String = "en",
                              tz: TimeZone = .current) -> [Line] {
        // S5: the facts the revoke removed from this sheet, read from the sheet (the snapshot may be gone by then)
        let facts: [Line] = (parent.removedFacts ?? 0) > 0
            ? [Line(parent.removedFacts == 1 ? "ev.src.factsRemoved.one" : "ev.src.factsRemoved", ["n": "\(parent.removedFacts ?? 0)"])] : []
        guard let snap = snap else {
            if parent.readiness == "off" { return [Line("ev.src.off")] }
            let used = children.filter { $0.used != .skipped }
            var out: [Line] = []
            if !used.isEmpty { out.append(count(used.count, used.compactMap(\.sizeTokens).reduce(0, +), locale: locale)) }
            out += facts
            out.append(Line("ev.src.notSaved"))
            return out
        }
        var out = readiness(snap.readiness, client: snap.client, locale: locale, tz: tz)
        if ["off", "unavailable", "empty"].contains(snap.readiness.cls) { return out + facts }
        let live = children.filter { c in snap.items.contains { $0.itemID == (c.itemID ?? "") } }
        if !live.isEmpty { out.append(count(live.count, live.compactMap(\.sizeTokens).reduce(0, +), locale: locale)) }
        else if snap.items.isEmpty && snap.removed.isEmpty { out.append(Line("ev.src.none")) }
        if parent.used == .notUsed && !live.isEmpty { out.append(Line("ev.src.leftOut")) }
        if snap.truncated { out.append(Line("ev.src.truncated")) }
        if let c = snap.changed, c > 0 { out.append(Line(c == 1 ? "ev.src.changed.one" : "ev.src.changed", ["n": "\(c)"])) }
        var byWhy: [String: Int] = [:]
        for r in snap.removed { byWhy[whyCode(r.why), default: 0] += 1 }
        for code in ["hidden", "revoked", "deleted", "rejected", "unknown"] {
            guard let n = byWhy[code] else { continue }
            out.append(Line((n == 1 ? "ev.src.removed.one." : "ev.src.removed.") + code, ["n": "\(n)"]))
        }
        out += facts
        if !snap.removed.isEmpty { out.append(Line("ev.src.restored")) }
        return out
    }

    /// The Sources rows of a sheet (spec 9.1): the usual sources in order, and with the flag on the block's parent and
    /// its items. With the flag off there is no block row at all (a sheet built while it was on shows none, and the
    /// row never asks the CLI for its snapshot).
    public static func rows(_ sources: [SheetSource], on: Bool) -> (plain: [SheetSource], parent: SheetSource?, children: [SheetSource]) {
        let plain = sources.filter { !EvidencePrep.isEvidenceRow(id: $0.id, type: $0.type.rawValue) }.sorted { $0.n < $1.n }
        guard on, let p = sources.first(where: { $0.id == EvidencePrep.parentID }) else { return (plain, nil, []) }
        return (plain, p, sources.filter { $0.type.rawValue == "evidence_item" }.sorted { $0.n < $1.n })
    }

    /// "9 items, about 3,700 tokens" (in Ukrainian with the Ukrainian group separator).
    public static func count(_ n: Int, _ tokens: Int, locale: String = "en") -> Line {
        let f = NumberFormatter(); f.numberStyle = .decimal
        f.locale = Locale(identifier: locale.hasPrefix("uk") ? "uk_UA" : "en_US")
        let t = f.string(from: NSNumber(value: tokens)) ?? "\(tokens)"
        return Line(n == 1 ? "ev.src.count.one" : "ev.src.count", ["n": "\(n)", "t": t])
    }

    /// The wizard row (spec 9.2): the readiness, then how many items the build would add. PB-430: a preview that ended
    /// without a result (`failed`) no longer says it is looking; without the components (`missing`) it says that.
    public static func wizard(_ p: EvidencePreview?, off: Bool, failed: Bool = false, missing: Bool = false,
                              locale: String = "en", tz: TimeZone = .current) -> [Line] {
        if off { return [Line("ev.wiz.off")] }
        guard let p = p else {
            if missing { return [Line("components.missing")] }
            return [Line(failed ? "ev.wiz.unavailable" : "ev.wiz.checking")]
        }
        var out = readiness(p.readiness, client: nil, locale: locale, tz: tz)
        if ["unavailable", "empty", "off"].contains(p.readiness.cls) { return out }
        out.append(p.items.isEmpty ? Line("ev.src.none") : Line(p.items.count == 1 ? "ev.wiz.items.one" : "ev.wiz.items", ["n": "\(p.items.count)"]))
        return out
    }
}

/// Turning the flag off in Settings (spec 7.2): every project's `snapshots/<uid>/` folder goes, and nothing else (the
/// ledger, the stores, the app's request lists and the Tracker snapshots stay).
public enum EvidenceSnapshots {
    public static func dir(support: String) -> String {
        ((support as NSString).appendingPathComponent("evidence") as NSString).appendingPathComponent("snapshots")
    }

    /// The folders to remove: each entry of `<support>/evidence/snapshots/` (projects of the registry or not).
    public static func removalPaths(support: String, listing: [String]) -> [String] {
        let d = dir(support: support)
        return listing.filter { !$0.isEmpty && $0 != "." && $0 != ".." && !$0.contains("/") }
            .sorted().map { (d as NSString).appendingPathComponent($0) }
    }
}
