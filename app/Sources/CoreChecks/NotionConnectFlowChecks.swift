import Foundation
import LiveTipsCore

/// PB-297 (tester report PREP-57, Dev 0.33.0): Settings > Integrations > Notion hung in "connecting" when the browser
/// never came back (a closed tab, a cancelled consent, a server that did not answer): the spinner never ended and the
/// row's menu (Reconnect, Disconnect) was disabled while busy, so the account could not be changed. The connect attempt
/// is now NotionConnectFlow; these checks pin its rules and the row that uses it.
func notionConnectFlowPB297() {
    typealias F = NotionConnectFlow
    let t0 = Date(timeIntervalSince1970: 1_800_000_000)

    // 1. the reproduction: an attempt that never gets the callback ends on its own, at most 2 minutes later
    var f = F()
    let a = f.start(now: t0)
    expect(f.phase == .waiting && f.busy, "PB-297: Connect waits for the browser")
    expect(F.timeout <= 120 && F.timeout > 0, "PB-297: the wait is at most 2 minutes")
    expect(!f.expire(a, now: t0.addingTimeInterval(F.timeout - 1), message: "late"), "PB-297: no timeout before the deadline")
    expect(f.phase == .waiting, "PB-297: still waiting before the deadline")
    expect(f.expire(a, now: t0.addingTimeInterval(F.timeout), message: "Notion did not answer"), "PB-297: the deadline ends the attempt")
    expect(f.phase == .failed("Notion did not answer") && !f.busy, "PB-297: after the timeout the row shows the error, no spinner")
    expect(f.actions(connected: false, signedIn: true).contains(.tryAgain), "PB-297: a timed-out connect offers Try again")
    // a late callback of the timed-out attempt changes nothing
    expect(!f.claiming(a, now: t0.addingTimeInterval(F.timeout + 5)) && !f.finish(a) && !f.current(a),
           "PB-297: a late answer of a timed-out attempt is ignored")
    expect(f.phase == .failed("Notion did not answer"), "PB-297: the error stays after a late answer")

    // 2. Cancel stops the attempt at once, in every busy phase
    for phase in ["waiting", "claiming", "settingUp"] {
        var g = F()
        let b = phase == "settingUp" ? g.start(.setup, now: t0) : g.start(now: t0)
        if phase == "claiming" { g.claiming(b, now: t0) }
        expect(g.actions(connected: true, signedIn: true).contains(.cancel)
               && g.actions(connected: false, signedIn: true).contains(.cancel), "PB-297: Cancel is shown while \(phase)")
        g.cancel()
        expect(g.phase == .idle && !g.busy && !g.current(b), "PB-297: Cancel while \(phase) ends the attempt at once")
        expect(!g.finish(b, error: "late") && g.phase == .idle, "PB-297: an answer after Cancel (\(phase)) is ignored")
    }
    var idle = F()
    idle.cancel()
    expect(idle.phase == .idle && !idle.actions(connected: false, signedIn: true).contains(.cancel),
           "PB-297: no Cancel and no change when nothing runs")

    // 3. a callback, a consent cancelled in the browser, a closed tab
    var ok = F()
    let c = ok.start(now: t0)
    expect(ok.claiming(c, now: t0.addingTimeInterval(100)), "PB-297: the handoff starts the claim")
    expect(ok.deadline == t0.addingTimeInterval(100 + F.timeout), "PB-297: the claim gets its own deadline")
    expect(!ok.expire(c, now: t0.addingTimeInterval(F.timeout + 1), message: "x"), "PB-297: the browser's deadline does not end the claim")
    expect(ok.settingUp(c) && ok.deadline == nil && ok.busy && ok.kind == .setup,
           "PB-297: setup after the claim has no deadline, and Try again from here runs the setup again")
    expect(!ok.expire(c, now: t0.addingTimeInterval(10_000), message: "x"), "PB-297: setup is never timed out (the token is saved)")
    expect(ok.finish(c) && ok.phase == .idle && !ok.busy, "PB-297: a connect that worked ends idle")
    var denied = F()
    let d = denied.start(now: t0)
    expect(denied.finish(d, error: "denied") && denied.error == "denied", "PB-297: a consent cancelled in the browser shows its error")
    var closed = F()
    let e = closed.start(now: t0)
    expect(closed.browserClosed(e) && closed.phase == .idle, "PB-297: the receiver stopping without an answer ends the wait")
    var claimHang = F()
    let h = claimHang.start(now: t0)
    claimHang.claiming(h, now: t0)
    expect(claimHang.expire(h, now: t0.addingTimeInterval(F.timeout), message: "server"), "PB-297: a claim the server never answers times out")

    // 4. Reconnect replaces the running attempt; the old one's answers are ignored
    var r = F()
    let r1 = r.start(now: t0)
    let r2 = r.start(now: t0.addingTimeInterval(30))
    expect(r2 != r1 && !r.current(r1) && r.current(r2), "PB-297: a second Connect replaces the first")
    expect(!r.claiming(r1, now: t0.addingTimeInterval(31)) && r.phase == .waiting, "PB-297: the first attempt's handoff is ignored")
    expect(!r.expire(r2, now: t0.addingTimeInterval(F.timeout + 1), message: "x"), "PB-297: the first attempt's timer does not end the second")
    expect(r.expire(r2, now: t0.addingTimeInterval(30 + F.timeout), message: "x"), "PB-297: the second attempt has its own deadline")

    // 5. the menu works in every state: Reconnect and Disconnect are always there for a connected workspace
    var states: [(String, F)] = [("idle", F())]
    var w = F(); w.start(now: t0); states.append(("waiting", w))
    var cl = F(); let cn = cl.start(now: t0); cl.claiming(cn, now: t0); states.append(("claiming", cl))
    var su = F(); su.start(.setup, now: t0); states.append(("settingUp", su))
    var fl = F(); fl.fail("Notion asks to connect again"); states.append(("failed or expired token", fl))
    for (name, s) in states {
        let acts = s.actions(connected: true, signedIn: true)
        expect(acts.contains(.reconnect) && acts.contains(.disconnect), "PB-297: Reconnect and Disconnect work while \(name)")
    }
    expect(!w.actions(connected: true, signedIn: true).contains(.createDatabases)
           && F().actions(connected: true, signedIn: true).contains(.createDatabases),
           "PB-297: Create Pacenote's databases waits until nothing runs")
    expect(F().actions(connected: false, signedIn: true).contains(.connect)
           && !F().actions(connected: false, signedIn: false).contains(.connect)
           && !w.actions(connected: false, signedIn: true).contains(.connect),
           "PB-297: Connect needs an account and no running attempt")

    // 6. a failure outside an attempt (a refused refresh token) stops a running attempt too
    var x = F()
    let xa = x.start(now: t0)
    x.fail("refused")
    expect(x.phase == .failed("refused") && !x.current(xa) && x.kind == .connect, "PB-297: an outside failure ends the attempt")
    x.cancel()
    expect(x.phase == .idle, "PB-297: Disconnect after a failure leaves the row idle")

    // 7. Disconnect removes both Keychain records, so the row shows Connect
    expect(Set(F.disconnectKeys.map(\.rawValue)) == ["notion_oauth", "notion_token"], "PB-297: Disconnect removes notion_oauth and notion_token")

    // 8. Reconnect with another account replaces the token and the workspace name (and starts a new root page)
    let old = NotionOAuthRecord(accessToken: "access-old", refreshToken: "refresh-old", workspaceID: "ws-mike",
                                workspaceName: "Mike's workspace", botID: "bot-1", rootPageID: "root-mike")
    let pair: [String: Any] = ["access_token": "access-new", "refresh_token": "refresh-new", "workspace_id": "ws-emily",
                               "workspace_name": "Emily's workspace", "bot_id": "bot-2"]
    let n = NotionOAuthRecord.from(pair: pair, keeping: old)
    expect(n?.accessToken == "access-new" && n?.refreshToken == "refresh-new" && n?.workspaceName == "Emily's workspace"
           && n?.workspaceID == "ws-emily" && n?.rootPageID == nil, "PB-297: another workspace replaces the token, the name and the root page")

    // 9. the row uses the flow: the menu is not disabled while busy, a Cancel is offered with a workspace connected,
    //    Disconnect removes every disconnectKeys record and a timer ends the attempt (the reproduction of PREP-57)
    let src = (try? String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("LiveTips/NotionAuth.swift"), encoding: .utf8)) ?? ""
    expect(!src.isEmpty, "PB-297: NotionAuth.swift is read")
    let view = src.components(separatedBy: "struct NotionConnectSection").dropFirst().first ?? ""
    // the modifiers chained on the menu (the lines starting with "." right after its label), whatever the indent
    let menuTail = view.components(separatedBy: "label: { Image(systemName: \"ellipsis.circle\") }").dropFirst().first ?? ""
    let menuModifiers = menuTail.split(whereSeparator: \.isNewline)
        .prefix { $0.trimmingCharacters(in: .whitespaces).hasPrefix(".") }
    expect(!view.isEmpty && !menuModifiers.isEmpty && !menuModifiers.contains { $0.contains(".disabled(") },
           "PB-297: the row's menu is not disabled while busy")
    expect(!view.contains("Menu {") || view.contains("can(.disconnect)"), "PB-297: the menu's Disconnect follows the flow's actions")
    expect(view.components(separatedBy: "can(.cancel)").count >= 3, "PB-297: Cancel shows in both the connected and the new row")
    expect(src.contains("for k in NotionConnectFlow.disconnectKeys"), "PB-297: Disconnect removes every key the flow names")
    expect(src.contains("flow.expire("), "PB-297: a timer ends an attempt that gets no callback")
}
