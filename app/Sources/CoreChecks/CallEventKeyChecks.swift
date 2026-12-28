import Foundation
import LiveTipsCore

/// PB-388: a call started from a calendar event carries the event's key (the one the phone calendar upload makes), so the
/// server links the call to the phone's event. Only the key leaves the Mac; the uid and start stay in the call's state.
func callEventKeyPB388() {
    let uid = "user-mike-1", t0 = Date(timeIntervalSince1970: 1_800_000_000)
    let vector = "f1c7b4032cfd4bcbaffea7cb96ed30058f1025c39c1f6a1f5d9f3a2483b21241"

    // what the start keeps: the event's uid and its start, the start as the key hashes it
    let kept = CallSync.eventMeta(uid: "uid-a", start: t0)
    expect(kept == ["event_uid": "uid-a", "event_start": "2027-01-15T08:00:00Z"], "PB-388: the start keeps the event's uid and start")
    expect(CallSync.eventMeta(uid: nil, start: t0).isEmpty && CallSync.eventMeta(uid: "", start: t0).isEmpty
           && CallSync.eventMeta(uid: "uid-a", start: nil).isEmpty, "PB-388: no event, nothing kept")

    // the key: the phone calendar upload's key of the same event (the shared PB-384 vector)
    let key = CallSync.eventKey(meta: kept, userID: uid, privateProject: false, privateCall: false)
    expect(key == vector && key == PhoneCalendar.eventKey(userID: uid, sourceKey: "uid-a", start: t0),
           "PB-388: the call's event_key is the phone calendar's key of its event")
    expect(CallSync.eventKey(meta: [:], userID: uid, privateProject: false, privateCall: false) == nil,
           "PB-388: a call without an event (or an older record) has no key")
    expect(CallSync.eventKey(meta: kept, userID: "", privateProject: false, privateCall: false) == nil,
           "PB-388: no account id, no key")
    expect(CallSync.eventKey(meta: kept, userID: uid, privateProject: true, privateCall: false) == nil
           && CallSync.eventKey(meta: kept, userID: uid, privateProject: false, privateCall: true) == nil,
           "PB-388: a private project or a private call sends no key")
    expect(CallSync.eventKey(meta: ["event_uid": "uid-a", "event_start": "not a date"], userID: uid, privateProject: false, privateCall: false) == nil,
           "PB-388: a damaged start gives no key, never a failure")

    // the body: event_key only when it is the server's form; nothing else of the event goes
    let start = Date(timeIntervalSince1970: 1_800_000_300)
    let plain = CallSync.callBody(projectID: "p", title: "Pricing", start: start, durationS: 60, meta: kept, appVersion: "x")
    let withKey = CallSync.callBody(projectID: "p", title: "Pricing", start: start, durationS: 60, meta: kept, appVersion: "x", eventKey: vector)
    expect(plain["event_key"] == nil && withKey["event_key"] as? String == vector, "PB-388: the call row carries event_key")
    let sent = String(decoding: CallSync.json(withKey), as: UTF8.self)
    expect(!sent.contains("uid-a") && !sent.contains("event_uid") && !sent.contains("event_start") && !sent.contains("2027-01-15T08:00:00Z"),
           "PB-388: only the key leaves the Mac, never the event's uid or start")
    expect(CallSync.callBody(projectID: "p", title: "t", start: start, durationS: 1, meta: [:], appVersion: "x", eventKey: "ab")["event_key"] == nil
           && CallSync.callBody(projectID: "p", title: "t", start: start, durationS: 1, meta: [:], appVersion: "x", eventKey: vector.uppercased())["event_key"] == nil,
           "PB-388: a key off the server's pattern is left out (the server would refuse the call)")

    // a call sent before this change: the same body, so its hash holds and it is not sent again
    let before = CallSync.json(CallSync.callBody(projectID: "p", title: "t", start: start, durationS: 60, meta: ["call_type": "client"], appVersion: "x"))
    let now = CallSync.json(CallSync.callBody(projectID: "p", title: "t", start: start, durationS: 60, meta: ["call_type": "client"], appVersion: "x",
                                              eventKey: CallSync.eventKey(meta: ["call_type": "client"], userID: uid, privateProject: false, privateCall: false)))
    var st = CallSync.State(); st.callID = "c1"; st.hashes["call"] = CallSync.hash(before)
    expect(before == now && CallSync.changed([("call", now)], state: st).isEmpty, "PB-388: an older call is not sent again")

    // the first event kept wins: a later end, a continued part or a moved event never changes it
    let moved = CallSync.eventMeta(uid: "uid-a", start: t0.addingTimeInterval(3600))
    let merged = CallSync.mergeMeta(kept.merging(["call_type": "client"]) { a, _ in a }, moved.merging(["call_type": "team"]) { a, _ in a })
    expect(merged["event_uid"] == "uid-a" && merged["event_start"] == "2027-01-15T08:00:00Z" && merged["call_type"] == "team",
           "PB-388: the kept event stays when the call ends again; the call's other details follow the latest")
    expect(CallSync.mergeMeta(["call_type": "client"], kept)["event_start"] == "2027-01-15T08:00:00Z",
           "PB-388: an event comes into a state that had none")
    expect(CallSync.mergeMeta([:], ["event_uid": "uid-a"])["event_uid"] == nil, "PB-388: half an event is never kept")

    // the kept event survives a sync that held an older copy of the state (commit keeps the disk's meta)
    var disk = CallSync.State(); disk.meta = kept
    let older = CallSync.State()
    expect(older.keepingUserChoices(from: disk).meta == kept, "PB-388: the kept event survives the end of a sync")
}
