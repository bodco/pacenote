import Foundation
import LiveTipsCore

// PB-285 (SX3 F5): the ops and events of the project's graph (graph_upload, graph_backfill, graph, graph_progress), what the
// migration screen is told, and the two texts of its backfill line. Only TEST-ONLY values; no Keychain, no network.
func sx3CheckPb285() async {
    func obj(_ d: Data) -> [String: Any] {
        expect(d.last == 10 && !d.dropLast().contains(10), "SX3 PB-285: one JSON object per line")
        return ((try? JSONSerialization.jsonObject(with: d)) as? [String: Any]) ?? [:]
    }
    let org = UUID(uuid: (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16)).uuidString.lowercased()
    let up = obj(SX3Engine.encode(.graphUpload(id: "g1", project: "srv-1", org: org, uid: "p-1", configOnly: true)))
    expect(up["op"] as? String == "graph_upload" && up["id"] as? String == "g1" && up["project"] as? String == "srv-1"
           && up["org_id"] as? String == org && up["uid"] as? String == "p-1" && up["config_only"] as? Bool == true,
           "SX3 PB-285: graph_upload carries the project, the organization and the evidence store")
    let bf = obj(SX3Engine.encode(.graphBackfill(id: "g2", project: "srv-1", org: org, uid: "p-1")))
    expect(bf["op"] as? String == "graph_backfill" && bf["id"] as? String == "g2" && bf["org_id"] as? String == org,
           "SX3 PB-285: graph_backfill")
    expect(SX3Engine.Command.graphUpload(id: "g1", project: "p", org: org, uid: "u", configOnly: false).id == "g1"
           && SX3Engine.Command.graphUpload(id: "g1", project: "p", org: org, uid: "u", configOnly: false).answered
           && !SX3Engine.Command.graphBackfill(id: "g2", project: "p", org: org, uid: "u").longRunning,
           "SX3 PB-285: both ops are answered by their id")

    func msg(_ s: String) -> SX3Engine.Message? { SX3Engine.message(Data(s.utf8)) }
    var g = SX3Engine.GraphReport(); g.id = "g1"; g.project = "srv-1"; g.phase = "upload"; g.status = "done"; g.verified = true
    g.pending = 1; g.rejected = 2; g.mismatched = 0; g.overridesPending = 3
    expect(msg(#"{"event":"graph","id":"g1","project":"srv-1","phase":"upload","status":"done","verified":true,"pending":1,"rejected":2,"mismatched":0,"overrides_sent":4,"overrides_pending":3,"overrides_unplaced":0}"#)
           == SX3Engine.Message(id: "g1", event: .graph(g)), "SX3 PB-285: the graph report of one pass")
    var b = SX3Engine.GraphReport(); b.id = "g2"; b.project = "srv-1"; b.phase = "backfill"; b.status = "waiting"; b.why = "ceiling"
    b.again = true; b.callsDone = 3; b.callsTotal = 9
    expect(msg(#"{"event":"graph","id":"g2","project":"srv-1","phase":"backfill","status":"waiting","again":true,"why":"ceiling","calls_done":3,"calls_total":9}"#)
           == SX3Engine.Message(id: "g2", event: .graph(b)), "SX3 PB-285: the backfill's answer says why it waits")
    var p = SX3Engine.GraphProgress(); p.id = "g2"; p.project = "srv-1"; p.phase = "backfill"; p.callsDone = 3; p.callsTotal = 9
    expect(msg(#"{"event":"graph_progress","id":"g2","project":"srv-1","phase":"backfill","calls_done":3,"calls_total":9}"#)
           == SX3Engine.Message(id: "g2", event: .graphProgress(p)), "SX3 PB-285: graph_progress")
    expect(SX3Hub.streamed(.graphProgress(p)) && !SX3Hub.streamed(.graph(g)), "SX3 PB-285: the progress reaches the screen, the report answers its op")
    var st = SX3Engine.Status()
    st.apply(.graph(g)); st.apply(.graphProgress(p))
    expect(st.phase == SX3Engine.Status().phase, "SX3 PB-285: a graph event does not change the worker's phase")

    // the hub: a graph report answers the op with its id, a progress line does not
    let hub = SX3Hub(idPrefix: "t", send: { _ in true },
                     mode: SX3Hub.ModePorts(slug: { _ in nil }, write: { _, _ in false }, read: { _ in nil }))
    async let answer = hub.request(.graphUpload(id: "g1", project: "srv-1", org: org, uid: "p-1", configOnly: true), timeout: 5)
    try? await Task.sleep(nanoseconds: 100_000_000)
    hub.receive(id: "g1", event: .graphProgress(p))
    expect(hub.waitingCount == 1, "SX3 PB-285: a progress line does not end the op")
    hub.receive(id: "g1", event: .graph(g))
    let got = try? await answer
    expect(got == .graph(g), "SX3 PB-285: the report ends the op")

    // the texts of the screen's backfill line, EN and UK, with the same placeholders and no long dash
    func table(_ name: String) -> [String: String] {
        let url = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("Resources/i18n/" + name)
        guard let d = try? Data(contentsOf: url), let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return [:] }
        return o.compactMapValues { $0 as? String }
    }
    func holes(_ s: String) -> Set<String> {
        var out = Set<String>(), cur = ""
        var inside = false
        for c in s { if c == "{" { inside = true; cur = "" } else if c == "}" && inside { out.insert(cur); inside = false } else if inside { cur.append(c) } }
        return out
    }
    let en = table("en.json"), uk = table("uk.json")
    for k in ["storage.migrate.graph", "storage.migrate.graph.waiting"] {
        let e = en[k] ?? "", u = uk[k] ?? ""
        expect(!e.isEmpty && !u.isEmpty, "SX3 PB-285: \(k) in EN and UK")
        expect(holes(e) == ["done", "n"] && holes(u) == ["done", "n"], "SX3 PB-285: \(k) placeholders")
        expect(!e.contains("\u{2014}") && !u.contains("\u{2014}"), "SX3 PB-285: \(k) has no em dash")
    }
}
