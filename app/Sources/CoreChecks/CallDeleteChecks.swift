import Foundation
import LiveTipsCore

/// PB-6 T1: the selection model of "Delete call…" (spec docs/specs/PB-6-delete-call-everywhere.md, 4.1; tests 1 and 10).
func callDeleteSelectionPB6() {
    typealias P = DeletePlace
    let personal = PacenoteServer.Org(id: "org-personal", name: "Mike", kind: "personal", role: "owner", plan: "free")
    let team = PacenoteServer.Org(id: "org-team", name: "Acme", kind: "team", role: "member", plan: "team")
    let mike = PacenoteServer.Me(email: "mike@example.com", name: "Mike", orgs: [personal, team], userID: "u-mike")
    let emily = PacenoteServer.Me(email: "emily@example.com", name: "Emily", orgs: [], userID: "u-emily")
    var onServer = CallSync.State(); onServer.callID = "c-1"; onServer.orgID = "org-team"

    // every place there and reachable
    var all = DeleteFacts()
    all.recordExists = true; all.localFiles = 7
    all.notionURL = "https://www.notion.so/Weekly-sync-0123456789abcdef0123456789abcdef"
    all.notionConnected = true; all.notionKind = .ownPage
    all.hubspotCallID = "901"; all.hubspotConnected = true; all.hubspotPortalOK = true
    all.serverState = onServer; all.me = mike

    func opt(_ f: DeleteFacts, _ p: P) -> DeleteOption? { CallDelete.options(f).first { $0.place == p } }
    let full = CallDelete.options(all)
    expect(full.map(\.place) == P.allCases, "PB-6 T1: every existing place is listed, in the sheet order")
    expect(full.allSatisfy { $0.exists && $0.reachable && $0.why == nil }, "PB-6 T1: all reachable when connected and signed in")

    // defaults: own data on, Notion and HubSpot off (explicit tick only)
    let d = CallDelete.defaults(full)
    expect(d.chosen == [.pacenote, .local, .server], "PB-6 T1: defaults are Pacenote, local and server: \(d.chosen)")
    expect(opt(all, .notion)?.defaultOn == false && opt(all, .hubspot)?.defaultOn == false, "PB-6 T1: Notion and HubSpot are never on by default")
    expect(CallDelete.plan(d, options: full).steps == [.server, .local, .pacenote], "PB-6 T1: the default plan runs remote first, local last")

    // a place the call does not have is not listed
    var bare = DeleteFacts(); bare.recordExists = true
    expect(CallDelete.options(bare).map(\.place) == [.pacenote], "PB-6 T1: a call with only a record lists only Pacenote")
    var noFiles = all; noFiles.localFiles = 0
    expect(opt(noFiles, .local) == nil, "PB-6 T1: no files, no local row")
    var removed = all; removed.serverState?.removed = true
    expect(opt(removed, .server) == nil, "PB-6 T1: a removed server copy is not listed")
    var elsewhere = all; elsewhere.serverState?.deletedElsewhere = true
    expect(opt(elsewhere, .server) == nil, "PB-6 T1: a copy deleted elsewhere is not listed")
    var neverSent = all; neverSent.serverState = nil
    expect(opt(neverSent, .server) == nil, "PB-6 T1: no state file, no server row")
    var noCallID = all; noCallID.serverState?.callID = ""
    expect(opt(noCallID, .server) == nil, "PB-6 T1: a state without a callID is not on the server")
    var noNotion = all; noNotion.notionURL = ""
    expect(opt(noNotion, .notion) == nil, "PB-6 T1: no notionURL, no Notion row (even with a kind)")
    var noHub = all; noHub.hubspotCallID = ""
    expect(opt(noHub, .hubspot) == nil, "PB-6 T1: no callId and not logged, no HubSpot row")
    noHub.hubspotLogged = true
    expect(opt(noHub, .hubspot)?.exists == true, "PB-6 T1: a logged call with no stored callId still has a HubSpot row")

    // server: exists without the sign-in condition; reachable only for the account that holds it
    var signedOut = all; signedOut.me = nil
    let so = opt(signedOut, .server)
    expect(so?.exists == true && so?.reachable == false && so?.why == .serverSignIn, "PB-6 T1: signed out, the server row is listed and disabled")
    expect(so?.defaultOn == false, "PB-6 T1: a disabled server row is not on by default")
    expect(!CallDelete.defaults(CallDelete.options(signedOut)).chosen.contains(.server), "PB-6 T1: signed out, server is not in the defaults")
    var other = all; other.me = emily
    expect(opt(other, .server)?.reachable == false && opt(other, .server)?.why == .serverOtherAccount, "PB-6 T1: another account cannot reach the org's call")
    var personalCall = all; personalCall.serverState?.orgID = ""
    expect(opt(personalCall, .server)?.reachable == true, "PB-6 T1: an empty orgID is the personal space, reachable when signed in")
    personalCall.me = nil
    expect(opt(personalCall, .server)?.why == .serverSignIn, "PB-6 T1: a personal call while signed out needs a sign-in")
    var inPersonalOrg = all; inPersonalOrg.serverState?.orgID = "org-personal"
    expect(opt(inPersonalOrg, .server)?.reachable == true, "PB-6 T1: an org in me's orgs is reachable")

    // Notion: unconfirmed (an old call, D4) is disabled whatever the connection; not connected is its own reason
    var old = all; old.notionKind = nil
    expect(opt(old, .notion)?.kind == .unconfirmed && opt(old, .notion)?.why == .notionUnconfirmed, "PB-6 T1: no kind is unconfirmed")
    var unconf = all; unconf.notionKind = .unconfirmed
    expect(opt(unconf, .notion)?.reachable == false && opt(unconf, .notion)?.why == .notionUnconfirmed, "PB-6 T1: unconfirmed is disabled")
    unconf.notionConnected = false
    expect(opt(unconf, .notion)?.why == .notionUnconfirmed, "PB-6 T1: unconfirmed wins over not connected (connecting does not help)")
    var notionOff = all; notionOff.notionConnected = false
    expect(opt(notionOff, .notion)?.exists == true && opt(notionOff, .notion)?.why == .notionNotConnected, "PB-6 T1: Notion not connected is listed and disabled")
    var section = all; section.notionKind = .sectionOnPMPage
    expect(opt(section, .notion)?.reachable == true && opt(section, .notion)?.kind == .sectionOnPMPage, "PB-6 T1: a section on the PM's page is reachable")

    // HubSpot: not connected, then the portal check
    var hubOff = all; hubOff.hubspotConnected = false
    expect(opt(hubOff, .hubspot)?.why == .hubspotNotConnected, "PB-6 T1: HubSpot not connected is disabled")
    var hubPortal = all; hubPortal.hubspotPortalOK = false
    expect(opt(hubPortal, .hubspot)?.reachable == false && opt(hubPortal, .hubspot)?.why == .hubspotPortal, "PB-6 T1: a failed portal check is disabled")

    // an existing but unreachable place is never executed, even when passed in chosen
    let soOpts = CallDelete.options(signedOut)
    expect(!CallDelete.plan(DeleteSelection(chosen: [.server]), options: soOpts).steps.contains(.server), "PB-6 T1: an unreachable place is never planned")
    expect(CallDelete.toggle(DeleteSelection(), .server, on: true, options: soOpts).chosen.isEmpty, "PB-6 T1: an unreachable place cannot be ticked")
    expect(!CallDelete.plan(DeleteSelection(chosen: [.notion]), options: CallDelete.options(bare)).steps.contains(.notion),
           "PB-6 T1: a place the call does not have is never planned")

    // local forces pacenote; unticking pacenote unticks local
    let ticked = CallDelete.toggle(DeleteSelection(), .local, on: true, options: full)
    expect(ticked.chosen == [.local, .pacenote], "PB-6 T1: ticking local also ticks Pacenote")
    expect(CallDelete.toggle(ticked, .pacenote, on: false, options: full).chosen.isEmpty, "PB-6 T1: unticking Pacenote unticks local")
    expect(CallDelete.toggle(ticked, .local, on: false, options: full).chosen == [.pacenote], "PB-6 T1: unticking local keeps Pacenote (today's hide)")
    expect(CallDelete.plan(DeleteSelection(chosen: [.local]), options: full).steps == [.local, .pacenote], "PB-6 T1: a plan with local always has Pacenote")

    // Notion alone and HubSpot alone are valid; the call stays in Pacenote
    let notionOnly = CallDelete.plan(DeleteSelection(chosen: [.notion]), options: full)
    expect(notionOnly.steps == [.notion], "PB-6 T1: Notion alone is a valid delete")
    let hubOnly = CallDelete.plan(DeleteSelection(chosen: [.hubspot]), options: full)
    expect(hubOnly.steps == [.hubspot], "PB-6 T1: HubSpot alone is a valid delete")
    expect(CallDelete.canConfirm(DeleteSelection(chosen: [.hubspot]), options: full), "PB-6 T1: HubSpot alone enables Delete")
    expect(!CallDelete.canConfirm(DeleteSelection(), options: full), "PB-6 T1: nothing ticked, Delete is disabled")
    expect(!CallDelete.canConfirm(DeleteSelection(chosen: [.server]), options: soOpts), "PB-6 T1: only an unreachable place ticked, Delete is disabled")

    // the full order: remote first, local last, the record at the end
    let everything = CallDelete.plan(DeleteSelection(chosen: Set(P.allCases)), options: full)
    expect(everything.steps == [.hubspot, .notion, .server, .local, .pacenote], "PB-6 T1: order HubSpot, Notion, server, local, Pacenote")

    // raw values are stable: T2 writes them into the journal and the ledger
    expect(P.allCases.map(\.rawValue) == ["pacenote", "local", "notion", "hubspot", "server"], "PB-6 T1: place raw values")
    expect(NotionKind.allCases.map(\.rawValue) == ["ownPage", "sectionOnPMPage", "unconfirmed"], "PB-6 T1: NotionKind raw values")
    let enc = try? JSONEncoder().encode(everything)
    expect(enc.flatMap { try? JSONDecoder().decode(DeletePlan.self, from: $0) } == everything, "PB-6 T1: a plan round-trips through JSON")

    // test 10: nothing before confirm. Options, defaults, toggles and the plan are pure values of the facts.
    expect(CallDelete.options(all) == full && CallDelete.plan(d, options: full) == CallDelete.plan(d, options: full),
           "PB-6 T1: the same facts give the same options and plan")
    let src = (try? String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("LiveTipsCore/CallDelete.swift"), encoding: .utf8)) ?? ""
    expect(!src.isEmpty, "PB-6 T1: CallDelete.swift is readable for the no-write scan")
    for api in ["FileManager", "removeItem", "trashItem", "write(to", "createFile", "URLSession", "URLRequest", "Process(",
                "NotionAPI", "PyTool", "UserDefaults", "contentsOfFile", "Data(contentsOf"] {
        expect(!src.contains(api), "PB-6 T1: the selection model performs no I/O (\(api))")
    }
}
