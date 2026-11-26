import Foundation
import LiveTipsCore

/// PB-132 (owner 26.11): an AI with no credit or quota, one check group per acceptance line.
func aiCreditPB132() {
    typealias C = AICredit
    let chain = AIChain.defaults(localOn: false)
    let credit = AIOut.State(down: true, reason: "credit", since: 1000, checked: 1000)
    // 1. its own state: no credit (API) and the plan limit (account) are "no credit or quota"; a rejected key, a
    // signed-out account and a passing error are not
    expect(C.isOut(credit) && C.isOut(AIOut.State(down: true, reason: "limit")), "PB-132 a1: credit and limit are no credit or quota")
    for r in ["auth", "error", "missing", "no_key", ""] {
        expect(!C.isOut(AIOut.State(down: true, reason: r)), "PB-132 a1: \(r.isEmpty ? "no reason" : r) is not no credit")
    }
    expect(!C.isOut(AIOut.State(down: false, reason: "credit")) && !C.isOut(nil), "PB-132 a1: an AI that answers again is not out")
    expect(AIKeyRejected.mark(route: "gemini", reason: "credit", text: "Gemini: HTTP 429 (RESOURCE_EXHAUSTED credit-depleted)", previous: nil) == nil,
           "PB-132 a1: no credit never marks the key rejected")
    // 2. the cheap check: at most once per 30 min per route, only the AIs the jobs use, never the local model or a
    // rejected key
    expect(C.checkDue(last: nil, now: 5000) && !C.checkDue(last: 5000, now: 5000 + 1799) && C.checkDue(last: 5000, now: 5000 + 1800),
           "PB-132 a2: at most once per 30 minutes")
    expect(C.checkDue(last: 9000, now: 5000), "PB-132 a2: a clock set back checks again")
    // fix round 7 (review, 55): an AI marked out by a real request after a passed check is checked at the next trigger
    expect(C.checkDue(last: 5000, now: 5000 + 60, out: true) && !C.checkDue(last: 5000, now: 5000 + 60, out: false),
           "PB-132 a2: an AI out for credit is due again before 30 minutes")
    let routes = C.checkRoutes(chosen: ["prep": "code", "tips": "gemini", "after": "gemini"], connected: ["code", "gemini", "openai"], rejected: [])
    expect(routes == ["code", "gemini"], "PB-132 a2: one check per AI the jobs use (\(routes))")
    expect(C.checkRoutes(chosen: ["prep": "local", "tips": "openai", "after": "api"], connected: ["local", "openai", "api"], rejected: ["openai"]) == ["api"],
           "PB-132 a2: never the local model or a rejected key")
    expect(C.checkRoutes(chosen: ["prep": "codex", "tips": "codex", "after": "codex"], connected: [], rejected: []).isEmpty,
           "PB-132 a2: an AI that is not connected is not checked")
    // fix round 8 (review): a backup that is out is checked again (a top-up clears its row), one that answers is not
    let bk = C.checkRoutes(chosen: ["prep": "code", "tips": "code", "after": "code"], connected: ["code", "gemini", "openai"], rejected: [],
                           orders: ["after": ["code", "gemini", "openai"]], outNow: ["gemini"])
    expect(bk == ["code", "gemini"], "PB-132 a2: an out backup is checked, a working one is not (\(bk))")
    expect(C.checkRoutes(chosen: ["after": "code"], connected: ["code", "gemini"], rejected: ["gemini"],
                         orders: ["after": ["code", "gemini"]], outNow: ["gemini"]) == ["code"],
           "PB-132 a2: an out backup with a rejected key is not checked")
    // 3. the warning before the call names the AI that takes over, or says the notes will not be made
    let chosen = ["prep": "gemini", "tips": "api", "after": "gemini"]
    var w = C.warnings(chosen: chosen, chain: chain, connected: ["gemini", "code", "api"], auto: true, out: ["gemini": credit], rejected: [])
    expect(w == [C.Warning(job: "after", route: "gemini", fallback: "code")], "PB-132 a3: notes on Gemini with no credit go to the Claude account (\(w))")
    w = C.warnings(chosen: chosen, chain: chain, connected: ["gemini"], auto: true, out: ["gemini": credit], rejected: [])
    expect(w == [C.Warning(job: "after", route: "gemini", fallback: nil)], "PB-132 a3: no other AI: notes will not be made")
    w = C.warnings(chosen: chosen, chain: chain, connected: ["gemini", "code", "api"], auto: false, out: ["gemini": credit], rejected: [])
    expect(w.first?.fallback == nil, "PB-132 a3: automatic switching off: nothing takes over")
    w = C.warnings(chosen: chosen, chain: chain, connected: ["gemini", "code", "openai"], auto: true,
                   out: ["gemini": credit, "code": AIOut.State(down: true, reason: "limit")], rejected: [])
    expect(w.first?.fallback == "openai", "PB-132 a3: the fallback skips an AI out of quota too (\(w))")
    w = C.warnings(chosen: chosen, chain: chain, connected: ["gemini", "code", "openai"], auto: true,
                   out: ["gemini": credit, "code": AIOut.State(down: true, reason: "auth")], rejected: ["openai"])
    expect(w.first?.fallback == nil, "PB-132 a3: never a signed-out account or a rejected key as the fallback (\(w))")
    // fix round 8 (review): never an AI past its monthly spending limit, which the engine skips
    let capIn = AIStatus.Input(connected: ["gemini", "openai", "code"], chosen: chosen, chain: chain,
                               spend: ["openai": 20], limits: ["openai": 20, "gemini": 50], now: 2000)
    expect(AIStatus.cappedRoutes(capIn) == ["openai"], "PB-132 a3: OpenAI at its monthly limit is capped, Gemini under it is not")
    w = C.warnings(chosen: chosen, chain: chain, connected: ["gemini", "openai"], auto: true,
                   out: ["gemini": credit], rejected: [], capped: AIStatus.cappedRoutes(capIn))
    expect(w.first?.fallback == nil, "PB-132 a3: a capped AI is not named as the fallback (\(w))")
    // fix round 1: an AI down for a passing error is named only when no AI that answers is left
    let passing = AIOut.State(down: true, reason: "error", since: 1000, checked: 1000)
    w = C.warnings(chosen: chosen, chain: chain, connected: ["gemini", "code", "openai"], auto: true,
                   out: ["gemini": credit, "code": passing], rejected: [])
    expect(w.first?.fallback == "openai", "PB-132 a3: the fallback skips an AI down for a passing error (\(w))")
    w = C.warnings(chosen: chosen, chain: chain, connected: ["gemini", "code"], auto: true, out: ["gemini": credit, "code": passing], rejected: [])
    expect(w.first?.fallback == "code", "PB-132 a3: still named when it is the only one left (\(w))")
    w = C.warnings(chosen: ["tips": "gemini", "after": "gemini"], chain: chain, connected: ["gemini", "api"], auto: true,
                   out: ["gemini": credit], rejected: [])
    expect(w.map(\.job) == ["after", "tips"], "PB-132 a3: one warning for the notes and one for the tips")
    expect(C.warnings(chosen: chosen, chain: chain, connected: ["gemini", "code"], auto: true, out: [:], rejected: []).isEmpty,
           "PB-132 a3: no warning while the AI has credit")
    // the warning stays while the recheck is due (keyed on the state, not on when it is checked again)
    let old = AIOut.State(down: true, reason: "credit", since: 10, checked: 10)
    expect(AIOut.due(old, now: 100_000) && C.warnings(chosen: chosen, chain: chain, connected: ["gemini"], auto: true, out: ["gemini": old], rejected: []).count == 1,
           "PB-132 a3: the warning does not vanish every 15 minutes")
    let reset = AIOut.State(down: true, reason: "limit", since: 10, checked: 10, until: 500)
    expect(C.isOut(reset, now: 400) && !C.isOut(reset, now: 500), "PB-132 a3: an account limit ends at its reset time")
    expect(C.warnings(chosen: ["after": "code"], chain: chain, connected: ["code"], auto: true, out: ["code": reset], rejected: [], now: 600).isEmpty,
           "PB-132 a3: no stale warning after the reset time, as the status icon shows OK")
    // 5. Settings > AI and the health badge: "no credit or quota", red, with the billing page
    var inp = AIStatus.Input(connected: ["gemini", "code"], chosen: ["tips": "gemini", "prep": "code", "after": "gemini"], chain: chain,
                             out: ["gemini": credit], now: 2000)
    var rows = AIStatus.rows(inp)
    expect(rows.first { $0.route == "gemini" }?.status.key == "ai.status.state.noCredit" && AIStatus.level(rows) == .out,
           "PB-132 a5: the badge says no credit or quota, red")
    inp.now = 100_000          // the recheck is due: still no credit, not "checking"
    rows = AIStatus.rows(inp)
    expect(rows.first { $0.route == "gemini" }?.status.key == "ai.status.state.noCredit", "PB-132 a5: stays no credit until a check passes")
    inp.out = ["gemini": AIOut.State(down: true, reason: "auth", since: 1000, checked: 1000)]
    expect(AIStatus.rows(inp).first { $0.route == "gemini" }?.status.key != "ai.status.state.noCredit", "PB-132 a5: a rejected key is not shown as no credit")
    for r in ["api", "code", "openai", "codex", "gemini"] {
        expect(C.billingURL(r)?.scheme == "https", "PB-132 a5: a billing page for \(r)")
    }
    expect(C.billingURL("local") == nil, "PB-132 a5: the local model has no billing page")
    // fix round 8: the billing pages checked on 26.11 (Anthropic console, OpenAI billing overview, Google's own error
    // body "go to AI Studio at https://ai.studio/projects")
    expect(C.billingURLs["api"] == "https://console.anthropic.com/settings/billing"
           && C.billingURLs["openai"] == "https://platform.openai.com/settings/organization/billing/overview"
           && C.billingURLs["gemini"] == "https://ai.studio/projects", "PB-132 a5: the verified billing pages")
    // fix round 8: a used-up Gemini quota is its own state, "quota reached", apart from no credit; it still warns
    let quota = AIOut.State(down: true, reason: "quota", since: 1000, checked: 1000)
    inp.out = ["gemini": quota]
    inp.now = 2000
    expect(AIStatus.rows(inp).first { $0.route == "gemini" }?.status.key == "ai.status.state.quotaReached",
           "PB-132 a5: a used-up quota shows quota reached, not no credit")
    inp.now = 100_000
    expect(AIStatus.rows(inp).first { $0.route == "gemini" }?.status.key == "ai.status.state.quotaReached",
           "PB-132 a5: quota reached stays until a check passes")
    expect(C.isOut(quota) && C.warnings(chosen: chosen, chain: chain, connected: ["gemini", "code"], auto: true,
                                       out: ["gemini": quota], rejected: []).first?.fallback == "code",
           "PB-132 a3: a used-up quota warns before the call and names the AI that takes over")
    // 4. the call page says which AI made the notes
    let notes = "## Meeting notes\n\n### TL;DR\nDone.\n\nCoverage: numbers 4/4. Made 2026-11-26 10:20 by gemini-3.5-flash via gemini.\n"
    expect(MeetingNotes.madeVia(notes) == "gemini", "PB-132 a4: the notes name the AI that made them")
    expect(MeetingNotes.madeVia("Coverage: numbers 4/4. Made 2026-11-05 10:20 by claude-sonnet-5-5.\n") == nil, "PB-132 a4: older notes name none")
    expect(MeetingNotes.madeVia("Made by Mike via email.") == nil, "PB-132 a4: only a known AI route")
    // fix round 1: a note line that looks like the coverage line never wins over it, and the parsed notes carry it
    let tricky = "## Meeting notes\n\n### TL;DR\nMade the fix via code.\n\nCoverage: numbers 4/4. Made 2026-11-26 10:20 by gemini-3.5-flash via gemini.\n"
    expect(MeetingNotes.madeVia(tricky) == "gemini", "PB-132 a4: the last match, the coverage line")
    expect(MeetingNotes.madeVia("### TL;DR\nMade the fix via code.\n\nCoverage: numbers 4/4. Made 2026-11-05 10:20 by claude-sonnet-5-5.\n") == nil,
           "PB-132 a4: older notes with a note line like the coverage line name none")
    expect(MeetingNotes.parse(tricky)?.madeVia == "gemini" && MeetingNotes.parse("## Meeting notes\n\n### TL;DR\nDone.\n")?.madeVia == "",
           "PB-132 a4: the parsed notes say which AI made them, so the call page does not read the file again")
    // fix round 2: the error rules the app reads (AIRoute.outReason) are tested here, the same texts the engine's
    // providers write (tests/test_no_credit_pb132.py)
    let rules: [(String, String, String?)] = [
        ("gemini", "Gemini: HTTP 429 (RESOURCE_EXHAUSTED credit-depleted)", "credit"),
        ("gemini", "Gemini: HTTP 429 (RESOURCE_EXHAUSTED daily-quota)", "quota"),
        // fix round 8: Google's "exceeded your current quota" is quota reached, apart from no credit; the guessed
        // OpenAI code billing_not_active and a Claude API 400 without "credit balance is too low" are not no credit
        ("gemini", "Gemini: HTTP 429 (RESOURCE_EXHAUSTED quota-reached)", "quota"),
        ("gemini", "Gemini: credit-depleted", "credit"),
        ("openai", "OpenAI: HTTP 429 (credit_balance_exhausted insufficient_quota)", "credit"),
        ("openai", "OpenAI: HTTP 429 (billing_not_active)", nil),
        ("api", "Error code: 400 - your credit balance changed", nil),
        ("gemini", "Gemini: HTTP 400 (FAILED_PRECONDITION)", "credit"),
        ("gemini", "Gemini: HTTP 429 (RESOURCE_EXHAUSTED)", nil),
        ("gemini", "Gemini: HTTP 400 (INVALID_ARGUMENT)", nil),
        ("gemini", "Gemini: HTTP 503 (UNAVAILABLE)", nil),
        ("gemini", "Gemini: HTTP 403 (PERMISSION_DENIED)", "auth"),
        ("openai", "OpenAI: HTTP 429 (insufficient_quota)", "credit"),
        ("openai", "OpenAI: HTTP 429 (rate_limit_exceeded)", nil),
        ("openai", "OpenAI: HTTP 401", "auth"),
        ("api", "Anthropic: billing_error", "credit"),
        ("api", "Your credit balance is too low to access the Anthropic API.", "credit"),
        ("api", "Anthropic: rate_limit_error", nil),
        ("code", "ClaudeCode: You've hit your limit · resets 3pm (Europe/Kyiv)", "limit"),
        ("code", "ClaudeCode: Claude usage limit reached. Your limit will reset at 5pm", "limit"),
        ("code", "ClaudeCode: 5-hour limit reached", "limit"),
        ("code", "ClaudeCode: 5-hour limit reached|1764291429", "limit"),
        ("code", "ClaudeCode: API Error: 429 rate limit reached", nil),
        ("code", "ClaudeCode: prompt is too long: context limit reached", nil),
        ("code", "ClaudeCode: request timed out", nil),
        // fix round 3: the plan limit only by its own phrases (AICredit.planLimitWords, routing.PLAN_LIMIT_WORDS)
        ("code", "ClaudeCode: output token limit exceeded", nil),
        ("code", "ClaudeCode: file size limit", nil),
        ("code", "ClaudeCode: max turns limit reached", nil),
        ("code", "ClaudeCode: Request exceeds the 20 MB limit", nil),
        ("code", "ClaudeCode: weekly limit", "limit"),
        ("code", "ClaudeCode: 5-hour limit", "limit"),
        // fix round 4: texts of the installed Claude Code CLI 2.1.331
        ("code", "ClaudeCode: You've hit your session limit", "limit"),
        ("code", "ClaudeCode: You're out of usage credits", "limit"),
        ("code", "ClaudeCode: Your org is out of usage \u{B7} add funds to continue", "limit"),
        ("code", "ClaudeCode: Opus weekly limit reached", "limit"),
        ("code", "ClaudeCode: Claude AI usage limit reached|1793977200", "limit"),
        ("codex", "Codex: usage limit reached (try again at 12:48 PM)", "limit"),
        ("codex", "Codex: stream error: rate limit reached, retrying", nil),
    ]
    for (r, text, want) in rules {
        expect(C.outReason(r, text) == want, "PB-132 r2: \(r) \"\(text)\" is \(want ?? "a passing error")")
    }
    // fix round 5 (review, 50): the cases pytest runs on livetips_m0.routing.out_reason give the same reason here
    let shared = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("spikes/m0/tests/fixtures/out_reason_cases_pb132.json")
    let sharedCases = ((try? JSONSerialization.jsonObject(with: (try? Data(contentsOf: shared)) ?? Data())) as? [String: Any])?["cases"] as? [[Any]] ?? []
    expect(sharedCases.count >= 30, "PB-132 r5: the shared out reason cases load (\(sharedCases.count))")
    for c in sharedCases {
        guard c.count == 3, let r = c[0] as? String, let text = c[1] as? String else { expect(false, "PB-132 r5: a shared case is [route, text, reason]"); continue }
        let want = c[2] as? String
        expect(C.outReason(r, text) == want, "PB-132 r5: shared \(r) \"\(text)\" is \(want ?? "a passing error")")
    }
    expect(C.outReason("codex", "Codex: You've hit your session limit") == nil, "PB-132 r5: a Claude plan-limit phrase is not a Codex limit")
    // fix round 5 (review, 60): the check asks the model of each job that uses the route
    expect(C.checkJobs(route: "gemini", chosen: ["prep": "code", "tips": "gemini", "after": "gemini"]) == ["tips", "after"],
           "PB-132 r5: the check asks the tips and the notes model of a Gemini key")
    expect(C.checkJobs(route: "openai", chosen: ["prep": "code", "tips": "gemini", "after": "gemini"]).isEmpty,
           "PB-132 r5: a route no job uses asks nothing")
    // fix round 6 (review, 50): a job that has the route as a backup has its model asked too
    expect(C.checkJobs(route: "gemini", chosen: ["prep": "code", "tips": "gemini", "after": "code"],
                       orders: ["prep": ["code", "gemini"], "tips": ["gemini"], "after": ["code", "api"]]) == ["prep", "tips"],
           "PB-132 r6: the check asks the model of a job that falls back to the Gemini key")
    // fix round 2: a check with no answer (offline at launch) is not kept, so the next trigger checks again
    expect(C.keepChecked(status: 0, out: false, at: 5000) == 5000, "PB-132 a2: a check that found the AI working waits 30 minutes")
    expect(C.keepChecked(status: C.precheckNoAnswer, out: false, at: 5000) == nil && C.keepChecked(status: nil, out: false, at: 5000) == nil
           && C.keepChecked(status: 1, out: false, at: 5000) == nil, "PB-132 a2: a check with no answer, or that did not run, is repeated next time")
    // fix round 4: a check that found no credit is repeated at the next trigger, so a top-up clears the warning there
    expect(C.keepChecked(status: 0, out: true, at: 5000) == nil, "PB-132 a2: a check that found the AI out is repeated next time")
    // 7. texts in EN and UK, no long dash
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func keys(_ lang: String) -> [String: String] {
        let d = (try? Data(contentsOf: app.appendingPathComponent("Resources/i18n/\(lang).json"))) ?? Data()
        return ((try? JSONSerialization.jsonObject(with: d)) as? [String: String]) ?? [:]
    }
    let en = keys("en"), uk = keys("uk")
    let used = ["ai.reason.credit", "ai.credit.alert", "ai.credit.billing", "ai.credit.warn.after.fallback", "ai.credit.warn.after.none",
                "ai.credit.warn.tips.fallback", "ai.credit.warn.tips.none", "ai.status.state.noCredit", "page.mn.madeBy",
                "ai.status.state.quotaReached", "ai.reason.quota"]
    for k in used {
        expect(en[k]?.isEmpty == false && uk[k]?.isEmpty == false, "PB-132 a7: \(k) in EN and UK")
        expect(!(en[k] ?? "").contains("\u{2014}") && !(uk[k] ?? "").contains("\u{2014}"), "PB-132 a7: \(k) has no long dash")
    }
    expect((en["ai.credit.warn.after.none"] ?? "").contains("Notes will not be made"), "PB-132 a3: the words the owner asked for")
    expect((en["ai.credit.warn.after.fallback"] ?? "").contains("{fallback}") && (uk["ai.credit.warn.after.fallback"] ?? "").contains("{fallback}"),
           "PB-132 a3: the warning names the AI that takes over")
}
