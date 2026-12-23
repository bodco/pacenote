import Foundation

/// PB-323 (PWA writes W2, spec 2.4, 2.5): a note typed on the phone after a call is a row on the server until this Mac
/// takes it. The Mac appends it once to the call's notes (`<stem>.notes.md`), marked "From your phone, <time>", and then
/// confirms it; after that the Mac owns it (it is an ordinary part of the notes file, in every storage mode: M1 keeps
/// it in the local file, M2 and M3 send it with the next upload of the notes).
///
/// Wire contract (the server card PB-29-W2-SRV implements it; see docs/specs/PB-29-pwa.md):
///   GET  /v1/calls/{id}/phone-notes?org_id=..&device=D  -> {"notes": [{"id", "text", "created_at"}]}
///        the notes not yet confirmed that no other device has claimed (D's own claims included); 404 or 503 = none
///   POST /v1/calls/{id}/phone-notes/claim   {"ids": [...], "device": D} -> {"claimed": [ids]}   (first device wins)
///   POST /v1/calls/{id}/phone-notes/confirm {"ids": [...], "device": D} -> 200; M1: the row is deleted, M2 and M3: it
///        stops being listed
/// The order on the Mac is claim, append (durable), record in the ledger, confirm. A crash between any two steps
/// repeats safely: the ledger and the id marker inside the notes file say "already appended", so the repeat only confirms.
///
/// Pure rules here (CoreChecks); the network and the file work are in CallSyncService.
public enum PhoneNotes {
    public struct Note: Equatable {
        public var id: String
        public var text: String
        public var at: String          // the server's created_at, as sent
        public init(id: String, text: String, at: String = "") { self.id = id; self.text = text; self.at = at }
    }

    /// What this Mac has taken from the phone, kept in `<stem>.phone-notes.json`: the server id and the text, so a
    /// repeat never appends twice and a rewrite of the notes can bring the notes back (`restore`).
    public struct Ledger: Codable, Equatable {
        public var taken: [Note.Stored] = []
        public init(taken: [Note.Stored] = []) { self.taken = taken }
        public func has(_ id: String) -> Bool { taken.contains { $0.id == id } }
    }

    public static let maxTextLength = 8000
    public static let maxPerRead = 50

    // MARK: wire

    public static func listPath(callID: String, orgID: String, device: String) -> String {
        let q = CallSync.orgQuery(orgID)
        return "/v1/calls/" + callID + "/phone-notes" + q + (q.isEmpty ? "?" : "&") + "device=" + enc(device)
    }
    public static func claimPath(callID: String, orgID: String) -> String { "/v1/calls/" + callID + "/phone-notes/claim" + CallSync.orgQuery(orgID) }
    public static func confirmPath(callID: String, orgID: String) -> String { "/v1/calls/" + callID + "/phone-notes/confirm" + CallSync.orgQuery(orgID) }

    private static func enc(_ s: String) -> String {
        var allowed = CharacterSet.alphanumerics; allowed.insert(charactersIn: "-_.~")
        return s.addingPercentEncoding(withAllowedCharacters: allowed) ?? s
    }

    public static func body(ids: [String], device: String) -> Data { CallSync.json(["ids": ids, "device": device]) }

    /// `{"notes": [...]}`; nil when it is not that. A row with no usable id or text is skipped, an id seen twice counts
    /// once, and the text is cut at `maxTextLength` (the server's own limit is the same).
    public static func parse(_ d: Data) -> [Note]? {
        guard let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], let rows = o["notes"] as? [[String: Any]] else { return nil }
        var seen = Set<String>(), out: [Note] = []
        for r in rows {
            guard let id = (r["id"] as? String)?.lowercased(), validID(id), seen.insert(id).inserted else { continue }
            let text = ((r["text"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            guard !text.isEmpty else { continue }
            out.append(Note(id: id, text: String(text.prefix(maxTextLength)), at: (r["created_at"] as? String) ?? ""))
            if out.count >= maxPerRead { break }
        }
        return out
    }

    /// `{"claimed": [ids]}`; nil when it is not that.
    public static func claimed(_ d: Data) -> Set<String>? {
        guard let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], let ids = o["claimed"] as? [String] else { return nil }
        return Set(ids.map { $0.lowercased() })
    }

    /// Ids are the server's (uuid-like); anything else never reaches a file.
    public static func validID(_ s: String) -> Bool { s.range(of: "^[a-z0-9_-]{1,64}$", options: .regularExpression) != nil }

    // MARK: the plan for one read

    public struct Plan: Equatable {
        public var claim: [Note]          // new: claim, then append
        public var confirmOnly: [String]  // already in the ledger or in the file: only confirm
        public var wait: Bool             // the notes file is not there yet (or being written): take nothing now
        public init(claim: [Note] = [], confirmOnly: [String] = [], wait: Bool = false) { self.claim = claim; self.confirmOnly = confirmOnly; self.wait = wait }
    }

    /// `notesText` nil: the AI notes of the call are not written yet. The file is never created from a phone note (the
    /// notes writer skips a call whose file exists), so the note waits on the server until the notes are there.
    public static func plan(_ notes: [Note], ledger: Ledger, notesText: String?, inWork: Bool) -> Plan {
        guard !notes.isEmpty else { return Plan() }
        var claim: [Note] = [], only: [String] = []
        for n in notes {
            if ledger.has(n.id) || (notesText?.contains(marker(n.id)) ?? false) { only.append(n.id) } else { claim.append(n) }
        }
        if (notesText == nil || inWork) && !claim.isEmpty { return Plan(claim: [], confirmOnly: only, wait: true) }
        return Plan(claim: claim, confirmOnly: only, wait: false)
    }

    // MARK: the notes file

    public static func marker(_ id: String) -> String { "<!-- pn-phone-note:" + id + " -->" }

    /// "yyyy-MM-dd HH:mm" in `timeZone`; "" when the server's time cannot be read.
    public static func stamp(_ iso: String, timeZone: TimeZone = .current) -> String {
        let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let g = ISO8601DateFormatter(); g.formatOptions = [.withInternetDateTime]
        guard let d = f.date(from: iso) ?? g.date(from: iso) else { return "" }
        let o = DateFormatter(); o.calendar = Calendar(identifier: .gregorian); o.locale = Locale(identifier: "en_US_POSIX")
        o.timeZone = timeZone; o.dateFormat = "yyyy-MM-dd HH:mm"
        return o.string(from: d)
    }

    /// One block of the notes file: a `## From your phone, <time>` section, the id marker, the text. `withTime` and
    /// `plain` are the interface language's two texts ("From your phone, {time}" and "From your phone").
    /// A line of the note that starts like a heading, a "Coverage:" line or a comment is made plain, so the note can
    /// neither open a section of its own nor close the marker.
    public static func block(_ n: Note, withTime: String, plain: String, timeZone: TimeZone = .current) -> String {
        let t = stamp(n.at, timeZone: timeZone)
        let head = t.isEmpty ? plain : withTime.replacingOccurrences(of: "{time}", with: t)
        let body = n.text.replacingOccurrences(of: "<!--", with: "< !--").replacingOccurrences(of: "-->", with: "-- >")
            .replacingOccurrences(of: "\r\n", with: "\n")
            .split(separator: "\n", omittingEmptySubsequences: false).map { raw -> String in
                let l = String(raw)
                let lead = l.drop { $0 == " " || $0 == "\t" }
                return (lead.hasPrefix("#") || lead.hasPrefix("Coverage: ")) ? "\\" + lead : l
            }.joined(separator: "\n")
        return "## " + head.replacingOccurrences(of: "\n", with: " ") + "\n" + marker(n.id) + "\n" + body + "\n"
    }

    /// The notes with the blocks added at the end, a blank line before each. The text before them is kept byte for byte.
    public static func appended(_ notesText: String, blocks: [String]) -> String {
        guard !blocks.isEmpty else { return notesText }
        var out = notesText
        if !out.hasSuffix("\n") { out += "\n" }
        for b in blocks { out += "\n" + b }
        return out
    }

    /// The ledger's notes that are in the notes file now (the snapshot taken when a rewrite starts).
    public static func present(in notesText: String, ledger: Ledger) -> Set<String> {
        Set(ledger.taken.map(\.id).filter { notesText.contains(marker($0)) })
    }

    /// A rewrite of the notes (speakers changed, Regenerate) writes the file again; the phone notes the Mac took are
    /// put back from the ledger, only those that were in the file when the rewrite started (`only`): a note the person
    /// deleted by hand stays deleted. Nil when none is missing.
    public static func restored(_ notesText: String, ledger: Ledger, only: Set<String>, withTime: String, plain: String, timeZone: TimeZone = .current) -> String? {
        let missing = ledger.taken.filter { only.contains($0.id) && !notesText.contains(marker($0.id)) }
        guard !missing.isEmpty else { return nil }
        return appended(notesText, blocks: missing.map { block(Note(id: $0.id, text: $0.text, at: $0.at), withTime: withTime, plain: plain, timeZone: timeZone) })
    }

    public static func ledgerPath(transcript t: String) -> String { CallLayout.sidecar(CallSync.stem(t), ".phone-notes.json") }

    /// A missing or damaged file is an empty ledger: the id markers inside the notes file still stop a second append, and
    /// a note already confirmed is never listed again, so a lost ledger can only lose the "put back after a rewrite".
    public static func readLedger(_ path: String) -> Ledger {
        FileManager.default.contents(atPath: path).flatMap { try? JSONDecoder().decode(Ledger.self, from: $0) } ?? Ledger()
    }

    public static func add(_ notes: [Note], to l: Ledger) -> Ledger {
        var out = l
        for n in notes where !out.has(n.id) { out.taken.append(Note.Stored(id: n.id, text: n.text, at: n.at)) }
        return out
    }

    // MARK: calls to read again later (criterion 5)

    /// A call of mine that changed on the server but is not on this Mac yet (or whose notes are not written yet) is
    /// remembered by id, with the organization to ask in, so a later pull reads it once it is here. At most `cap`.
    public static let cap = 200

    public static func remember(_ pending: [String: String], page: CallSync.SyncPage, me: String, known: Set<String>, orgQuery: String) -> [String: String] {
        var out = pending
        for c in page.changed where !me.isEmpty && c.ownerID == me.lowercased() && !known.contains(c.id) { out[c.id] = orgQuery }
        for id in page.deleted { out[id] = nil }
        return trimmed(out)
    }

    /// The remembered calls this Mac has now.
    public static func due(_ pending: [String: String], known: Set<String>) -> [(id: String, org: String)] {
        pending.filter { known.contains($0.key) }.sorted { $0.key < $1.key }.map { (id: $0.key, org: $0.value) }
    }

    public static func trimmed(_ p: [String: String]) -> [String: String] {
        p.count <= cap ? p : Dictionary(uniqueKeysWithValues: p.sorted { $0.key < $1.key }.prefix(cap).map { ($0.key, $0.value) })
    }
}

public extension PhoneNotes.Note {
    /// The ledger's copy of a note.
    struct Stored: Codable, Equatable {
        public var id: String
        public var text: String
        public var at: String
        public init(id: String, text: String, at: String) { self.id = id; self.text = text; self.at = at }
    }
}
