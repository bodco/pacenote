import Foundation
import LiveTipsCore

/// PB-15 A16 (spec docs/specs/PB-15-call-analysis-presets.md, 6.1 "Notice, for each person", 7.3, 10.1): the evidence
/// notice and the "who sees it" line of the Analysis tab.
/// Notice: it shows for a team organization of `/v1/me` whose policy is `evidence` (with its `evidence_since`) until the
/// person confirms it on this Mac; never at `off` or `scores`, in a personal space, without a block or without a known
/// person; "Got it" confirms every organization it shows for; a new `evidence_since` shows it once more; another
/// person's confirmation does not count.
/// Line (7.3): decided by the same rules the sync applies (CallAnalysisSync), so the tab never says more or less than
/// what is sent: "sees_scores" at `scores`; "sees_evidence" at `evidence` only for a qualifying call (after
/// `evidence_since`, notice confirmed, the project allows its call text to the AI); `scores` for every other call under
/// `evidence`; "Only you see this analysis" when nothing goes: `off`, no block, a private call, a call that does not sync,
/// a "For me only" run, an older team-preset run than the one sent, a run the server's schema would refuse.
func callAnalysisNoticePB15() {
    typealias S = CallAnalysisSection
    typealias N = CallAnalysisNotice
    typealias Block = CallAnalysisTeamType.Block
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    guard let text = try? String(contentsOf: repo.appendingPathComponent("rules/call-analysis.yaml"), encoding: .utf8) else {
        expect(false, "PB-15 A16: rules/call-analysis.yaml not found"); return
    }
    let rules = CallAnalysisPresets.parse(text)

    // 1) the notice: pending per team organization at evidence, until confirmed, once per evidence_since
    let since = Date(timeIntervalSince1970: 1_796_000_000)          // 2026-11-30
    let orgA = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", orgB = "99999999-9999-9999-9999-999999999999"
    let personalID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
    func org(_ id: String, kind: String = "team", _ b: Block?) -> PacenoteServer.Org {
        var o = PacenoteServer.Org(id: id, name: "Acme", kind: kind, role: "member", plan: "team")
        o.analysis = b
        return o
    }
    func block(_ p: CallAnalysisTeamType.Policy, _ s: Date? = since) -> Block {
        Block(preset: "regular", source: "team", policy: p, evidenceSince: s, epoch: 2)
    }
    func me(_ orgs: [PacenoteServer.Org]) -> PacenoteServer.Me { PacenoteServer.Me(email: "mike@example.com", name: "Mike", orgs: orgs, userID: "u1") }

    let evMe = me([org(personalID, kind: "personal", nil), org(orgA, block(.evidence))])
    expect(N.pending(nil, me: evMe, userID: "u1") == [N.Pending(orgID: orgA, since: since)],
           "PB-15 A16: evidence, not confirmed: the notice shows for the organization")
    expect(N.pending(nil, me: me([org(orgA, block(.scores))]), userID: "u1").isEmpty
           && N.pending(nil, me: me([org(orgA, block(.off))]), userID: "u1").isEmpty, "PB-15 A16: no notice at scores or off")
    expect(N.pending(nil, me: me([org(orgA, nil)]), userID: "u1").isEmpty, "PB-15 A16: no notice without a block (an older server)")
    expect(N.pending(nil, me: me([org(personalID, kind: "personal", block(.evidence))]), userID: "u1").isEmpty,
           "PB-15 A16: no notice in a personal space")
    expect(N.pending(nil, me: nil, userID: "u1").isEmpty, "PB-15 A16: no notice without /v1/me")
    expect(N.pending(nil, me: evMe, userID: "").isEmpty, "PB-15 A16: no notice without a known person (it could never be confirmed)")
    if let b = CallAnalysisTeamType.block(["policy": "evidence", "evidence_since": NSNull()]) {
        expect(N.pending(nil, me: me([org(orgA, b)]), userID: "u1").isEmpty, "PB-15 A16: evidence without evidence_since reads as scores: no notice")
    }

    let pend = N.pending(nil, me: evMe, userID: "u1")
    let confirmed = N.confirmingAll(nil, userID: "u1", pend)
    expect(confirmed != nil && N.pending(confirmed, me: evMe, userID: "u1").isEmpty, "PB-15 A16: Got it: the notice does not show again")
    expect(N.confirmed(confirmed, userID: "u1", orgID: orgA, since: since), "PB-15 A16: Got it writes the confirmation the sync reads (A14)")
    // until confirmed it keeps showing (each Home and call page): nothing but the confirmation clears it
    expect(N.pending(nil, me: evMe, userID: "u1") == pend, "PB-15 A16: not confirmed: still shows")
    // once per new evidence_since: a raise after a lowering sets a new one, the notice shows again
    let later = since.addingTimeInterval(5 * 86400)
    let raised = me([org(orgA, block(.evidence, later))])
    expect(N.pending(confirmed, me: raised, userID: "u1") == [N.Pending(orgID: orgA, since: later)],
           "PB-15 A16: a new evidence_since shows the notice once more")
    let again = N.confirmingAll(confirmed, userID: "u1", N.pending(confirmed, me: raised, userID: "u1"))
    expect(N.pending(again, me: raised, userID: "u1").isEmpty && N.confirmed(again, userID: "u1", orgID: orgA, since: later),
           "PB-15 A16: confirmed for the new evidence_since")
    // another person on this Mac: their own notice
    expect(N.pending(confirmed, me: evMe, userID: "u2").count == 1, "PB-15 A16: another person's confirmation does not count")
    // two organizations at evidence: one notice, Got it confirms both; one already confirmed is not shown again
    let twoMe = me([org(orgA, block(.evidence)), org(orgB, block(.evidence, later))])
    let two = N.pending(nil, me: twoMe, userID: "u1")
    expect(Set(two.map(\.orgID)) == [orgA, orgB], "PB-15 A16: two organizations at evidence: both pending")
    let both = N.confirmingAll(nil, userID: "u1", two)
    expect(N.pending(both, me: twoMe, userID: "u1").isEmpty, "PB-15 A16: one Got it confirms every organization it shows for")
    expect(N.pending(confirmed, me: twoMe, userID: "u1").map(\.orgID) == [orgB], "PB-15 A16: an organization confirmed before stays confirmed")
    expect(N.confirmingAll(nil, userID: "", two) == nil && N.confirmingAll(confirmed, userID: "u1", []) == confirmed,
           "PB-15 A16: no person, no write; nothing pending, the file as it is")

    // 2) the line of 7.3 per level and call, by the sync's own rules
    func runs(_ list: [[String: Any]]) -> [CallAnalysisRuns.Stored] {
        CallAnalysisRuns.decode(CallSync.json(["version": 1, "runs": list])) ?? []
    }
    func run(_ id: String, _ preset: String, _ source: String, at: String, state: String = "scored", score: Any = 71) -> [String: Any] {
        ["id": id, "at": at, "preset": preset, "preset_source": source, "route": "claude", "model": "m",
         "result": ["criteria": [["criterion": "goal", "level": 2, "code": "", "explanation": "The goal was said.",
                                  "evidence": [["quote": "our goal today is the budget", "t": "00:00:05"]], "better": ""]],
                    "summary": "A weekly sync with Emily.", "went_well": [], "next_time": [], "state": state, "score": score]]
    }
    let team = run("22222222-2222-2222-2222-222222222222", "regular", "team", at: "2026-12-03T10:30:00Z")
    let older = run("33333333-3333-3333-3333-333333333333", "regular", "team", at: "2026-12-02T10:30:00Z")
    let mine = run("44444444-4444-4444-4444-444444444444", "sales", "person_choice", at: "2026-12-03T11:00:00Z")
    let all = runs([mine, team, older])
    guard all.count == 3, let mineRun = all.first, let teamRun = all.dropFirst().first, let olderRun = all.last else {
        expect(false, "PB-15 A16: the fixture runs read"); return
    }
    let after = since.addingTimeInterval(3 * 86400), before = since.addingTimeInterval(-86400)
    let none = S.Text("analysis.sees_none"), scores = S.Text("analysis.sees_scores"), evidence = S.Text("analysis.sees_evidence")
    func line(_ shown: CallAnalysisRuns.Stored, runs r: [CallAnalysisRuns.Stored] = all, block b: Block?, synced: Bool = true,
              isPrivate: Bool = false, apiAllowed: Bool = true, start: Date? = after, notice: Bool = true) -> S.Text {
        S.sees(shown: shown, runs: r, synced: synced, block: b, isPrivate: isPrivate, apiAllowed: apiAllowed, start: start,
               noticeConfirmed: notice, rules: rules)
    }
    expect(line(teamRun, block: block(.scores)) == scores, "PB-15 A16: scores: the lead sees the score and the criteria")
    expect(line(teamRun, block: block(.evidence)) == evidence, "PB-15 A16: evidence, a qualifying call: the quotes too")
    for (what, t) in [("a call before evidence_since", line(teamRun, block: block(.evidence), start: before)),
                      ("an unknown start", line(teamRun, block: block(.evidence), start: nil)),
                      ("the notice not confirmed", line(teamRun, block: block(.evidence), notice: false)),
                      ("a project that keeps call text on this Mac", line(teamRun, block: block(.evidence), apiAllowed: false))] {
        expect(t == scores, "PB-15 A16: evidence, \(what): scores only")
    }
    for (what, t) in [("off", line(teamRun, block: block(.off))),
                      ("no block (personal space, older server)", line(teamRun, block: nil)),
                      ("a private call", line(teamRun, block: block(.evidence), isPrivate: true)),
                      ("a call that does not sync", line(teamRun, block: block(.evidence), synced: false)),
                      ("a For me only run", line(mineRun, block: block(.evidence))),
                      ("an older team-preset run than the one sent", line(olderRun, block: block(.scores)))] {
        expect(t == none, "PB-15 A16: \(what): only you")
    }
    // the line's "synced" is the sync queue's own gate (CallSync.sends): skipped, deleted from the server here or elsewhere
    for skip in [false, true] { for rm in [false, true] { for gone in [false, true] {
        var st = CallSync.State(); st.callID = "c1"; st.skip = skip; st.removed = rm; st.deletedElsewhere = gone
        expect(CallSync.sends(st) == (!skip && !rm && !gone), "PB-15 A16: sends (skip \(skip), removed \(rm), elsewhere \(gone))")
        let stopped = [CallSync.Status.removed, .deletedElsewhere, .skipped].contains(CallSync.status(st, syncing: false))
        expect(CallSync.sends(st) == !stopped, "PB-15 A16: sends agrees with the call page's sync status")
    } } }
    var live = CallSync.State(); live.callID = "c1"
    for code in [204, 410] {
        let (after, err) = CallSync.afterDelete(live, status: code)
        for p in [CallAnalysisTeamType.Policy.scores, .evidence] {
            expect(err == nil && line(teamRun, block: block(p), synced: CallSync.sends(after)) == none,
                   "PB-15 A16: a call deleted from the server (\(code), \(p.rawValue)): only you")
        }
    }
    var elsewhere = live; elsewhere.deletedElsewhere = true
    expect(line(teamRun, block: block(.scores), synced: CallSync.sends(elsewhere)) == none, "PB-15 A16: a call deleted elsewhere: only you")
    expect(line(teamRun, block: block(.scores), synced: CallSync.sends(live)) == scores, "PB-15 A16: a live synced call: the lead sees")
    // a run the server's schema would refuse is never sent: only you
    let bad = runs([run("not-a-uuid", "regular", "team", at: "2026-12-03T10:30:00Z")])
    if let b = bad.first { expect(line(b, runs: bad, block: block(.scores)) == none, "PB-15 A16: a run that cannot be sent: only you") }
    else { expect(false, "PB-15 A16: the bad run reads") }
    // the line and the sync agree on every combination: a line other than "only you" exactly when a part is sent, and
    // "evidence" exactly when the part carries text
    for p in [CallAnalysisTeamType.Policy.off, .scores, .evidence] {
        for priv in [false, true] { for api in [false, true] { for s in [before, after] { for n in [false, true] {
            let t = line(teamRun, block: block(p), isPrivate: priv, apiAllowed: api, start: s, notice: n)
            let part = CallAnalysisSync.part(runs: all, block: block(p), isPrivate: priv, apiAllowed: api, start: s, noticeConfirmed: n, rules: rules)
            let text = ((part?["criteria"] as? [[String: Any]])?.first?["explanation"]) != nil
            expect((t != none) == (part != nil) && (t == evidence) == text,
                   "PB-15 A16: line and sync agree (\(p.rawValue), private \(priv), api \(api), after \(s == after), notice \(n))")
        } } } }
    }

    // 3) i18n of 10.1 the notice and the lines use: en and uk together, the spec's texts
    func texts(_ lang: String) -> [String: String] {
        let f = repo.appendingPathComponent("app/Resources/i18n/\(lang).json")
        let o = (try? JSONSerialization.jsonObject(with: (try? Data(contentsOf: f)) ?? Data())) as? [String: Any]
        return (o ?? [:]).compactMapValues { $0 as? String }
    }
    let en = texts("en"), uk = texts("uk")
    for k in N.keys {
        expect(!(en[k] ?? "").isEmpty && !(uk[k] ?? "").isEmpty, "PB-15 A16: \(k) in en.json and uk.json")
        expect(!(en[k] ?? "").contains("\u{2014}") && !(uk[k] ?? "").contains("\u{2014}"), "PB-15 A16: \(k) has no em dash")
    }
    expect(en["analysis.evidence_notice.ok"] == "Got it" && uk["analysis.evidence_notice.ok"] == "Зрозуміло", "PB-15 A16: the button of 10.1")
    expect((en["analysis.evidence_notice"] ?? "").hasPrefix("Your organization now shares the evidence of call analysis with your team lead")
           && (en["analysis.evidence_notice"] ?? "").contains("Quotes can include what other people on the call said."),
           "PB-15 A16: the notice says what is shared and that quotes can include others")
    expect(en["analysis.sees_scores"] == "Your team lead sees the score and the criteria, never quotes or explanations."
           && en["analysis.sees_evidence"] == "Your team lead sees the score, the criteria, the quotes, the explanations and the suggested phrases.",
           "PB-15 A16: the lines of 7.3")
}
