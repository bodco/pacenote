// The team pictures of the shot mode (`LT_SHOTS_ONLY=day`): a made-up team with a week and a month of calls. Demo data only;
// nothing is asked from a server and nothing is saved.

import LiveTipsCore
import SwiftUI

@MainActor
enum DayTeamShots {
    /// The answers a colleague's page is drawn from while its pictures are taken.
    static var call: (call: Data, comments: Data, access: Data)?
    /// The same for the author's own page.
    static var own: (call: Data, comments: Data, access: Data)?
    /// The window saves, and the server says that someone changed it meanwhile.
    static var conflict = false
    /// "Who can open it" opens by itself for its picture.
    static var showAccess = false

    private static let people: [TeamBoard.Person] = [("mike", "Mike Johnson"), ("sarah", "Sarah Lee"), ("ann", "Ann Parker"), ("james", "James Hall")].map { .init(id: $0.0, name: $0.1) }
    private static let orbit = "Orbit SaaS Launch", play = "Internal Delivery Playbook"

    private static func json(_ o: Any) -> Data { (try? JSONSerialization.data(withJSONObject: o)) ?? Data() }

    private static func entries() -> [TeamBoard.Entry] {
        let cal = Calendar.current, today = cal.startOfDay(for: ShotDemo.now)
        let plan: [(String, Double, Double, String, String)] = [
            ("mike", 9.5, 45, "Orbit support call", orbit), ("mike", 11, 30, "Release check", play), ("mike", 14, 60, "Orbit technical review", orbit),
            ("sarah", 9, 30, "Design feedback", orbit), ("sarah", 12, 60, "Icon workshop", play), ("sarah", 15, 30, "Orbit demo rehearsal", orbit),
            ("ann", 9, 60, "Interview: support lead", ""), ("ann", 13, 30, "Contract questions", play), ("ann", 13.25, 45, "Vendor call", ""),
            ("james", 9.75, 30, "Intro with a new client", orbit), ("james", 11.5, 30, "Orbit renewal", orbit), ("james", 16, 45, "Partner call", play)]
        var out: [TeamBoard.Entry] = []
        for back in -17...12 {
            guard let d = cal.date(byAdding: .day, value: back, to: today), !cal.isDateInWeekend(d) else { continue }
            for (i, p) in plan.enumerated() where back == 0 || (i * 7 + (back + 20) * 5) % 3 != 0 {
                let s = d.addingTimeInterval(p.1 * 3600), id = "\(back)-\(i)", past = s.addingTimeInterval(p.2 * 60) < ShotDemo.now
                var e = TeamBoard.Entry(id: id, callID: past && (i + back) % 6 != 5 ? id : nil, orgID: "demo", ownerID: p.0, ownerName: people.first { $0.id == p.0 }?.name ?? "",
                                        title: p.3, start: s, end: s.addingTimeInterval(p.2 * 60))
                e.projectName = p.4; e.hasNotes = e.callID != nil
                if e.callID != nil, p.3.hasPrefix("Interview") { e.isPrivate = true; e.title = ""; e.projectName = ""; e.hasNotes = false }
                out.append(e)
            }
        }
        return out.sorted { $0.start < $1.start }      // as TeamBoard.merge gives them
    }

    private static func page(comments: Bool) -> (call: Data, comments: Data, access: Data) {
        let iso = ISO8601DateFormatter(), start = Calendar.current.startOfDay(for: ShotDemo.now).addingTimeInterval(9.5 * 3600)
        var o: [String: Any] = [
            "id": "0-0", "owner_id": "mike", "owner_name": "Mike Johnson", "project_name": orbit, "title": "Orbit support call", "started_at": iso.string(from: start), "duration_s": 2700,
            "summary": ["body_md": "The slow export comes from one large account. Mike sends a fix on Thursday, David tests it with real data the day after.\n\n### Discussed\n\n- The export takes four minutes for the largest account, seconds for the rest\n- The client can wait until Friday\n- A second environment is needed for the test"],
            "tasks": [["id": "t1", "rev": 1, "text": "Send the fix for the large account", "assignee": "Mike", "due_date": "2026-11-19", "status": "open"],
                      ["id": "t2", "rev": 1, "text": "Test it with real data", "assignee": "David", "due_date": "2026-11-20", "status": "open"]],
            "decisions": [["id": "d1", "rev": 1, "text": "The export stays on for everyone", "made_by": "Mike"]],
            "risks": [["id": "r1", "rev": 1, "text": "The test account may be too small to show the problem"]],
            "participants": [["display_name": "Mike Johnson", "speaker_seconds": 1300], ["display_name": "David Kim", "speaker_seconds": 900]],
            "assets": [["kind": "audio", "web_view_link": "https://drive.google.com/file/d/demo"]]]
        if comments { o["access"] = ["level": "comment", "can_comment": true, "can_edit": true, "can_set": true]; o["comment_count"] = 3 }
        func said(_ id: String, _ who: String, _ name: String, _ text: String, _ to: String, _ anchor: [String: Any], _ mins: Double, mine: Bool = false, parent: String? = nil) -> [String: Any] {
            var c: [String: Any] = ["id": id, "author": ["id": who, "name": name], "text": text, "visible_to": to, "anchor": anchor, "mine": mine, "created_at": iso.string(from: start.addingTimeInterval(mins * 60))]
            if let parent { c["parent_id"] = parent }
            return c
        }
        let list = [said("c1", "me", "Emily Ross", "Please show me the fix before it goes out", "author", ["kind": "task", "ref": "t1"], 47, mine: true),
                    said("c2", "mike", "Mike Johnson", "Will do, tomorrow by noon", "author", ["kind": "task", "ref": "t1"], 50, parent: "c1"),
                    said("c3", "me", "Emily Ross", "Good question at the start, ask it on every support call", "author", ["kind": "moment", "at_s": 36], 52, mine: true)]
        let access: [String: Any] = ["rev": 3, "can_set": true, "is_private": false, "team_level": "none", "candidates": [["user_id": "james", "name": "James Hall"]], "people": [
            ["user_id": "mike", "name": "Mike Johnson", "level": "edit", "reason": "author", "locked": true], ["user_id": "emily", "name": "Emily Ross", "level": "comment", "reason": "lead", "locked": true],
            ["user_id": "sarah", "name": "Sarah Lee", "level": "comment", "reason": "granted", "locked": false], ["user_id": "ann", "name": "Ann Parker", "level": "open", "reason": "granted", "locked": false]]]
        return (json(o), json(["items": comments ? list : []]), json(access))
    }

    /// The demo call of the past call page, with a lead's comment on a decision and one on the call.
    private static func ownPage() -> (call: Data, comments: Data, access: Data) {
        let iso = ISO8601DateFormatter(), at = Calendar.current.startOfDay(for: ShotDemo.now).addingTimeInterval(9.75 * 3600)
        let o: [String: Any] = ["id": "own", "owner_id": "mike", "owner_name": "Mike Johnson", "access": ["level": "edit", "can_comment": true, "can_edit": true, "can_set": true],
            "decisions": [["id": "d1", "rev": 1, "text": "The export screen goes to production on Tuesday."], ["id": "d2", "rev": 1, "text": "The CSV download and scheduled emails go through a change request, not into the pilot."]],
            "tasks": [["id": "t1", "rev": 1, "text": "Send the test account list"], ["id": "t2", "rev": 1, "text": "Names of the 5 pilot users"]],
            "risks": [["id": "r1", "rev": 1, "text": "If the API release slips, the pilot moves a week"]]]
        func said(_ id: String, _ text: String, _ anchor: [String: Any], _ mins: Double) -> [String: Any] {
            ["id": id, "author": ["id": "emily", "name": "Emily Ross"], "text": text, "visible_to": "author", "anchor": anchor, "mine": false, "created_at": iso.string(from: at.addingTimeInterval(mins * 60))]
        }
        return (json(o), json(["items": [said("c1", "Good that this did not slip into the pilot", ["kind": "decision", "ref": "d2"], 0),
                                         said("c2", "Clear call. Next time agree the date of the next one before you hang up", ["kind": "call"], 4)]]), page(comments: true).access)
    }

    /// The author's own page. `open` shows the demo call with its notes.
    static func addOwn(_ shot: (String, CGFloat, CGFloat, @escaping () -> Void) -> Void, open: @escaping () -> Void) {
        shot("team-own", 1280, 1100) { own = ownPage(); open() }
        shot("team-own-end", 1280, 860) { own = nil; open() }            // the same page without the server
    }

    static func add(_ shot: (String, CGFloat, CGFloat, @escaping () -> Void) -> Void) {
        let d = UserDefaults.standard, nav = HomeNav.shared, store = DayTeamStore.shared
        func side(_ span: TeamBoard.Span, _ who: Set<String> = []) {
            call = nil
            store.shotState(people: people, entries: entries()); store.picked = who
            d.set(true, forKey: "dayCallsTeam"); d.set(span.rawValue, forKey: "dayTeamSpan")
            nav.path = [.pastCalls]
        }
        func open(_ id: String, comments: Bool) {
            call = page(comments: comments); nav.path = [.pastCalls]
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { nav.path = [.pastCalls, .teamCall("demo", id, "summary")] }     // a page of its own, not the last one's
        }
        shot("team-day", 1280, 860) { side(.day) }
        shot("team-day-one", 1280, 860) { side(.day, ["mike"]) }
        shot("team-week", 1280, 860) { side(.week, ["mike", "sarah"]) }
        shot("team-month", 1280, 860) { side(.month) }
        shot("team-narrow-day", 820, 860) { side(.day) }
        shot("team-narrow-week", 820, 860) { side(.week) }
        shot("team-call", 1280, 860) { open("0-0", comments: false) }
        shot("team-call-comments", 1280, 1000) { open("0-0c", comments: true) }
        shot("team-access", 1280, 1000) { showAccess = true; open("0-0a", comments: true) }
        shot("team-call-narrow", 820, 1000) { showAccess = false; open("0-0n", comments: true) }
        shot("team-mine", 1280, 860) { d.set(false, forKey: "dayCallsTeam"); call = nil; nav.path = [.pastCalls] }
        shot("team-empty", 1280, 860) { d.set(true, forKey: "dayCallsTeam"); d.set("day", forKey: "dayTeamSpan"); store.shotState(people: people, entries: []); nav.path = [.pastCalls] }
        shot("team-error", 1280, 860) { store.shotState(people: people, entries: [], problem: L("team.err.network")) }
        shot("team-conflict", 1280, 1000) { showAccess = true; conflict = true; open("0-0x", comments: true) }
        shot("team-closed", 1280, 860) { showAccess = false; conflict = false; call = nil; nav.path = [.pastCalls] }
        shot("team-end", 1280, 860) { d.removeObject(forKey: "dayCallsTeam"); d.removeObject(forKey: "dayTeamSpan"); store.shotEnd() }
    }
}
