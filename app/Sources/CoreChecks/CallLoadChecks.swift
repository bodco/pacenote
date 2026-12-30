import Foundation
import LiveTipsCore

/// PB-465: the load of a call reaches the server. call_ended of the embedded catalog is the server's block (its copy in
/// spikes/m0/tests/fixtures/server_call_ended_pb465.json, read on every machine: a missing file fails), and the raw
/// facts of a call become the same buckets as on Windows (the vectors pytest runs for livetips_m0.analytics).
func callLoadPB465() {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()       // .../app (the repository)
    let fixtures = root.appendingPathComponent("spikes/m0/tests/fixtures")
    func json(_ name: String) -> [String: Any]? {
        (try? Data(contentsOf: fixtures.appendingPathComponent(name))).flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
    }
    let cat = Analytics.catalog

    // 1. the contract: every parameter, its type resolved as the server checks it
    guard let fx = json("server_call_ended_pb465.json"), let server = fx["call_ended"] as? [String: Any] else {
        expect(false, "PB-465: the server's call_ended fixture is there"); return
    }
    let appOnly = Set(((fx["_app_only"] as? [String: Any]) ?? [:]).keys)
    var app: [String: Any] = [:]
    for (k, t) in cat.events["call_ended"] ?? [:] where !appOnly.contains(k) {
        if let d = cat.types[t] { app[k] = d } else if let v = cat.enums[t] { app[k] = ["kind": "enum", "values": v] }
    }
    expect(Set(app.keys) == Set(server.keys), "PB-465: call_ended has the server's parameters "
           + "(only app: \(Set(app.keys).subtracting(server.keys).sorted()), only server: \(Set(server.keys).subtracting(app.keys).sorted()))")
    for (k, v) in server {
        expect((app[k] as? NSDictionary)?.isEqual(v as? [String: Any] ?? [:]) == true, "PB-465: call_ended.\(k) is typed as on the server")
    }
    expect(appOnly.isSubset(of: Set((cat.events["call_ended"] ?? [:]).keys)), "PB-465: the app-only parameters are still sent")
    expect(cat.enums["load_reason"] == Analytics.loadReasons + ["none", "other"], "PB-465: load_reason is load_decision's list, none, other")

    // 2. the vectors (the same file pytest runs for the Windows path)
    guard let vf = json("call_load_pb465.json"), let vectors = vf["vectors"] as? [[String: Any]] else {
        expect(false, "PB-465: the load vectors are there"); return
    }
    expect(vectors.count >= 10, "PB-465: the load vectors were read")
    for v in vectors {
        let name = (v["name"] as? String) ?? "?"
        let got = Analytics.callLoad((v["facts"] as? [String: Any]) ?? [:])
        let want = (v["params"] as? [String: String]) ?? [:]
        expect(got == want, "PB-465: \(name): \(got.sorted { $0.key < $1.key }) vs \(want.sorted { $0.key < $1.key })")
        for (k, val) in got {
            expect(Analytics.valid("call_ended", k, cat.events["call_ended"]?[k] ?? "", val, scr: nil), "PB-465: \(name): \(k)=\(val) is a catalog word")
        }
    }

    // 3. the facts the Mac collects: what is not known is left out, and a path never leaves
    let none = Analytics.callLoadFacts(minutes: 0, power: nil, asrRtf: nil, queuePeak: nil, loadMode: nil, loadReason: nil, asrModel: nil, memBytes: 0)
    expect(Analytics.callLoad(none).isEmpty, "PB-465: nothing known, nothing sent")
    let path = Analytics.callLoad(Analytics.callLoadFacts(minutes: 30, power: nil, asrRtf: nil, queuePeak: nil, loadMode: "light",
                                                          loadReason: "Memory pressure", asrModel: "/Users/you/models/whisper"))
    expect(path["speech_model"] == "other" && path["load_reason"] == "other" && !path.values.contains { $0.contains("/") },
           "PB-465: a model path or a free reason goes as other")
    expect(Analytics.callLoad(["all_battery": true, "minutes": 30, "batt_start": 60, "batt_end": 45])["battery_per_hour"] == "25-50"
           && Analytics.callLoad(["all_battery": false, "minutes": 30, "batt_start": 60, "batt_end": 45])["battery_per_hour"] == nil,
           "PB-465: battery_per_hour only when the whole call ran on battery")

    // 4. the reason and the speech model are read with the rest of status.json, off the main thread
    let st = FileManager.default.temporaryDirectory.appendingPathComponent("pb465-status-\(UUID().uuidString).json")
    defer { try? FileManager.default.removeItem(at: st) }
    try? Data(#"{"state":"recording","load_mode":"light","load_reason":"battery","asr_model":"mlx-community/whisper-large-v3-turbo-q4"}"#.utf8).write(to: st)
    let w = EngineStatus.load(path: st.path)
    expect(w.loadMode == "light" && w.loadReason == "battery" && w.asrModel == "mlx-community/whisper-large-v3-turbo-q4", "PB-465: status load_reason and asr_model are read")
    try? Data(#"{"state":"recording","load_mode":"full","load_reason":null}"#.utf8).write(to: st)
    let n = EngineStatus.load(path: st.path)
    expect(n.loadMode == "full" && n.loadReason == nil && n.asrModel == nil, "PB-465: a null reason is none, a missing model is unknown")
    expect(EngineStatus.load(path: st.path + ".missing").loadMode == nil, "PB-465: a missing status.json says nothing")
}
