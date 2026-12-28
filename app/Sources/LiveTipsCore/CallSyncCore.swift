import CryptoKit
import Foundation

/// 0.12.0 (B8b, server ADR 8 and 9): what a call sends to the Pacenote server and how the Mac remembers it.
/// Only what D27 allows: metadata, the call notes as the summary, decisions, tasks, the Meeting Sheet and Drive links;
/// since 0.13.0 the consent record and the call's numbers; since PB-15 A14 the call analysis part at the organization's
/// lead-view level (CallAnalysisSync: scores, and capped evidence text only for a qualifying call). Never audio, video, the transcript, speaker names from the
/// transcript, participants' emails or tip texts. The Mac stays the source of
/// truth: every request replaces the server's copy, and a part is sent again only when its body changed.
/// Off by default: a project sends nothing until its "Sync to Pacenote server" is on (owner, 2026-11-15).
public enum CallSync {
    /// <stem>.sync.json next to the transcript.
    public struct State: Codable, Equatable {
        public var schema = 1
        public var callID = ""              // the server's id of the call
        public var clientCallID = ""
        public var version = ""             // the call row's version (ETag)
        public var hashes: [String: String] = [:]   // part ("call", "summary", ...) -> hash of the body last accepted
        public var meta: [String: String] = [:]     // call_type, audience, language: kept when the call ends
        public var skip = false             // Don't sync this call
        public var deletedElsewhere = false // the server answered 410: deleted on another device, never re-sent by itself
        public var removed = false          // 0.12.1: "Delete from server" on this Mac; never re-sent (the server keeps a tombstone)
        public var error = ""
        public var syncedAt: Date?
        /// 0.17.0 (B6b, D36): the organization the call belongs to on the server ("" before 0.17.0: the personal one).
        public var orgID = ""
        /// 0.34.2: the account the call belongs to ("" in a state from before, see CallOwner). Only that account syncs it.
        public var ownerID = ""
        /// 0.17.0 (D36): the PM marked the call private (a manager sees only that it happened and how long); and
        /// whether the server has it private (a private call stays private when the organization turns them off).
        public var isPrivate = false
        public var serverPrivate = false
        /// 0.17.0 (server 0.7.0, D40): decisions, tasks, risks -> item key (CallSync.itemKey) -> the item's stable id and
        /// the rev the server last answered. Sent with every PUT so a colleague's change in the project registers survives.
        public var items: [String: [String: ItemRef]] = [:]
        /// PB-15 A14 (6.5): the `rev` the server answered for the call's `analysis` part, sent back as `base_rev` on the
        /// next write; nil before the first accepted write.
        public var analysisRev: Int?
        /// PB-15 A15 (6.5, CallAnalysisRevoke): the policy epoch of the `/v1/me` block and the call's privacy last seen
        /// with the part; a change sends the part anew. `analysisHeld`: the hash of a body the server refused (409
        /// `analysis_off`, a `stale` it may not override), not sent again until the body, epoch or privacy changes.
        /// `analysisScoresOnly`: the server refused text for this call (409 `analysis_text_off`), until the epoch changes.
        public var analysisEpoch: Int?
        public var analysisPrivate = false
        public var analysisHeld: String?
        public var analysisScoresOnly = false
        /// PB-15 A15: the run id the server refused as `stale` (its run newer, or the analysis removed there): that run is
        /// never sent again, whatever the epoch or level.
        public var analysisRefusedRun: String?
        public init() {}

        /// PB-15 A15: the server's side of the analysis part is unknown again (the call deleted from the server, moved to
        /// another organization, sent anew).
        public mutating func forgetAnalysisServer() {
            analysisRev = nil; analysisEpoch = nil; analysisHeld = nil; analysisScoresOnly = false; analysisRefusedRun = nil
        }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            func s(_ k: CodingKeys) -> String { (try? c.decodeIfPresent(String.self, forKey: k)) ?? nil ?? "" }
            schema = (try? c.decodeIfPresent(Int.self, forKey: .schema)) ?? nil ?? 1
            callID = s(.callID); clientCallID = s(.clientCallID); version = s(.version); error = s(.error)
            hashes = (try? c.decodeIfPresent([String: String].self, forKey: .hashes)) ?? nil ?? [:]
            meta = (try? c.decodeIfPresent([String: String].self, forKey: .meta)) ?? nil ?? [:]
            skip = (try? c.decodeIfPresent(Bool.self, forKey: .skip)) ?? nil ?? false
            deletedElsewhere = (try? c.decodeIfPresent(Bool.self, forKey: .deletedElsewhere)) ?? nil ?? false
            removed = (try? c.decodeIfPresent(Bool.self, forKey: .removed)) ?? nil ?? false
            syncedAt = (try? c.decodeIfPresent(Date.self, forKey: .syncedAt)) ?? nil
            orgID = s(.orgID); ownerID = s(.ownerID)
            isPrivate = (try? c.decodeIfPresent(Bool.self, forKey: .isPrivate)) ?? nil ?? false
            serverPrivate = (try? c.decodeIfPresent(Bool.self, forKey: .serverPrivate)) ?? nil ?? false
            items = (try? c.decodeIfPresent([String: [String: ItemRef]].self, forKey: .items)) ?? nil ?? [:]
            analysisRev = (try? c.decodeIfPresent(Int.self, forKey: .analysisRev)) ?? nil
            analysisEpoch = (try? c.decodeIfPresent(Int.self, forKey: .analysisEpoch)) ?? nil
            analysisPrivate = (try? c.decodeIfPresent(Bool.self, forKey: .analysisPrivate)) ?? nil ?? false
            analysisHeld = (try? c.decodeIfPresent(String.self, forKey: .analysisHeld)) ?? nil
            analysisScoresOnly = (try? c.decodeIfPresent(Bool.self, forKey: .analysisScoresOnly)) ?? nil ?? false
            analysisRefusedRun = (try? c.decodeIfPresent(String.self, forKey: .analysisRefusedRun)) ?? nil
        }

        /// nil when there is no state yet, and also when it could not be read (see `read` for the difference).
        public static func load(_ path: String) -> State? {
            if case .state(let s) = read(path) { return s }
            return nil
        }

        /// PB-164 (fix round 4): what is on disk. `missing` only when the file is not there; a file that is there but
        /// cannot be read now (Drive or iCloud syncing it, no permission) or does not decode is `failed`, and then
        /// nothing writes over it and nothing is sent.
        public enum ReadResult { case missing, state(State), failed }

        public static func read(_ path: String) -> ReadResult { readTelling(path).result }

        /// PB-164 (fix round 6): one read that also tells a damaged file (read, but never decodes) from one not
        /// readable now (a cloud folder syncing it); both are `.failed`. The pull holds its cursors only for the second.
        public static func readTelling(_ path: String) -> (result: ReadResult, damaged: Bool) {
            do {
                let d = try Data(contentsOf: URL(fileURLWithPath: path))
                let dec = JSONDecoder(); dec.dateDecodingStrategy = .iso8601
                guard let s = try? dec.decode(State.self, from: d) else { return (.failed, true) }
                return (.state(s), false)
            } catch let e as NSError where e.domain == NSCocoaErrorDomain && e.code == NSFileReadNoSuchFileError {
                return (.missing, false)
            } catch let e as NSError where e.domain == NSPOSIXErrorDomain && e.code == Int(ENOENT) {
                return (.missing, false)
            } catch {
                return (.failed, false)
            }
        }

        /// PB-164 (fix round 3): false when the file could not be written (the caller shows it instead of a saved state).
        @discardableResult
        public func save(_ path: String) -> Bool {
            let enc = JSONEncoder(); enc.outputFormatting = [.prettyPrinted, .sortedKeys]; enc.dateEncodingStrategy = .iso8601
            guard let d = try? enc.encode(self) else { return false }
            do { try d.write(to: URL(fileURLWithPath: path), options: .atomic); return true } catch { return false }
        }

        /// PB-164 (fix round 3): a sync (or a pull, or a delete) holds its copy of the state across network waits. The
        /// PM's own choices made meanwhile (Private, Don't sync) and the call's details written at its end are taken
        /// from the file as it is now; everything else is what the sync learned.
        public func keepingUserChoices(from latest: State?) -> State {
            guard let latest else { return self }
            var o = self
            if o.isPrivate != latest.isPrivate {
                o.isPrivate = latest.isPrivate
                if !latest.isPrivate, o.error.lowercased().contains("private") { o.error = "" }
            }
            o.skip = latest.skip
            if o.ownerID.isEmpty { o.ownerID = latest.ownerID }
            o.meta = latest.meta.merging(o.meta) { disk, _ in disk }
            return o
        }
    }

    /// PB-164 (fix round 3): every read-change-write of a call's sync state runs on this one serial queue, so a
    /// toggle and the end of a sync never overwrite each other.
    public static let stateQueue = DispatchQueue(label: "pacenote.callsync.state", qos: .userInitiated)

    /// Reads the state now on disk, applies `change`, writes it. Returns the saved state, or nil (with the state as it
    /// stays on disk) when the write failed. PB-164 (fix round 4): a state that is there but cannot be read is never
    /// replaced by a blank one: nothing is written and saved and onDisk are both nil. Call on `stateQueue`.
    public static func update(_ path: String, _ change: (inout State) -> Void) -> (saved: State?, onDisk: State?) {
        let disk: State?
        switch State.read(path) {
        case .failed: return (nil, nil)
        case .missing: disk = nil
        case .state(let s): disk = s
        }
        var st = disk ?? State()
        change(&st)
        return st.save(path) ? (st, st) : (nil, disk)
    }

    /// The end of a sync: its state with the PM's latest choices from disk (keepingUserChoices), written. Returns the
    /// saved state and whether the PM's choices changed while the sync ran (then it runs again); saved is nil when the
    /// write failed. PB-164 (fix round 4): when the file on disk cannot be read the PM's choices are unknown, so the
    /// file is kept as it is (saved nil, nothing sent again). Call on `stateQueue`.
    public static func commit(_ st: State, path: String, started: State) -> (saved: State?, choicesChanged: Bool) {
        let latest: State?
        switch State.read(path) {
        case .failed: return (nil, false)
        case .missing: latest = nil
        case .state(let s): latest = s
        }
        let merged = st.keepingUserChoices(from: latest)
        let changed = merged.isPrivate != started.isPrivate || merged.skip != started.skip
        return (merged.save(path) ? merged : nil, changed)
    }

    /// PB-164 (fix round 4): asked before every request of a sync. The request goes only when the state on disk is
    /// readable and the PM's choices are still the ones the sync builds its bodies with: Don't sync off, the same
    /// Private, not deleted from the server. Otherwise the sync stops; CallSync.commit then keeps the new choice and
    /// the call is sent again with it (or not at all with Don't sync on). Call on `stateQueue`.
    public static func mayKeepSending(_ path: String, isPrivate: Bool) -> Bool {
        switch State.read(path) {
        case .failed: return false
        case .missing: return true
        case .state(let s): return !s.skip && !s.removed && !s.deletedElsewhere && s.isPrivate == isPrivate
        }
    }

    /// PB-164 (fix round 4): one sync's part requests in order, each sent only while `allowed` says the PM's choices
    /// still hold. `send` returns false to stop (a server error). Returns the names sent. The sync service sends the
    /// changed parts through it; its call row goes before them behind the same `allowed` check.
    public static func sendInOrder(_ names: [String], allowed: () async -> Bool,
                                   send: (String) async throws -> Bool) async rethrows -> [String] {
        var sent: [String] = []
        for n in names {
            guard await allowed() else { break }
            sent.append(n)
            guard try await send(n) else { break }
        }
        return sent
    }

    /// PB-164 (fix round 6): one authorized request with one token refresh and one retry on 401. `allowed` is asked
    /// after every token (a refresh can wait on the network) and right before each send, so a Private or Don't sync
    /// change made meanwhile stops also the retry. Returns nil when `allowed` said no (nothing more was sent).
    public static func authorizedSend<R>(token: () async throws -> String, dropToken: () -> Void, allowed: () async -> Bool,
                                         send: (String) async throws -> (R, Int)) async throws -> (R, Int)? {
        let tok = try await token()
        guard await allowed() else { return nil }
        let r = try await send(tok)
        guard r.1 == 401 else { return r }
        dropToken()
        let again = try await token()
        guard await allowed() else { return nil }
        return try await send(again)
    }

    /// 0.17.0 (server 0.7.0, D40): an item's id on the server (a UUID made on this Mac) and the last rev it answered.
    public struct ItemRef: Codable, Equatable {
        public var id: String
        public var rev: Int?
        /// 0.17.0 (contract 9, block 2): what a colleague set in the project registers, kept so the next PUT sends it
        /// back instead of the app's default: a decision's or risk's status (the Mac keeps none), and the server's name
        /// for me on a task given to me (so `owner_user_id` survives). nil when nobody changed them.
        public var status: String?
        public var assignee: String?
        /// PB-325 (W3): the commitments register item a task came from. A text edited on this Mac moves a task to a new
        /// key; the register id finds the item again, so its id and rev go with the edit (the server then decides by rev).
        public var cid: String?
        public init(id: String, rev: Int? = nil, status: String? = nil, assignee: String? = nil, cid: String? = nil) {
            self.id = id; self.rev = rev; self.status = status; self.assignee = assignee; self.cid = cid
        }
    }

    /// The parts whose items carry a stable id and rev (B6b contract 9).
    public static let itemParts: Set<String> = ["decisions", "tasks", "risks"]

    /// The key that finds an item's id again: its text, case and spacing ignored. An edited text is a new item.
    public static func itemKey(_ text: String) -> String {
        text.lowercased().split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    }

    /// The rows with their stable `id` (known ones kept, new ones get a fresh UUID); the same text twice gets "#2".
    /// The body without revs decides whether the part changed, so a new rev alone never sends it again.
    public static func withIDs(_ rows: [[String: Any]], part: String, state: State,
                               newID: () -> String = { UUID().uuidString.lowercased() }) -> [[String: Any]] {
        let known = state.items[part] ?? [:]
        var seen: [String: Int] = [:]
        let keys: [String] = rows.map { r in
            let base = itemKey(r["text"] as? String ?? "")
            seen[base, default: 0] += 1
            return seen[base]! > 1 ? base + "#\(seen[base]!)" : base
        }
        // PB-325 (W3): a task whose text was edited here has no item under its new key; its register id finds the old one,
        // unless another row holds that key's item by its text
        let heldByText = Set(keys.filter { known[$0] != nil })
        var claimed = Set<String>()
        var refs = keys
        for (n, r) in rows.enumerated() where known[keys[n]] == nil {
            if let cid = r["_cid"] as? String, !cid.isEmpty,
               let k = known.first(where: { $0.value.cid == cid && !heldByText.contains($0.key) && !claimed.contains($0.key) })?.key {
                refs[n] = k; claimed.insert(k)
            }
        }
        // PB-325 (W3): an item with no register id (a decision, a risk, a task of a state file from before this build)
        // whose text was edited here: exactly one row is new and exactly one held item is gone, so it is that item's edit.
        // Only an add or only a delete leaves nothing to pair. An item with another register id is never paired.
        let unmatched = rows.indices.filter { known[refs[$0]] == nil }
        let gone = known.keys.filter { !heldByText.contains($0) && !claimed.contains($0) }
        if unmatched.count == 1, gone.count == 1, let n = unmatched.first, let k = gone.first {
            let rowCID = (rows[n]["_cid"] as? String) ?? ""
            if rowCID.isEmpty || known[k]?.cid == nil || known[k]?.cid == rowCID { refs[n] = k }
        }
        return rows.enumerated().map { n, r in
            var o = r
            o["id"] = known[refs[n]]?.id ?? newID()
            o["_key"] = keys[n]
            o["_ref"] = refs[n]
            return o
        }
    }

    /// What goes to the server: the rows with ids and the rev last seen (B6b contract 9), without the local key.
    public static func withRevs(_ rows: [[String: Any]], part: String, state: State) -> [[String: Any]] {
        let known = state.items[part] ?? [:]
        return rows.map { r in
            let key = r["_ref"] as? String ?? r["_key"] as? String ?? ""      // PB-325: the key the item is held under
            let mine = (r["_mine"] as? Bool) == true
            var o = stripKeys([r])[0]
            if let rev = known[key]?.rev, rev >= 1 { o["rev"] = rev }
            // 0.17.0 (block 2): a colleague's status of a decision or risk goes back as it is (the Mac keeps none), and
            // a task given to me keeps the server's name for me
            if part != "tasks", let st = known[key]?.status, !st.isEmpty { o["status"] = st }
            if part == "tasks", mine, let a = known[key]?.assignee, !a.isEmpty { o["assignee"] = a }
            return o
        }
    }

    /// The rows without the local keys ("_key", "_cid", "_mine"), for the change hash.
    public static func stripKeys(_ rows: [[String: Any]]) -> [[String: Any]] {
        rows.map { $0.filter { !$0.key.hasPrefix("_") } }
    }

    /// After a 200: remember each sent item's id and the rev in the answer `{"count", "items": [{"id", "rev"}]}`.
    /// An item missing from the answer (a lead deleted it in the registers) keeps its id, so the server keeps skipping
    /// it; a server before 0.7.0 answers without items and the ids stay without a rev. Items no longer sent are dropped.
    /// PB-321 (fix round 1): the server answers its own current rev whether it took this Mac's values (rev sent + 1) or
    /// kept a newer change of its own (the phone, a colleague: the rev sent was older). An answer ahead of the rev sent
    /// therefore proves nothing: the rev sent is kept and the result is true, so the caller reads the call again
    /// (`GET /v1/calls/{id}` and the pull's merge) and takes the server's values with their rev. An answer at the rev
    /// sent, and the first rev of an item this Mac had no rev for, are taken as before.
    @discardableResult
    public static func rememberItems(_ rows: [[String: Any]], part: String, response: Data, state: inout State) -> Bool {
        let o = (try? JSONSerialization.jsonObject(with: response)) as? [String: Any] ?? [:]
        var revs: [String: Int] = [:]
        for i in (o["items"] as? [[String: Any]]) ?? [] {
            if let id = (i["id"] as? String)?.lowercased(), let r = i["rev"] as? Int { revs[id] = r }
        }
        let old = state.items[part] ?? [:]
        var next: [String: ItemRef] = [:], ahead = false
        for r in rows {
            guard let key = r["_key"] as? String, let id = r["id"] as? String else { continue }
            let held = r["_ref"] as? String ?? key      // PB-325: an item found by its register id is held under its old key
            let same = old[held]?.id == id
            var rev = revs[id.lowercased()] ?? (same ? old[held]?.rev : nil)
            if same, let answer = revs[id.lowercased()], let had = old[held]?.rev, answer > had { rev = had; ahead = true }
            let cid = (r["_cid"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? (same ? old[held]?.cid : nil)
            next[key] = ItemRef(id: id, rev: rev, status: same ? old[held]?.status : nil, assignee: same ? old[held]?.assignee : nil, cid: cid)
        }
        state.items[part] = next.isEmpty ? nil : next
        return ahead
    }

    public static func stem(_ transcript: String) -> String { transcript.hasSuffix(".md") ? String(transcript.dropLast(3)) : transcript }
    public static func statePath(transcript t: String) -> String { CallLayout.sidecar(stem(t), ".sync.json") }
    public static func sheetPath(transcript t: String) -> String { CallLayout.sidecar(stem(t), ".sheet.json") }

    /// PB-130: the call's duration for the server. A continued call sends its recorded time (the parts without the gaps,
    /// kept in CallHistory so every later sync sends the same); any other call keeps today's first-to-last-line span.
    public static func durationS(recordedSeconds: Double?, minutes: Double?, start: Date, end: Date?) -> Int {
        if let r = recordedSeconds { return Int(r.rounded()) }
        return minutes.map { Int($0 * 60) } ?? end.map { Int($0.timeIntervalSince(start)) } ?? 0
    }

    /// "<device>-<file stem>": the same call from two Macs stays two calls, a repeat from one Mac stays one.
    public static func clientCallID(device: String, transcript: String) -> String {
        let base = ((stem(transcript) as NSString).lastPathComponent)
        let raw = device.prefix(36) + "-" + base
        let clean = raw.unicodeScalars.map { ($0.isASCII && CharacterSet.alphanumerics.contains($0)) || "._-".unicodeScalars.contains($0) ? Character($0) : "_" }
        return String(String(clean).prefix(200))
    }

    /// A project's local slug as the server takes it (letters, digits, dot, dash, underscore).
    public static func localSlug(_ slug: String) -> String {
        let s = String(slug.unicodeScalars.map { $0.isASCII && (CharacterSet.alphanumerics.contains($0) || "._-".unicodeScalars.contains($0)) ? Character($0) : "-" })
        return String((s.isEmpty ? "project" : s).prefix(100))
    }

    public static func json(_ o: Any) -> Data {
        (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys, .withoutEscapingSlashes])) ?? Data()
    }

    public static func hash(_ d: Data) -> String { SHA256.hash(data: d).map { String(format: "%02x", $0) }.joined() }

    static let iso: ISO8601DateFormatter = { let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime]; return f }()

    /// PB-388: the call's calendar event in the state's `meta` (this Mac only): its uid and its start as the key hashes it.
    public static let eventMetaKeys = ["event_uid", "event_start"]

    /// PB-388: what a call keeps of the calendar event it was started from (`uid ?? id` and the start, as the phone
    /// calendar upload takes them); empty without both.
    public static func eventMeta(uid: String?, start: Date?) -> [String: String] {
        guard let u = uid, !u.isEmpty, let s = start else { return [:] }
        return ["event_uid": String(u.prefix(600)), "event_start": iso.string(from: s)]
    }

    /// PB-388: the call's details at its end: the latest wins, except the event kept first (a continued part, a moved or
    /// deleted event never changes it). Half an event is never kept. The same rule as the PC's call_sync.merge_meta.
    public static func mergeMeta(_ old: [String: String], _ new: [String: String]) -> [String: String] {
        var o = old
        for (k, v) in new where !eventMetaKeys.contains(k) && !v.isEmpty { o[k] = v }
        let has = { (m: [String: String]) in eventMetaKeys.allSatisfy { !(m[$0] ?? "").isEmpty } }
        if !has(old), has(new) { for k in eventMetaKeys { o[k] = new[k] } }
        return o
    }

    /// PB-388: the call's event_key, the phone calendar upload's key of its event (PhoneCalendar.eventKey with the same
    /// account id); nil without a kept event or an account id, and for a private project or call.
    public static func eventKey(meta: [String: String], userID: String, privateProject: Bool, privateCall: Bool) -> String? {
        guard !privateProject, !privateCall, !userID.isEmpty, let uid = meta["event_uid"], !uid.isEmpty,
              let s = meta["event_start"], let start = iso.date(from: s) else { return nil }
        return PhoneCalendar.eventKey(userID: userID, sourceKey: uid, start: start)
    }

    /// PUT /v1/calls/{client_call_id}. 0.13.0: with the consent record and the call's numbers. No participants: their
    /// names wait for the lawyer (owner 15.11) and their emails are never sent.
    public static func callBody(projectID: String, title: String, start: Date, durationS: Int, meta: [String: String],
                                appVersion: String, consent: [String: Any]? = nil, analysis: [String: Any]? = nil,
                                orgID: String = "", isPrivate: Bool = false, seriesKey: String? = nil,
                                eventKey: String? = nil) -> [String: Any] {
        func m(_ k: String, _ max: Int) -> String { String((meta[k] ?? "").prefix(max)) }
        var o: [String: Any] = ["project_id": projectID, "title": String(title.prefix(300)), "started_at": iso.string(from: start),
                                "duration_s": max(0, durationS), "call_type": m("call_type", 50), "audience": m("audience", 50),
                                "language": m("language", 10), "app_version": String(appVersion.prefix(40))]
        if let c = consent { o["consent"] = c }
        if let a = analysis { o["analysis"] = a }
        // 0.17.0 (B6b): the call's organization (a server before 0.6.0 never sees the new fields from a personal call)
        if !orgID.isEmpty { o["org_id"] = orgID }
        if isPrivate { o["is_private"] = true }
        // 0.20.0 (B9, server 0.12.0): the series as an opaque HMAC (TeamCalls.seriesKey), never the title or the rule
        if let k = seriesKey, k.range(of: "^[0-9a-f]{64}$", options: .regularExpression) != nil { o["series_key"] = k }
        // PB-388 (server PB-29 4.9): the calendar event the call was held for, as its opaque key only
        if let k = eventKey, PhoneCalendar.Contract.validKey(k) { o["event_key"] = k }
        return o
    }

    /// 0.17.0 (B6b): the query for a call's parts and its delete, so they run in the call's organization; "" keeps
    /// the server's default (the personal organization), as before 0.17.0.
    public static func orgQuery(_ orgID: String) -> String {
        orgID.range(of: "^[0-9A-Fa-f-]{36}$", options: .regularExpression) != nil ? "?org_id=" + orgID : ""
    }

    /// 0.17.0 (B6b): the body of POST /v1/projects in an organization. `orgProjectID`: nil leaves the link as it is (a
    /// personal organization has no organization projects), "" unlinks, an id links (D38).
    public static func projectBody(name: String, slug: String, orgID: String, orgProjectID: String?) -> [String: Any] {
        var o: [String: Any] = ["name": String(name.prefix(200)), "local_slug": localSlug(slug)]
        if !orgID.isEmpty { o["org_id"] = orgID }
        if let l = orgProjectID { o["org_project_id"] = l.isEmpty ? NSNull() : l }
        return o
    }

    /// 0.17.0: the key of a registered project: one server project per account, organization and local slug (the same
    /// slug may live in two organizations, B6b contract 3). The personal organization keeps the old key.
    public static func projectKey(email: String, orgID: String, personal: Bool, slug: String, link: String) -> String {
        (personal || orgID.isEmpty ? email : email + "|" + orgID) + "|" + localSlug(slug) + (link.isEmpty ? "" : "|" + link)
    }

    /// 0.26.4: a 422 for a link to an organization project I am not on (or one that is gone).
    public static func notOnOrgProject(status: Int, problem: String) -> Bool {
        status == 422 && problem.lowercased().contains("invalid fields") && problem.lowercased().contains("org_project_id")
    }

    /// 0.17.0 (D36): a 422 that names the private-calls policy.
    public static func privateRefused(status: Int, problem: String) -> Bool { status == 422 && problem.lowercased().contains("private calls are off") }

    /// 0.13.0 (B8 part 2): the consent record as the server takes it (said, posted, none, unknown; the time when known).
    public static func consent(_ s: CallConsent.State) -> [String: Any] {
        var o: [String: Any] = ["mode": s.mode.rawValue]
        if let at = s.at { o["at"] = iso.string(from: at) }
        return o
    }

    public static func inboxPath(transcript t: String) -> String { CallLayout.sidecar(stem(t), ".inbox.jsonl") }
    public static func sheetCheckPath(transcript t: String) -> String { CallLayout.sidecar(stem(t), ".sheet-check.json") }

    /// 0.13.0 (B8 part 2): the call's numbers, never a text. `tips`: the call's tips files; `inbox`: the window's inbox
    /// (ratings as tip_feedback settings, HELP NOW as the ask "sos"); `talkShare`: the PM's share of the words
    /// (CallMetrics); `sheetCheck`: <stem>.sheet-check.json. Tips shown: tip, fact, answer and card lines, not partial,
    /// not retracted, one per uid. Ratings: the last one per tip; useful = used (a check or Said), not useful = a cross,
    /// partly counts as neither. Sheet topics: the checked questions, hit = answered or partly. nil when there is nothing.
    public static func analysis(tips: String, inbox: String, talkShare: Double?, sheetCheck: Data?) -> [String: Any]? {
        func objects(_ text: String) -> [[String: Any]] {
            text.split(separator: "\n").compactMap { (try? JSONSerialization.jsonObject(with: Data($0.utf8))) as? [String: Any] }
        }
        let t = objects(tips)
        let retracted = Set(t.filter { ($0["kind"] as? String) == "retract" }.compactMap { $0["uid"] as? String })
        var seen = Set<String>(), shown = 0
        for (i, o) in t.enumerated() {
            guard ["tip", "fact", "answer", "card"].contains((o["kind"] as? String) ?? ""), (o["partial"] as? Bool) != true else { continue }
            let uid = (o["uid"] as? String) ?? ""
            if !uid.isEmpty && retracted.contains(uid) { continue }
            let key = uid.isEmpty ? "#\(i)" : uid
            if seen.insert(key).inserted { shown += 1 }
        }
        var verdicts: [String: String] = [:], helpNow = 0
        for o in objects(inbox) {
            if (o["kind"] as? String) == "setting" {
                guard (o["key"] as? String) == "tip_feedback", let v = o["value"] as? String else { continue }
                let parts = v.split(separator: "|", maxSplits: 1, omittingEmptySubsequences: false)
                guard parts.count == 2, ["used", "partly", "not_useful"].contains(String(parts[0])) else { continue }
                var rest = String(parts[1])
                if let r = rest.range(of: "|c=", options: .backwards) { rest = String(rest[..<r.lowerBound]) }
                if let r = rest.range(of: "|r=", options: .backwards) { rest = String(rest[..<r.lowerBound]) }
                verdicts[rest] = String(parts[0])
            } else if o["kind"] == nil, ((o["text"] as? String) ?? "").trimmingCharacters(in: .whitespaces).lowercased() == "sos" {
                helpNow += 1
            }
        }
        var hit = 0, total = 0
        if let d = sheetCheck, let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] {
            let qs = (o["questions"] as? [[String: Any]]) ?? []
            total = qs.count
            hit = qs.filter { ["answered", "partly"].contains(($0["status"] as? String) ?? "") }.count
        }
        if shown == 0, verdicts.isEmpty, helpNow == 0, talkShare == nil, total == 0 { return nil }
        var a: [String: Any] = ["tips_shown": shown, "tips_rated_useful": verdicts.values.filter { $0 == "used" }.count,
                                "tips_not_useful": verdicts.values.filter { $0 == "not_useful" }.count,
                                "ask_now_count": helpNow, "sheet_topics_hit": hit, "sheet_topics_total": total]
        if let r = talkShare { a["talk_ratio_me"] = (min(1, max(0, r)) * 100).rounded() / 100 }
        return a
    }

    /// The call notes (<stem>.notes.md) are the summary; nil without notes.
    public static func summaryBody(notes: String?) -> [String: Any]? {
        guard let n = notes?.trimmingCharacters(in: .whitespacesAndNewlines), !n.isEmpty else { return nil }
        return ["body_md": String(n.prefix(200_000)), "model": "claude-sonnet"]
    }

    public static func decisions(_ n: MeetingNotes.Notes?) -> [[String: Any]] {
        CallLists.decisionItems((n?.decisions ?? []).map { ["t": $0.t, "text": $0.text] }).prefix(200).map { i in
            var o: [String: Any] = ["text": String(i.text.prefix(2000))]
            if !i.by.isEmpty { o["made_by"] = String(i.by.prefix(200)) }
            return o
        }
    }

    /// 0.12.2 (L2): the call's decisions by the one rule (CallLists), so the server shows what the call page shows.
    public static func decisions(_ l: CallLists.Lists) -> [[String: Any]] {
        l.decisionItems.prefix(200).map { i in
            var o: [String: Any] = ["text": String(i.text.prefix(2000))]
            if !i.by.isEmpty { o["made_by"] = String(i.by.prefix(200)) }   // theme pass stage 2 (server: Decision.made_by)
            return o
        }
    }

    /// 0.12.2 (L3): the call's risks by the one rule (CallLists), for PUT /v1/calls/{id}/risks (server 0.4.0).
    public static func risks(_ l: CallLists.Lists) -> [[String: Any]] {
        l.risks.prefix(200).map { ["text": String($0.prefix(2000))] }
    }

    /// 0.12.2 (L3): a server older than 0.4.0 has no risks part (404 or 405): skip it quietly, never treat it as
    /// "the call is gone".
    /// PB-113: the same for the sales part, which a server before the scorecard does not have.
    /// PB-15 A14: and for the call analysis part, which a server before S3 does not have.
    public static func partMissing(_ name: String, status: Int) -> Bool {
        ["risks", "sales", "analysis"].contains(name) && (status == 404 || status == 405)
    }

    /// PB-113 (SX6): <stem>.sales.json, written after a call with Sales on.
    public static func salesPath(transcript t: String) -> String { CallLayout.sidecar(stem(t), ".sales.json") }

    /// PB-113 (SX6): the sales part (SalesScore.teamBody: scores and times, plan vs fact; no quotes since PB-15 A12, no
    /// names, no "what is known"), so a team lead sees the scorecard in the Team tab. nil with Sales off (no file), for a private call or
    /// a file without criteria.
    public static func salesBody(_ data: Data?, isPrivate: Bool) -> [String: Any]? {
        guard !isPrivate, let data, let d = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return nil }
        return SalesScore.teamBody(d)
    }

    /// 0.12.2 (L4): the call's tasks from the commitments register (the store: text, owner, status, due), else by the
    /// one rule (CallLists: notes, live picture, older notes). `me`: the PM's name for "me" items ("" leaves it out).
    /// A due date goes only when it reads as a day (CommitmentRegister.dueDate); a Notion link only when it is one.
    public static func tasks(register: [Commitment], lists: CallLists.Lists, me: String) -> [[String: Any]] {
        let f = DateFormatter(); f.calendar = Calendar(identifier: .gregorian); f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        func row(_ text: String, owner: String, mine: Bool, due: String, from: Date, status: String, notion: String,
                 cid: String = "") -> [String: Any]? {
            let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !t.isEmpty, !MeetingNotes.isNothing(t) else { return nil }
            var o: [String: Any] = ["text": String(t.prefix(2000)), "status": status, "_mine": mine]
            if !cid.isEmpty { o["_cid"] = cid }        // 0.17.0 (block 2): the register item, for a colleague's change
            let who = mine ? me : owner
            if !who.isEmpty { o["assignee"] = String(who.prefix(200)) }
            if !due.isEmpty, let d = CommitmentRegister.dueDate(due, from: from) { o["due_date"] = f.string(from: d) }
            if notion.hasPrefix("https://www.notion.so/") || notion.hasPrefix("https://notion.so/") { o["notion_url"] = notion }
            return o
        }
        if !register.isEmpty {
            return register.prefix(200).compactMap { c in
                row(c.text, owner: c.owner, mine: c.mine, due: c.due, from: c.createdDate ?? Date(),
                    status: ["open", "done", "dropped"].contains(c.status) ? c.status : "open", notion: c.notionPage, cid: c.id)
            }
        }
        return lists.tasks.prefix(200).compactMap { k in
            row(k.text, owner: k.owner, mine: k.mine ?? k.owner.isEmpty, due: "", from: Date(), status: "open", notion: "")
        }
    }

    public static func tasks(_ n: MeetingNotes.Notes?) -> [[String: Any]] {
        (n?.actions ?? []).prefix(200).compactMap { i in
            let t = i.text.trimmingCharacters(in: .whitespaces)
            return MeetingNotes.isNothing(t) ? nil : ["text": String(t.prefix(2000))]
        }
    }

    /// The Meeting Sheet as built for the call, if it is a JSON object under 1 MB.
    public static func sheetBody(_ data: Data?) -> [String: Any]? {
        guard let d = data, d.count < 1_000_000, let raw = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return nil }
        return ["sheet": syncedSheet(raw)]
    }

    /// PB-37: researched website content stays on this Mac. The upload is built from an allowlist of the keys the app's
    /// sheet model knows, so refresh history (top-level `gone_facts`, a fact's `was`) and any later key never go out.
    /// A fact that cites a page of a researched site is left out (its text may repeat the page), and so are the gap
    /// facts that copy it (`about`) and links to it (`conflict_with`, `superseded_by`, a readiness gap), and the meeting
    /// goal when its header fact cites such a page (the AI wrote it); a `web_page` source keeps only its site name and state.
    /// Citations alone are not trusted: a fact the builder marked `from_web` (its model call was given a researched page)
    /// and a fact citing a source the sheet no longer lists stay local too, and the flag itself never goes out.
    static func syncedSheet(_ raw: [String: Any]) -> [String: Any] {
        func only(_ o: [String: Any], _ keys: Set<String>) -> [String: Any] { o.filter { keys.contains($0.key) } }
        let topKeys = Set(MeetingSheet.CodingKeys.allCases.map(\.rawValue))
        // PB-101: a custom block's settings (its instruction, file paths, links and pasted text) stay on this Mac too;
        // its facts go like any block's
        let blockKeys = Set(SheetBlock.CodingKeys.allCases.map(\.rawValue)).subtracting(["verbatim", "custom"])
        let factKeys = Set(SheetFact.CodingKeys.allCases.map(\.rawValue)).subtracting(["from_web"])
        let sourceKeys = Set(SheetSource.CodingKeys.allCases.map(\.rawValue)).subtracting(["read"])   // PB-116: this Mac only
        let webSourceKeys: Set<String> = ["id", "n", "type", "parent", "access", "used"]
        var o = only(raw, topKeys)
        let sources = (o["sources"] as? [[String: Any]]) ?? []
        let web = Set(sources.filter { ($0["type"] as? String) == "web_page" }.compactMap { $0["id"] as? String })
        // PB-101: a custom block's own source (the build marks it with `block`; a folder's files follow the folder) keeps
        // only its id, type and state: its path, link and title stay on this Mac
        var ownCustom = Set(sources.filter { !(($0["block"] as? String) ?? "").isEmpty }.compactMap { $0["id"] as? String })
        ownCustom.formUnion(sources.filter { ownCustom.contains(($0["parent"] as? String) ?? "") }.compactMap { $0["id"] as? String })
        if o["sources"] != nil {
            o["sources"] = sources.map { s -> [String: Any] in
                if ownCustom.contains((s["id"] as? String) ?? "") {
                    var c = only(s, webSourceKeys)
                    c["title"] = ""
                    return c
                }
                guard (s["type"] as? String) == "web_page" else {
                    // a link (also one found on a researched page and taken) goes without its query, fragment or login,
                    // where a token may sit; a title that repeats the link is cut the same way
                    var k = only(s, sourceKeys)
                    if let u = k["uri"] as? String {
                        let bare = bareLink(u)
                        if (k["title"] as? String) == u { k["title"] = bare }
                        k["uri"] = bare
                    }
                    return k
                }
                var w = only(s, webSourceKeys)
                // a title is required: the site name only; the page's own title and its address (a crawled link's path or
                // query may carry a token) stay local
                w["title"] = URLComponents(string: (s["uri"] as? String) ?? "")?.host?.lowercased() ?? ""
                return w
            }
        }
        let known = Set(sources.compactMap { $0["id"] as? String })
        // PB-102, SX3 owner answer 2d: the Postgres sheet copy (the one leads see) never holds a Verbatim block (its copy,
        // pasted text and file path); the block travels only in the owner-only `sheet_md` object, never through this body
        var blocks = ((o["blocks"] as? [[String: Any]]) ?? []).filter { ($0["type"] as? String) != BlockType.verbatim.rawValue }
            .map { only($0, blockKeys) }
        let allFacts = blocks.flatMap { ($0["facts"] as? [[String: Any]]) ?? [] }
        func researched(_ f: [String: Any]) -> Bool {
            (f["from_web"] as? Bool) == true
                || ((f["source_ids"] as? [String]) ?? []).contains(where: { web.contains($0) || !known.contains($0) })
        }
        let fromWeb = Set(allFacts.filter(researched).compactMap { $0["id"] as? String })
        // a readiness gap copies its fact's label and text and points back with `about` (read before the allowlist strips it)
        func copiesWeb(_ f: [String: Any]) -> Bool { fromWeb.contains((f["about"] as? String) ?? "") }
        let dropped = fromWeb.union(allFacts.filter(copiesWeb).compactMap { $0["id"] as? String })
        for bi in blocks.indices {
            guard let facts = blocks[bi]["facts"] as? [[String: Any]] else { continue }
            blocks[bi]["facts"] = facts.compactMap { f -> [String: Any]? in
                if researched(f) || copiesWeb(f) { return nil }
                return only(f, factKeys)
            }
        }
        if !dropped.isEmpty {
            for bi in blocks.indices {
                guard var facts = blocks[bi]["facts"] as? [[String: Any]] else { continue }
                for fi in facts.indices {
                    if let cw = facts[fi]["conflict_with"] as? [String] {
                        let left = cw.filter { !dropped.contains($0) }
                        facts[fi]["conflict_with"] = left
                        if left.isEmpty, facts[fi]["status"] as? String == "conflict" { facts[fi]["status"] = "needs_check" }
                    }
                    if let sb = facts[fi]["superseded_by"] as? String, dropped.contains(sb) { facts[fi]["superseded_by"] = nil }
                }
                blocks[bi]["facts"] = facts
            }
            if var r = o["readiness"] as? [String: Any], let gaps = r["gaps"] as? [[String: Any]] {
                r["gaps"] = gaps.filter { !dropped.contains(($0["fact"] as? String) ?? "") }
                o["readiness"] = r
            }
        }
        if o["blocks"] != nil { o["blocks"] = blocks }
        // the Goal header fact cites the researched pages when the AI wrote the goal from them, so with researched pages the
        // top-level goal goes only next to a kept Goal fact of the same text (a kept old fact says nothing of a new goal)
        if !web.isEmpty || !fromWeb.isEmpty, let g = o["goal"] as? String {
            let hg = blocks.flatMap { ($0["facts"] as? [[String: Any]]) ?? [] }.first { $0["id"] as? String == "f-header-goal" }
            if (hg?["text"] as? String) != g { o.removeValue(forKey: "goal") }
        }
        return o
    }

    /// PB-37: a link as call sync sends it: no query, fragment, user or password (a text that is not a link stays as it is).
    public static func bareLink(_ s: String) -> String {
        guard var c = URLComponents(string: s), c.scheme != nil else { return s }
        c.query = nil; c.fragment = nil; c.user = nil; c.password = nil
        return c.string ?? s
    }

    static func driveID(_ s: String) -> Bool { s.range(of: "^[A-Za-z0-9_-]{10,200}$", options: .regularExpression) != nil }
    static func driveLink(_ s: String) -> Bool {
        s.range(of: "^https://(drive|docs)\\.google\\.com/[^\\s]*$", options: .regularExpression) != nil && s.count <= 500
    }

    /// Links to the recording parts and the transcript copy in Google Drive (links only, never files).
    public static func assets(recording: RecordingMeta?, transcript: DriveTranscriptMeta?) -> [[String: Any]] {
        var out: [[String: Any]] = []
        for p in recording?.parts ?? [] where driveID(p.driveID) && driveLink(p.driveLink) {
            var a: [String: Any] = ["kind": p.kind == "audio" ? "audio" : "video", "drive_file_id": p.driveID,
                                    "web_view_link": p.driveLink, "drive_kind": p.driveKind == "shared_drive" ? "shared_drive" : "my_drive"]
            if driveID(p.driveFolderID) { a["drive_folder_id"] = p.driveFolderID }
            if p.bytes > 0 { a["bytes"] = p.bytes }
            out.append(a)
        }
        if let t = transcript, driveID(t.fileID), driveLink(t.link) {
            var a: [String: Any] = ["kind": "transcript_md", "drive_file_id": t.fileID, "web_view_link": t.link,
                                    "drive_kind": t.kind == "shared_drive" ? "shared_drive" : "my_drive"]
            if driveID(t.folderID) { a["drive_folder_id"] = t.folderID }
            out.append(a)
        }
        return Array(out.prefix(20))
    }

    /// The parts whose body changed since the last accepted send, in the order they go out (the call first).
    public static func changed(_ bodies: [(String, Data)], state: State) -> [(String, Data)] {
        bodies.filter { state.hashes[$0.0] != hash($0.1) }
    }

    /// 0.12.1 (B8): what the call page says about a call's copy on the server.
    public enum Status: Equatable { case syncing, synced(Date), waiting, failed(String), skipped, deletedElsewhere, removed }
    public static func status(_ st: State?, syncing: Bool) -> Status {
        guard let st else { return syncing ? .syncing : .waiting }
        if st.removed { return .removed }
        if st.deletedElsewhere { return .deletedElsewhere }
        if st.skip { return .skipped }
        if syncing { return .syncing }
        if !st.error.isEmpty { return .failed(st.error) }
        if let d = st.syncedAt, !st.callID.isEmpty { return .synced(d) }
        return .waiting
    }

    /// PB-15 A16: the call is still sent by itself: not skipped, not deleted from the server here or elsewhere. The one gate
    /// of the sync queue (CallSyncService.run) and of the who-sees-it line of the Analysis tab.
    public static func sends(_ st: State) -> Bool { !st.skip && !st.removed && !st.deletedElsewhere }

    // PB-122 app-T6 (SX3, spec 1A.1, decision 3, owner answer 8): sync by storage mode. M1 keeps today's per-project
    // toggle and "Don't sync this call". In M2 and M3 sync is always on and neither choice exists.

    /// The mode a project acts in: the stored one while the flag `sx3` is on, M1 while it is off (nothing changes then).
    public static func mode(of p: Project, flagOn: Bool) -> StorageMode { flagOn ? p.storageMode : .local }

    /// Whether the project's calls go to the server: always in M2 and M3, by the project's toggle in M1.
    public static func syncs(_ p: Project, flagOn: Bool) -> Bool { mode(of: p, flagOn: flagOn).onServer || p.serverSync }

    /// Whether the Sync toggle and "Don't sync this call" are offered: M1 only.
    public static func offersSyncChoices(_ mode: StorageMode) -> Bool { !mode.onServer }

    /// Whether `setSkip(skip)` may change anything. Allowing a call again always works; skipping one is M1 only.
    public static func skipAllowed(_ mode: StorageMode, skip: Bool) -> Bool { !skip || offersSyncChoices(mode) }

    /// The call page's "where the call is" key (spec 1A.6).
    public static func whereKey(_ mode: StorageMode) -> String {
        switch mode {
        case .local: return "call.where.local"
        case .server: return "call.where.server"
        case .serverCopy: return "call.where.copy"
        }
    }

    /// The state a call acts on in `mode`: a Don't sync left from M1 does not apply in M2 and M3 (sync is always on).
    public static func effective(_ st: State, mode: StorageMode) -> State {
        guard mode.onServer, st.skip else { return st }
        var s = st; s.skip = false
        return s
    }

    /// 0.12.1: "Delete from server" may be offered: the server has a copy of this call and it is not gone yet.
    public static func canDelete(_ st: State?) -> Bool {
        guard let st else { return false }
        return !st.callID.isEmpty && !st.removed && !st.deletedElsewhere
    }

    /// PB-122 app-T10 (spec 4.5): the call page's quick "Delete from server…" skips the Export first choice, so it is
    /// offered in M1 only. In M2 and M3 the server copy goes through "Delete call…", which asks Export first or Delete
    /// everywhere.
    public static func canQuickDelete(_ st: State?, mode: StorageMode) -> Bool {
        canDelete(st) && !SX3Delete.needsChoice(mode)
    }

    /// 0.12.1: the answer to DELETE /v1/calls/{id}: 204 deleted, 410 already deleted, 404 the server no longer has it.
    /// All three leave the call off the server for good; anything else keeps the state and says why.
    public static func afterDelete(_ st: State, status: Int, problem: String = "") -> (State, String?) {
        guard [200, 204, 404, 410].contains(status) else { return (st, problem.isEmpty ? "HTTP \(status)" : problem) }
        var s = st
        s.removed = true; s.callID = ""; s.version = ""; s.hashes = [:]; s.items = [:]; s.error = ""; s.syncedAt = nil
        s.forgetAnalysisServer()
        return (s, nil)
    }

    /// What a server answer means for the queue.
    public enum Outcome: Equatable { case ok, deletedElsewhere, stop(String), retryLater(String) }
    public static func outcome(status: Int, problem: String = "") -> Outcome {
        switch status {
        case 200, 201: return .ok
        case 410: return .deletedElsewhere
        case 426: return .stop(problem.isEmpty || problem == "HTTP 426" ? PacenoteServer.updateRequiredText : problem)   // PB-122 (8.4)
        case 0, 408, 429, 500...599: return .retryLater(problem.isEmpty ? "HTTP \(status)" : problem)
        default: return .stop(problem.isEmpty ? "HTTP \(status)" : problem)
        }
    }
}
