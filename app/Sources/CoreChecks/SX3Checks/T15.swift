import Foundation
import LiveTipsCore

// PB-122 (SX3) app-T15: the CoreChecks of "who viewed my calls" with purposes (spec 3.2, answer 2c). The wire values
// are the ones server-T14 sends: `open`, `prep`, `manager`, `analysis`.
func sx3CheckT15() async {
    let T = TeamCalls.self
    func rows(_ items: [[String: Any]]) -> [TeamCalls.View] {
        T.views(try! JSONSerialization.data(withJSONObject: ["days": 90, "items": items])) ?? []
    }
    func row(_ call: String, _ at: String, _ reason: String?) -> [String: Any] {
        var r: [String: Any] = ["call_id": call, "title": "Weekly sync", "viewer_name": "Emily", "viewer_email": "emily@example.com", "at": at]
        if let x = reason { r["reason"] = x }
        return r
    }

    // failing first: a prep row gets the "used in a colleague's preparation" line
    let v = rows([row("c1", "2026-11-17T09:00:00+00:00", "prep"), row("c2", "2026-11-18T09:00:00+00:00", "manager"),
                  row("c3", "2026-11-19T09:00:00+00:00", "open"), row("c4", "2026-11-20T09:00:00+00:00", "analysis"),
                  row("c5", "2026-11-21T09:00:00+00:00", "future"), row("c6", "2026-11-22T09:00:00+00:00", nil)])
    expect(v.count == 6, "SX3 T15: every row of the answer parses (\(v.count))")
    expect(v.first?.reasonKey == "views.reason.prep", "SX3 T15: a prep view shows the colleague's preparation line")
    expect(v.count > 1 && v[1].reasonKey == "views.reason.lead", "SX3 T15: the manager view shows the lead line")
    // open is any opening (lead, C-level or project member, spec 3.2); the answer does not say who, so no line
    expect(v.count > 2 && v[2].reasonKey == nil, "SX3 T15: an open view shows no line, never \"opened by a project member\" for a lead")
    expect(v.count > 4 && v[3].reasonKey == nil && v[4].reasonKey == nil, "SX3 T15: analysis and an unknown purpose show no line")
    // an old server answer without reason renders as today
    expect(v.count > 5 && v[5].reason == "" && v[5].reasonKey == nil && v[5].viewer == "Emily" && v[5].callID == "c6",
           "SX3 T15: an answer without reason parses and shows no reason line")
    let old = rows([["call_id": "c1", "title": "Weekly sync", "viewer_name": "", "viewer_email": "mike@example.com",
                     "at": "2026-11-17T09:00:00+00:00"]])
    expect(old.first?.viewer == "mike@example.com" && old.first?.reasonKey == nil, "SX3 T15: an old answer keeps the email as the viewer")

    // the same call, viewer and second with two purposes are two rows for ForEach
    let same = rows([row("c1", "2026-11-17T09:00:00+00:00", "manager"), row("c1", "2026-11-17T09:00:00+00:00", "open")])
    expect(same.count == 2 && same[0].id != same[1].id, "SX3 T15: two purposes in one second have different ids")
}
