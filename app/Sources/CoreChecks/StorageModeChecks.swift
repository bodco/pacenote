import Foundation
import LiveTipsCore

/// PB-122 graph-T12b (SX3 5.6): call_quality and tip_scored carry `storage_mode`. The server rejects a quality event
/// without it, so it is on every event: M1 calls say `local`, a quality file from before the field is an M1 call, and a
/// value outside the catalog is never relabelled `local`.
func storageModePB122() {
    typealias Q = CallQualityEvents
    func file(_ call: String, judged: Bool = true) -> [String: Any] {
        let judge = judged
            ? #","judge":{"state":"done","why":"judged","route":"api","provider":"claude_api","seconds":9,"tips_judged":1,"tips":[{"uid":"t1","kind":"tip","useful":4,"timely":true,"correct":"yes","concrete":true,"redundant":false,"reason_code":"good"}],"summary":{"useful_avg":4.0}}"#
            : #","eligibility":{"eligible":false,"why":"short"}"#
        let s = #"{"format_version":1,"call":{"minutes":42,\#(call)}\#(judge)}"#
        return (try? JSONSerialization.jsonObject(with: Data(s.utf8))) as? [String: Any] ?? [:]
    }
    func modes(_ q: [String: Any], personal: Bool = true, quality: Bool = true) -> [(String, String?)] {
        Q.events(q, personalOn: personal, qualityOn: quality).map { ($0.e, $0.p["storage_mode"] as? String) }
    }
    // an M1 call event carries local; so does every tip_scored of it
    let m1 = modes(file(#""storage_mode":"local""#))
    expect(m1.map(\.0) == ["call_quality", "tip_scored"] && m1.allSatisfy { $0.1 == "local" },
           "pb122 T12b: an M1 call_quality and its tip_scored carry storage_mode local \(m1)")
    // a quality file from before the field: an M1 call
    let old = modes(file(#""type":"sales""#))
    expect(old.allSatisfy { $0.1 == "local" } && old.count == 2, "pb122 T12b: a file without the field is local")
    // the switch-off and skipped paths still carry it
    expect(modes(file(#""type":"sales""#), personal: false).map(\.1) == ["local"], "pb122 T12b: call_quality with a switch off carries it")
    expect(modes(file(#""type":"sales""#, judged: false)).map(\.1) == ["local"], "pb122 T12b: a not eligible call carries it")
    // the server modes pass as they are
    expect(modes(file(#""storage_mode":"server""#)).allSatisfy { $0.1 == "server" }
           && modes(file(#""storage_mode":"server_copy""#)).allSatisfy { $0.1 == "server_copy" },
           "pb122 T12b: server and server_copy are sent as they are")
    // an unknown value is left out, never relabelled local
    expect(modes(file(#""storage_mode":"cloud""#)).allSatisfy { $0.1 == nil }
           && modes(file(#""storage_mode":7"#)).allSatisfy { $0.1 == nil }, "pb122 T12b: an unknown mode is not relabelled local")
    // the catalog lists it on both events, so Analytics.clean drops nothing
    for x in Q.events(file(#""storage_mode":"local""#), personalOn: true, qualityOn: true) {
        expect(Analytics.clean(x.e, x.p, scr: nil)?.dropped == 0 && Analytics.clean(x.e, x.p, scr: nil)?.p["storage_mode"] as? String == "local",
               "pb122 T12b: \(x.e) keeps storage_mode through the catalog")
    }
    expect(Q.storageMode(nil) == "local" && Q.storageMode("server") == "server" && Q.storageMode("x") == nil,
           "pb122 T12b: storageMode helper (the value the app hands quality.py at the call's end)")
}
