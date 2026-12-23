import Foundation
import LiveTipsCore

/// Comments, "Who can open it" and item edits (server contract of 23 December 2026), on fixtures only.
func callSharingChecks() {
    typealias S = CallSharing
    func data(_ s: String) -> Data { Data(s.utf8) }
    func dict(_ d: Data?) -> [String: Any] { d.flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] } ?? [:] }

    // the switch
    func org(_ x: String) -> PacenoteServer.Org? {
        PacenoteServer.me(dict(data("{\"user\":{\"email\":\"a@b.c\"},\"organizations\":[{\"id\":\"o\",\"kind\":\"team\"\(x)}]}")))?.orgs.first
    }
    expect(org(",\"call_sharing\":true")?.callSharing == true && org("")?.callSharing == false && org(",\"call_sharing\":\"yes\"")?.callSharing == false, "Sharing: only with call_sharing true")
    expect([404, 405, 503].allSatisfy(S.absent) && ![401, 403, 409, 422, 500].contains(where: S.absent), "Sharing: which answers mean the server does not have it")

    // one nested level
    expect(S.Level.none.ticking(.edit, true) == .edit && S.Level.edit.ticking(.open, false) == .none && S.Level.edit.ticking(.comment, false) == .open
           && S.Level.open.ticking(.open, true) == .open && S.Level.comment.has(.open) && !S.Level.comment.has(.edit), "Sharing: Open, Comment and Edit are nested")

    let raw = """
    {"rev":7,"can_set":true,"is_private":false,"team_level":"none","people":[
     {"user_id":"a","name":"Emily Clark","level":"edit","reason":"author","locked":true},
     {"user_id":"l","name":"Sarah Lee","level":"comment","reason":"lead","locked":true},
     {"user_id":"g","name":"Mike Ross","level":"open","reason":"granted","locked":false},
     {"user_id":"n","name":"Ann Lee","level":"approve","reason":"policy","locked":false},{"name":"no id"}],
     "candidates":[{"user_id":"c","name":"James Hall"}]}
    """
    guard var a = S.access(data(raw)) else { expect(false, "Sharing: the access decodes"); return }
    let was = a
    expect(a.people.count == 4 && a.people[3].unknown == "approve" && a.editable, "Sharing: an unknown level does not break the list")
    a.tick("a", .edit, false); a.tick("l", .comment, false); a.tick("l", .open, false); a.tick("n", .open, true)
    expect(a == was && !a.differs(from: was), "Sharing: the author, the lead's rights and an unknown level cannot be changed")
    a.tick("l", .edit, true); a.tick("g", .comment, true); a.add("c"); a.add("c"); a.tickTeam(.open, true)
    let b = dict(S.accessBody(a)), sent = Dictionary(uniqueKeysWithValues: (b["people"] as! [[String: Any]]).map { ($0["user_id"] as! String, $0["level"] as! String) })
    expect(b["rev"] as? Int == 7 && b["team_level"] as? String == "open" && sent == ["l": "edit", "g": "comment", "n": "approve", "c": "open"],
           "Sharing: a save has the grants, the unknown one as it came, and not the author")
    expect(a.differs(from: was) && a.candidates.isEmpty, "Sharing: an added person leaves the candidates")
    a.tick("l", .edit, false); a.tick("g", .open, false)
    expect(!(dict(S.accessBody(a))["people"] as! [[String: Any]]).contains { ["l", "g"].contains($0["user_id"] as! String) }, "Sharing: a lead without Edit and a person without Open are not grants")
    var many = was
    many.people = (0..<S.Access.most).map { S.Person(id: "p\($0)", name: "", level: .open) }
    many.add("c")
    expect(many.full && many.people.count == S.Access.most, "Sharing: fifty people at most")
    var priv = was; priv.isPrivate = true; priv.tick("g", .edit, true); priv.tickTeam(.open, true)
    var old = was; old.rev = nil; old.tick("g", .edit, true)
    expect(priv.people == was.people && priv.team == .none && old.people == was.people, "Sharing: nothing changes on a private call or without a revision")
    let conflict = S.accessConflict(data("{\"title\":\"conflict\",\"status\":409,\"current\":" + raw.replacingOccurrences(of: "\"rev\":7", with: "\"rev\":8") + "}"))
    expect(conflict?.rev == 8 && S.accessConflict(data("{\"status\":409}")) == nil, "Sharing: a conflict brings what is there now")

    // the call
    let i = S.info(data("{\"id\":\"c\",\"owner_id\":\"a\",\"owner_name\":\"Emily\",\"comment_count\":3,\"access\":{\"level\":\"comment\",\"can_comment\":true,\"can_edit\":false,\"can_set\":true},\"tasks\":[{\"id\":\"t1\",\"rev\":4},{\"id\":\"t2\"},{\"text\":\"no id\"}]}"))
    expect(i?.canComment == true && i?.canEdit == false && i?.canSet == true && i?.revs == ["t1": 4] && i?.items == ["t1", "t2"] && i?.level == .comment, "Sharing: my rights on a call")
    expect(S.info(data("{\"id\":\"c\"}")).map { !$0.canComment && !$0.canEdit && !$0.canSet } == true, "Sharing: an older server gives none")

    // comments
    let cs = S.comments(data("""
    {"items":[{"id":"1","client_id":"k","author":{"id":"l","name":"Sarah"},"text":"Show me first","visible_to":"author","anchor":{"kind":"task","ref":"t1"},"parent_id":null,"created_at":"2026-12-23T10:00:00Z","mine":true},
    {"id":"2","author":{"id":"a","name":"Emily"},"text":"Will do","visible_to":"author","anchor":{"kind":"task","ref":"t1"},"parent_id":"1"},
    {"id":"3","text":"Later","visible_to":"board","anchor":{"kind":"slide","n":4}},
    {"id":"4","text":"Answer to an answer","visible_to":"author","parent_id":"2"},
    {"id":"5","text":"At 36 s","visible_to":"all","anchor":{"kind":"moment","at_s":36}},
    {"id":"6","text":"Its comment is gone","visible_to":"all","parent_id":"99"},
    {"id":"7","text":"Old task","visible_to":"me","anchor":{"kind":"task","ref":"gone"}},{"text":"no id"}]}
    """)) ?? []
    expect(cs.count == 7 && cs[2].audience == nil && cs[2].anchor == .unknown && cs[4].anchor == .moment(36) && cs[0].created != nil, "Comments: unknown audiences and anchors do not break the page")
    let th = S.threads(cs), pl = S.placed(th, items: ["t1"])
    expect(th.map(\.id) == ["1", "3", "5", "6", "7"] && th[0].replies.map(\.id) == ["2", "4"], "Comments: one level of answers, nothing lost")
    expect(pl.at["t1"]?.map(\.id) == ["1"] && pl.rest.map(\.id) == ["3", "5", "6", "7"], "Comments: under their item, the rest under the call")
    expect(S.audiences(mine: false) == [.author, .me] && S.audiences(mine: true) == [.all, .me], "Comments: a lead writes to the author or a private note")
    expect(S.canDelete(cs[0], myCall: false) && !S.canDelete(cs[1], myCall: false) && S.canDelete(cs[1], myCall: true), "Comments: the writer and the author of the call delete")

    var d = S.Draft(clientID: "k1", audience: .author, anchor: .item("task", "t1"))
    expect(!d.ready, "Comments: an empty one is not sent")
    d.text = "  Show me first \n"
    var body = dict(d.body)
    expect(body["client_id"] as? String == "k1" && body["text"] as? String == "Show me first" && body["visible_to"] as? String == "author"
           && (body["anchor"] as? [String: Any])?["ref"] as? String == "t1" && body["parent_id"] == nil, "Comments: what is sent")
    expect(dict(d.body)["client_id"] as? String == "k1" && d.change(from: cs[0]) == nil, "Comments: a second try has the same client_id")
    d.text = "Show me the draft"; d.audience = .me
    expect(dict(d.change(from: cs[0])) as? [String: String] == ["text": "Show me the draft", "visible_to": "me"], "Comments: what changed between two tries is sent as an edit")
    var r = S.Draft(reply: cs[0], clientID: "k2"); r?.text = "Ok"
    body = dict(r?.body)
    expect(body["parent_id"] as? String == "1" && body["visible_to"] as? String == "author" && body["anchor"] == nil, "Comments: an answer goes to the people of its comment")
    expect(S.Draft(reply: cs[2]) == nil, "Comments: no answer where this build cannot say who would see it")
    d.text = String(repeating: "a", count: 4001)
    expect(!d.ready, "Comments: 4000 characters at most")

    // items
    let line = TeamCalls.detail(data("{\"id\":\"c\",\"tasks\":[{\"id\":\"t1\",\"text\":\"Send\",\"assignee\":\"Emily\",\"due_date\":\"2026-12-24\",\"status\":\"open\"}]}"))!.tasks[0]
    var now = line
    expect(S.itemBody(rev: 4, from: line, to: now, task: true) == nil, "Items: nothing changed, nothing sent")
    now.text = "Send the contract"; now.due = ""
    body = dict(S.itemBody(rev: 4, from: line, to: now, task: true))
    expect(body["rev"] as? Int == 4 && body["text"] as? String == "Send the contract" && body["due_date"] is NSNull && body["assignee"] == nil && body["status"] == nil, "Items: only the change, with its revision")
    let ans = S.item(data("{\"id\":\"t1\",\"status\":\"done\",\"rev\":5,\"due_date\":null}"), over: line)
    expect(ans?.rev == 5 && ans?.line.text == "Send" && ans?.line.who == "Emily" && ans?.line.status == "done" && ans?.line.due == "", "Items: an answer without the text never empties the row")
    var dec = line; dec.text = "Keep it"; dec.who = "Mike"; dec.due = ""; dec.status = "done"
    expect(Set(dict(S.itemBody(rev: 1, from: line, to: dec, task: false)).keys) == ["rev", "text"], "Items: a decision or a risk is sent without assignee and due_date")
    expect(["decision", "risk"].allSatisfy { Set(dict(S.newItemBody(clientID: "k", kind: $0, text: "a")).keys) == ["client_id", "kind", "text"] }, "Items: a new decision or risk too")

    // what the server refuses
    func no(_ c: String) -> S.Refusal? { S.refusal(409, data("{\"status\":409,\"code\":\"\(c)\"}")) }
    expect(no("conflict") == .conflict && no("comments_full") == .commentsFull && no("items_full") == .itemsFull && no("has_replies") == .hasReplies, "Sharing: only conflict is a stale revision")
    expect(no("something_new") == nil && S.refusal(403, data("{\"code\":\"conflict\"}")) == nil && S.refusal(409, data("{}")) == .conflict, "Sharing: an unknown refusal is not taken for a conflict")
    expect(S.absent(503) && S.absent(404) && !S.absent(429) && !S.absent(409) && !S.absent(403), "Sharing: 503 hides it, 429 is said")
    let chief = S.info(data("{\"id\":\"c\",\"access\":{\"level\":\"comment\",\"can_comment\":true,\"can_edit\":false,\"can_set\":false}}"))
    expect(chief?.shared == true && chief?.canSet == false, "Sharing: a lead by role comments, who can open it is not theirs to set")
    let newer = S.info(data("{\"id\":\"c\",\"access\":{\"level\":\"approve\",\"can_comment\":true}}"))
    expect(newer?.shared == true && newer?.level == S.Level.none && S.info(data("{\"id\":\"c\"}"))?.shared == false, "Sharing: a level of a newer server keeps what it allows")
    var off = was; off.tick("g", .open, false); off.tickTeam(.open, false)
    let offBody = dict(S.accessBody(off))
    expect(offBody["team_level"] as? String == "none" && !((offBody["people"] as? [[String: Any]]) ?? []).contains { $0["user_id"] as? String == "g" }, "Sharing: taking the last tick away sends none for the team and no grant for the person")
    expect(S.commentsPath(org: "o 1", call: "c", comment: "9") == "/v1/calls/c/comments/9?org_id=o%201" && S.accessPath(org: "o", call: "c") == "/v1/calls/c/access?org_id=o"
           && S.itemPath(org: "o", call: "c") == "/v1/calls/c/items?org_id=o", "Sharing: the paths")

    // the author's own page
    var st = CallSync.State()
    st.callID = "c"; st.orgID = "o"; st.ownerID = "AB-1"
    func place(_ s: CallSync.State?, _ me: String = "ab1") -> S.Place? { S.place(s, me: me) { $0 == "o" } }
    expect(place(st) == S.Place(org: "o", call: "c"), "Own page: a call on the server of an organization with sharing")
    expect(place(nil) == nil && place(st, "x") == nil && place(st, "") == nil, "Own page: nothing without a state, for another account or signed out")
    let without: [(inout CallSync.State) -> Void] = [{ $0.callID = "" }, { $0.removed = true }, { $0.deletedElsewhere = true }, { $0.orgID = "" }, { $0.orgID = "other" }]
    expect(without.allSatisfy { f in var x = st; f(&x); return place(x) == nil }, "Own page: nothing for a call that is not on the server or without call_sharing")
    func l(_ id: String, _ t: String, _ s: String = "") -> TeamCalls.Line { .init(id: id, text: t, status: s) }
    let has: Set<String> = ["1", "2", "3", "4"]
    expect(S.matched(["Send  the plan", "Only here", "call mike"], [l("1", "Call Mike"), l("2", "Send the plan")], items: has) == ["2", nil, "1"], "Own page: a row finds its item by the text, whatever the order")
    expect(S.matched(["Ask", "Ask", "Ask"], [l("1", "Ask", "dropped"), l("2", "Ask"), l("3", "Ask")], items: has) == ["2", "3", "1"], "Own page: rows with the same text take different items, a dropped one last")
    expect(S.matched(["Ask"], [l("tasks-0", "Ask")], items: has) == [nil], "Own page: an item without the server's id takes no comment")
}
