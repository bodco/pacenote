import Foundation
import LiveTipsCore

/// 0.34.2: a call is synced only by the account it belongs to (CallOwner), on a Mac where several accounts sign in.
func callOwnerChecks0342() {
    let mike = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", mikeToken = String(repeating: "a", count: 32)
    let emily = "cccccccc-cccc-cccc-cccc-cccccccccccc"
    func v(_ owner: String, _ call: String, _ me: String, sole: Bool) -> CallOwner.Verdict {
        CallOwner.verdict(ownerID: owner, callID: call, me: me, soleAccount: sole)
    }
    expect(v(mike, "c1", mikeToken, sole: false) == .mine, "0.34.2 owner: the token's id and /v1/me's id are one account")
    expect(v(mike, "c1", emily, sole: false) == .other && v(mike, "", emily, sole: true) == .other,
           "0.34.2 owner: another account's call is never this one's")
    expect(v("", "c1", emily, sole: false) == .ask, "0.34.2 owner: no owner kept, on the server: the server is asked")
    expect(v("", "", emily, sole: false) == .unknown, "0.34.2 owner: no owner and never sent: held on a Mac with several accounts")
    expect(v("", "", mike, sole: true) == .mine && v("", "c1", mike, sole: true) == .mine, "0.34.2 owner: one account: nothing changes")
    expect(v("", "c1", "", sole: true) == .signedOut && v(mike, "c1", "", sole: true) == .signedOut, "0.34.2 owner: not known who is signed in: wait")

    func d(_ s: String) -> Data { Data(s.utf8) }
    expect(CallOwner.answer(status: 200, body: d("{\"owner_id\":\"\(emily)\"}")) == .owner(emily), "0.34.2 owner: the server's owner")
    expect(CallOwner.answer(status: 404, body: d("")) == .notVisible && CallOwner.answer(status: 410, body: d("")) == .notVisible,
           "0.34.2 owner: not visible to this account")
    expect([0, 401, 429, 500].allSatisfy { CallOwner.answer(status: $0, body: d("")) == .tryLater }
           && CallOwner.answer(status: 200, body: d("{}")) == .tryLater, "0.34.2 owner: an answer that does not tell waits")

    func sole(_ accounts: [String], _ keys: [String]) -> Bool {
        CallOwner.sole(me: mikeToken, email: "Mike@example.com", accounts: accounts, projectKeys: keys)
    }
    expect(sole([mike], ["mike@example.com|orbit", "mike@example.com|org|orbit"]) && sole([], []), "0.34.2 owner: one account on this Mac")
    expect(!sole([mike, emily], []) && !sole([mike], ["emily@example.com|orbit"]), "0.34.2 owner: a second account signed in, or synced before the ids were kept")

    expect(CallOwner.listed(ownerID: nil, me: mike) && CallOwner.listed(ownerID: mike, me: mikeToken) && CallOwner.listed(ownerID: emily, me: "")
           && !CallOwner.listed(ownerID: emily, me: mike), "0.34.2 owner: My calls hides only a call known to be another account's")

    // the state file: an older one decodes without an owner; the owner written at the call's end survives a running sync
    let path = NSTemporaryDirectory() + "owner-0342-\(UUID().uuidString).sync.json"
    defer { try? FileManager.default.removeItem(atPath: path) }
    try? d("{\"callID\":\"c1\",\"clientCallID\":\"x\"}").write(to: URL(fileURLWithPath: path))
    let old = CallSync.State.load(path)
    expect(old?.callID == "c1" && old?.ownerID == "", "0.34.2 owner: a state from before has no owner")
    _ = CallSync.update(path) { $0.ownerID = mike }
    let r = CallSync.commit(old ?? CallSync.State(), path: path, started: old ?? CallSync.State())
    expect(r.saved?.ownerID == mike && CallSync.State.load(path)?.ownerID == mike, "0.34.2 owner: kept when a sync ends")
}
