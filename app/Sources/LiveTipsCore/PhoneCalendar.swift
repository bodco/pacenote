import CryptoKit
import Foundation

/// PB-29 (P1, Mac side; owner 15.12, decisions 2a and 3a of docs/specs/PB-29-pwa.md): the person's own upcoming events,
/// for the phone web app. Owner only. The Mac uploads the events of the calendars the person ticked under Show on my
/// phone (Settings > Integrations > Calendars), the whole set replacing what the server had, and, for an upcoming event
/// that has a prepared Meeting Sheet, that sheet and nothing else (no Verbatim block, no researched pages, no brief).
/// Pure parts here (CoreChecks `phoneCalendarPB29`): the setting, which events go, the only fields that leave the Mac,
/// the event key, when a request is made at all and what a refusal does. The contract with the server is in `Contract`.
public enum PhoneCalendar {

    /// The server contract as the app assumes it (spec 4.8, 4.9, 5.1; names of the paths are the app's, to be matched
    /// with PB-29-P1-SRV at the integration). A server without them answers 404, 405 or 501: nothing is shown, no error.
    public enum Contract {
        public static let eventsPath = "/v1/m/events"                                  // PUT {"events": [...]} replaces the set
        public static func sheetPath(eventKey: String) -> String { "/v1/m/events/" + eventKey + "/sheet" }   // PUT the sheet, DELETE revokes it
    }

    // MARK: the setting (per Pacenote account, off until the person turns it on)

    public static let enabledKey = "phoneCalShareBy"       // [account email: Bool]: the switch, OFF when missing
    public static let calendarsKey = "phoneCalCalendars"   // [account email: [String]]: the ticked calendar keys (opt-in)

    public static func enabled(_ stored: Any?, me: String) -> Bool {
        let m = TeamCalendar.owner(me)
        guard !m.isEmpty else { return false }
        return (stored as? [String: Bool])?[m] ?? false
    }

    public static func storingEnabled(_ on: Bool, me: String, into stored: Any?) -> [String: Bool] {
        var d = (stored as? [String: Bool]) ?? [:]
        let m = TeamCalendar.owner(me)
        guard !m.isEmpty else { return d }
        d[m] = on ? true : nil
        return d
    }

    /// Where this account's record of what the server holds is kept (the same lowercased owner as the ticks).
    public static func sentKey(_ email: String) -> String { "phoneCalSent." + TeamCalendar.owner(email) }
    public static func sheetsKey(_ email: String) -> String { "phoneCalSheets." + TeamCalendar.owner(email) }

    // MARK: which events go

    /// Back 3 hours, ahead 36 hours: what `CalendarService.events` holds, the same window as the team calendar. Spec 4.8
    /// asks for 7 days ahead; that needs a wider calendar read (EventKit and Google), which Home, Up next and the team
    /// calendar do not share, so it is a follow-up. Widen `aheadWindow` together with that read.
    public static let pastWindow: TimeInterval = 3 * 3600
    public static let aheadWindow: TimeInterval = 36 * 3600

    /// Decision 7a: the project of an event (and the sheet) goes only when the project syncs and its calls are not private
    /// by default (such a call is invisible to the phone, so its preparation is not uploaded either).
    public static func projectGoes(syncs: Bool, privateByDefault: Bool) -> Bool { syncs && !privateByDefault }

    public struct Item: Equatable {
        public var source: TeamCalendar.Source
        public var sourceKey: String          // the calendar's own id of the event (iCalendar UID, else the row id)
        public var projectID: String?         // the server id of the event's project, only when it syncs
        public var mode: StorageMode          // the project's storage mode (M1 `.local` when it has none or the sx3 flag is off)
        public init(source: TeamCalendar.Source, sourceKey: String, projectID: String? = nil, mode: StorageMode = .local) {
            self.source = source; self.sourceKey = sourceKey; self.projectID = projectID; self.mode = mode
        }
    }

    /// PB-122 (SX3, owner 15.12): the phone reads an M2 or M3 project from the SX3 objects on the server (same visibility
    /// rules, no second copy), so the Mac uploads no sheet for it. Only an M1 project (this Mac only) has its upcoming
    /// sheet uploaded here. The event itself (calendar upload, decision 2a) goes in every mode.
    public static func uploadsSheet(mode: StorageMode) -> Bool { !mode.onServer }

    /// An event goes when the switch is on, a calendar it is in is ticked, it is not hidden with Not my call, and it
    /// starts inside the window.
    public static func select(_ rows: [Item], on: Bool, ticked: Set<String>, now: Date) -> [Item] {
        guard on else { return [] }
        return rows.filter {
            TeamCalendar.shares($0.source, ticked: ticked)
                && $0.source.start >= now.addingTimeInterval(-pastWindow) && $0.source.start <= now.addingTimeInterval(aheadWindow)
        }
    }

    // MARK: what leaves the Mac

    /// The only fields of an uploaded event: the five of the team calendar plus the two keys of spec 4.9.
    public static let fields: Set<String> = TeamCalendar.fields.union(["event_key", "project_id"])

    /// An opaque, stable key: the same event keeps it between uploads and on every Mac of the account, and it says
    /// nothing about the event. One per occurrence (the start is in it).
    public static func eventKey(userID: String, sourceKey: String, start: Date) -> String {
        let s = "pn-event|" + userID + "|" + sourceKey + "|" + TeamCalendar.iso.string(from: start)
        return SHA256.hash(data: Data(s.utf8)).prefix(16).map { String(format: "%02x", $0) }.joined()
    }

    public static func key(_ i: Item, userID: String) -> String { eventKey(userID: userID, sourceKey: i.sourceKey, start: i.source.start) }

    public static func event(_ i: Item, userID: String) -> [String: Any] {
        var o = TeamCalendar.event(i.source)
        o["event_key"] = key(i, userID: userID)
        if let p = i.projectID, !p.isEmpty { o["project_id"] = p }
        return o
    }

    /// The body of `PUT Contract.eventsPath`: the whole set, sorted, so the same events make the same bytes.
    public static func body(_ rows: [Item], userID: String) -> Data {
        let evs = rows.map { (key($0, userID: userID), $0) }
            .sorted { ($0.1.source.start, $0.1.source.title, $0.0) < ($1.1.source.start, $1.1.source.title, $1.0) }
            .map { event($0.1, userID: userID) }
        return (try? JSONSerialization.data(withJSONObject: ["events": evs], options: [.sortedKeys])) ?? Data()
    }

    /// The sheet of an upcoming event, as the call sync sends it (`CallSync.sheetBody`: no Verbatim block, no researched
    /// page, no custom block settings), and only when the switch is on, the event is in the uploaded set and its project
    /// syncs (a project id). Never the brief. Nil: nothing is sent.
    public static func sheetBody(_ sheet: Data?, on: Bool, inSet: Bool, projectID: String?) -> Data? {
        guard on, inSet, let p = projectID, !p.isEmpty, let s = CallSync.sheetBody(sheet) else { return nil }
        return CallSync.json(s)
    }

    // MARK: what the server holds, and when a request is made

    public struct Sent: Equatable {
        public var hash: String
        public var at: Double
        public init(hash: String, at: Double) { self.hash = hash; self.at = at }
        public var stored: String { hash + "|" + String(Int(at)) }
        public static func read(_ s: String?) -> Sent? {
            let p = (s ?? "").split(separator: "|", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
            guard p.count == 2, !p[0].isEmpty, let at = Double(p[1]) else { return nil }
            return Sent(hash: p[0], at: at)
        }
    }

    public struct State: Equatable {
        public var sent: Sent?                    // nil: the server holds nothing from here
        public var sheets: [String: String]       // event key -> hash of the sheet the server took
        public var hold: TeamCalendar.Hold?       // a refusal of the events request
        public var sheetHold: TeamCalendar.Hold?  // a refusal of a sheet request, apart: it never holds back the empty set
        public var dropHold: TeamCalendar.Hold?   // a refusal of a sheet revocation, apart again
        public init(sent: Sent? = nil, sheets: [String: String] = [:], hold: TeamCalendar.Hold? = nil, sheetHold: TeamCalendar.Hold? = nil,
                    dropHold: TeamCalendar.Hold? = nil) {
            self.sent = sent; self.sheets = sheets; self.hold = hold; self.sheetHold = sheetHold; self.dropHold = dropHold
        }
    }

    public struct Input {
        public var account: String
        public var userID: String
        public var on: Bool
        public var ticked: Set<String>
        public var rows: [Item]
        public var sheets: [String: Data]         // event key -> the event's Meeting Sheet file, for upcoming events that have one
        public var now: Date
        public init(account: String, userID: String, on: Bool, ticked: Set<String>, rows: [Item], sheets: [String: Data], now: Date) {
            self.account = account; self.userID = userID; self.on = on; self.ticked = ticked
            self.rows = rows; self.sheets = sheets; self.now = now
        }
    }

    public struct Step: Equatable {
        public enum Kind: Equatable { case events(empty: Bool), sheet(eventKey: String), dropSheet(eventKey: String) }
        public var kind: Kind
        public var path: String
        public var body: Data
        public var hash: String
        /// DELETE for a revocation (no body), PUT otherwise.
        public var method: String { if case .dropSheet = kind { return "DELETE" }; return "PUT" }
    }

    /// Nothing is requested while nothing is ticked and the server holds nothing from here; a set the server holds is
    /// replaced only when it changed or after 6 hours; switching off or unticking everything sends an empty set once.
    public static func eventsStep(_ i: Input, state: State) -> Step? {
        let rows = select(i.rows, on: i.on, ticked: i.ticked, now: i.now)
        let b = body(rows, userID: i.userID), h = TeamCalendar.hash(b), now = i.now.timeIntervalSince1970
        if rows.isEmpty { return state.sent == nil ? nil : Step(kind: .events(empty: true), path: Contract.eventsPath, body: b, hash: h) }
        if let l = state.sent, l.hash == h, now - l.at < 6 * 3600 { return nil }
        return Step(kind: .events(empty: false), path: Contract.eventsPath, body: b, hash: h)
    }

    /// One request per upcoming event whose sheet changed since the server took it. Only for an event in the set.
    public static func sheetSteps(_ i: Input, state: State) -> [Step] {
        let rows = select(i.rows, on: i.on, ticked: i.ticked, now: i.now).filter { $0.source.end > i.now }
        var out: [Step] = []
        for r in rows {
            let k = key(r, userID: i.userID)
            guard uploadsSheet(mode: r.mode), let raw = i.sheets[k], let b = sheetBody(raw, on: i.on, inSet: true, projectID: r.projectID) else { continue }
            let h = TeamCalendar.hash(b)
            if state.sheets[k] == h { continue }
            out.append(Step(kind: .sheet(eventKey: k), path: Contract.sheetPath(eventKey: k), body: b, hash: h))
        }
        return out.sorted { $0.path < $1.path }
    }

    /// Fix round 1 (review): what happens to a sheet the server took from here. `.keep`: it may stay. `.drop`: the person
    /// took it back, the Mac deletes it on the server: the switch is off (or signing out), the event's calendar is
    /// unticked or the event is hidden with Not my call, its project no longer syncs or is private by default (no project
    /// id), the project moved to M2 or M3 (SX3 holds it, no second copy), or the event is over or gone from the calendar
    /// read. A record leaves only when the server answered the DELETE, so it always lists what the server still holds.
    public enum Fate: Equatable { case keep, drop }

    public static func fate(of key: String, _ i: Input) -> Fate {
        guard i.on else { return .drop }
        guard let r = i.rows.first(where: { Self.key($0, userID: i.userID) == key }),
              r.source.start >= i.now.addingTimeInterval(-pastWindow), r.source.start <= i.now.addingTimeInterval(aheadWindow) else { return .drop }
        let entitled = TeamCalendar.shares(r.source, ticked: i.ticked) && !(r.projectID ?? "").isEmpty && uploadsSheet(mode: r.mode)
        return entitled ? .keep : .drop
    }

    /// One DELETE per recorded sheet the person took back. No body.
    public static func dropSteps(_ i: Input, state: State) -> [Step] {
        state.sheets.keys.sorted().filter { fate(of: $0, i) == .drop }.map {
            Step(kind: .dropSheet(eventKey: $0), path: Contract.sheetPath(eventKey: $0), body: Data(), hash: TeamCalendar.hash(Data(("drop|" + $0).utf8)))
        }
    }

    /// Is this step held after an earlier refusal (TeamCalendar.hold: a server without the endpoint holds 6 hours).
    public static func held(_ s: Step, state: State, account: String, now: Double) -> Bool {
        switch s.kind {
        case .sheet: return TeamCalendar.held(state.sheetHold, account: account, hash: s.hash, now: now)
        case .dropSheet: return TeamCalendar.held(state.dropHold, account: account, hash: s.hash, now: now)
        case .events: return TeamCalendar.held(state.hold, account: account, hash: s.hash, now: now)
        }
    }

    /// The state after the server answered a step. `status` 2xx: taken. A refusal for good or a missing endpoint: held.
    /// A network error (nil status), 401, 408, 429 and 5xx: the same step again at the next sync.
    public static func apply(_ s: Step, status: Int?, body: Data = Data(), to st: State, account: String, now: Double) -> State {
        var n = st
        guard let status else { return n }
        // a revocation answered 404 or 410: the sheet is not there any more. The record exists only after the same path
        // took the sheet, so a 404 here is a sheet already gone, not a missing route.
        if case .dropSheet(let k) = s.kind, (200..<300).contains(status) || [404, 410].contains(status) {
            n.dropHold = nil
            n.sheets[k] = nil
            return n
        }
        if (200..<300).contains(status) {
            switch s.kind {
            case .events(let empty):
                n.hold = nil
                n.sent = empty ? nil : Sent(hash: s.hash, at: now)
                if empty { n.sheetHold = nil }        // the record of sheets stays: each one is revoked by its own DELETE
            case .sheet(let k):
                n.sheetHold = nil
                n.sheets[k] = s.hash
            case .dropSheet: break
            }
        } else {
            let h = TeamCalendar.hold(after: status, body: body, account: account, hash: s.hash, now: now)
            switch s.kind {
            case .sheet: n.sheetHold = h
            case .dropSheet: n.dropHold = h
            case .events: n.hold = h
            }
        }
        return n
    }

    /// One sync pass, the loop the Mac runs and the checks run against a fake server: first the sheets the person took
    /// back are deleted (whatever the set does), then the set (when it changed), then the sheets, only while the server
    /// holds a set. `send` answers the HTTP status and body, or nil without a network. `rows` are all the calendar's
    /// events (the pass selects), so an unticked or hidden event still tells its sheet apart from one that ended.
    public static func run(_ i: Input, from st: State, send: (Step) async -> (status: Int, body: Data)?,
                           log: (String) -> Void = { _ in }) async -> State {
        var s = st
        let t = i.now.timeIntervalSince1970
        for e in dropSteps(i, state: s) where !held(e, state: s, account: i.account, now: t) {
            guard let r = await send(e) else { return s }               // no network: the record stays, the next sync tries again
            s = apply(e, status: r.status, body: r.body, to: s, account: i.account, now: t)
            if !(200..<300).contains(r.status) { log("sheet delete \(r.status)") }   // 404 too: a server without the route shows here
            if held(e, state: s, account: i.account, now: t) { break }
        }
        if let e = eventsStep(i, state: s), !held(e, state: s, account: i.account, now: t) {
            guard let r = await send(e) else { return s }               // no network: the next sync tries again
            s = apply(e, status: r.status, body: r.body, to: s, account: i.account, now: t)
            if !(200..<300).contains(r.status) { log("events \(r.status)") }   // a hold is set, so at most once in 6 hours
        }
        if s.sent != nil {
            for e in sheetSteps(i, state: s) where !held(e, state: s, account: i.account, now: t) {
                guard let r = await send(e) else { break }
                s = apply(e, status: r.status, body: r.body, to: s, account: i.account, now: t)
                if !(200..<300).contains(r.status) { log("sheet \(r.status)") }
                if held(e, state: s, account: i.account, now: t) { break }  // the server refuses sheets: not one request per event
            }
        }
        return s
    }

    public static func notThereYet(_ status: Int) -> Bool { TeamCalendar.notThereYet(status) }
}
