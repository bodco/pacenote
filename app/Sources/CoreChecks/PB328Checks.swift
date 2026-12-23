import Foundation
import LiveTipsCore

/// PB-328: a member's own call of an organization project disappeared from the member's list once the worker wiped its
/// files (every object confirmed), and the organization project could not be picked in the past calls' project filter.
/// The call lies at `<support>/workspace/<store id>/live/...`; after the wipe its `<stem>.sync.json` is gone too, so the
/// list read it as a personal call, and the project filter compared the workspace folder with the project's root.
/// CoreChecks links LiveTipsCore only: the rules are pure there (CallHistoryPlaces) and the app's lists call them.
func pb328Checks() {
    let support = "/tmp/pn328-support"
    let ws = WorkspaceService.root(support: support)
    let mike = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", emily = "cccccccc-cccc-cccc-cccc-cccccccccccc"
    let team = "org-team", personal = "org-mike-personal"

    // the member's project, linked to the organization project, kept on the server (M3)
    var acme = Project(name: "Acme", slug: "acme", root: "/tmp/pn328/Acme")
    acme.evidenceUid = "55555555-5555-5555-5555-555555555555"
    acme.orgProjectID = "op-1"; acme.orgProjectOrg = team
    acme.storageMode = .serverCopy
    var own = Project(name: "Home", slug: "home", root: "/tmp/pn328/Home")      // a personal project in M1
    own.storageMode = .local
    let folder = WorkspaceService.projectID(acme)
    let call = ws + "/" + folder + "/live/2026-12-23-weekly-sync/2026-12-23-1000-weekly-sync.app.md"
    let personalCall = own.root + "/live/2026-12-22-planning/2026-12-22-0900-planning.app.md"

    // 1) all objects confirmed, the files wiped: the record stays in the history (before the upload the file is on disk)
    let modes: ([Project]) -> [(name: String, mode: StorageMode)] = { $0.map { ($0.name, CallSync.mode(of: $0, flagOn: true)) } }
    expect(CallHistoryPlaces.keepsWithoutFile(call, project: "Acme", places: modes([acme, own]), workspaceRoot: ws),
           "PB-328: a member's wiped call of an organization project stays in the list")

    // the Mac's registry reads another mode (another account signed in between, or the project moved back to M1): kept
    var acmeLocal = acme; acmeLocal.storageMode = .local
    expect(CallHistoryPlaces.keepsWithoutFile(call, project: "Acme", places: modes([acmeLocal, own]), workspaceRoot: ws),
           "PB-328: a wiped call with a server copy is never dropped because of the mode this Mac reads now")
    expect(CallHistoryPlaces.keepsWithoutFile(call, project: "Acme", places: [], workspaceRoot: ws),
           "PB-328: a wiped call of a project this Mac does not list (another account's registry) stays")
    expect(!CallHistoryPlaces.keepsWithoutFile(personalCall, project: "Home", places: modes([acme, own]), workspaceRoot: ws),
           "PB-328: a project-folder call of an M1 project whose file is gone is still not listed")

    // 2) the history path does not move away from the workspace while the M3 copy is not there (it then opens from the server)
    let places = CallHistoryPlaces.places([acme, own], flagOn: true)
    expect(CallHistoryPlaces.target(call, places: places, workspaceRoot: ws, exists: { _ in false }) == nil,
           "PB-328: a wiped call with no project-folder copy keeps its workspace path")

    // 3) the project filter: the workspace call belongs to the project's root, so the organization project is offered
    let oldRoot = (CallLayout.liveFolder(of: call) as NSString).deletingLastPathComponent
    expect(oldRoot != acme.root, "PB-328: (the bug) the live folder's parent of a workspace call is the workspace folder")
    expect(CallHistoryPlaces.projectRoot(of: call, projects: [own, acme], support: support) == acme.root,
           "PB-328: a workspace call maps to its project's root in the project filter")
    expect(CallHistoryPlaces.projectRoot(of: personalCall, projects: [own, acme], support: support) == own.root,
           "PB-328: a project-folder call keeps its project root")
    let flat = ws + "/" + folder + "/live/2026-12-23-1000-weekly-sync.app.md"
    expect(CallHistoryPlaces.projectRoot(of: flat, projects: [acme], support: support) == acme.root,
           "PB-328: a flat-layout workspace call maps to its project too")
    expect(CallHistoryPlaces.projectRoot(of: ws + "/unknown/live/a/a.app.md", projects: [acme], support: support) == ws + "/unknown",
           "PB-328: a workspace call of no listed project keeps its folder (never another project's root)")

    // 4) the organization filter: the wiped sync state reads "" and the organization project decides
    let mine: (String) -> Bool = { $0 == team || $0 == personal }
    expect(CallHistoryPlaces.listOrg(stored: "", linkedOrg: acme.homeOrg, personal: personal, known: mine) == team,
           "PB-328: a wiped call of an organization project is listed under the organization")
    expect(CallHistoryPlaces.listOrg(stored: "org-other", linkedOrg: team, personal: personal, known: mine) == "org-other",
           "PB-328: a kept sync state still decides")
    expect(CallHistoryPlaces.listOrg(stored: "", linkedOrg: team, personal: personal, known: { $0 == personal }) == personal,
           "PB-328: an organization this account is not in is never assumed")
    expect(CallHistoryPlaces.listOrg(stored: "", linkedOrg: own.homeOrg, personal: personal, known: mine) == personal,
           "PB-328: a call that never went to the server stays in the personal space")

    // 5) whose call: the member's own call is listed after a sign out and in; another account's call is still not
    expect(CallOwner.listed(ownerID: mike, me: mike) && CallOwner.listed(ownerID: mike, me: String(repeating: "a", count: 32)),
           "PB-328: the member's own call is listed for the member")
    expect(!CallOwner.listed(ownerID: emily, me: mike), "PB-328: a call that belongs to another account is not listed")
    expect(CallOwner.listed(ownerID: mike, me: ""), "PB-328: signed out for a moment: nothing is dropped")

    // 6) opening a wiped call: the project on the server first, any project of that folder else (never none)
    var twin = acme; twin.name = "Acme (old)"; twin.slug = "acme-old"; twin.storageMode = .local
    expect(CallHistoryPlaces.workspaceProject(call, projects: [twin, acme, own], workspaceRoot: ws, flagOn: true)?.slug == "acme",
           "PB-328: two registry rows of one folder: the one on the server opens the call")
    expect(CallHistoryPlaces.workspaceProject(call, projects: [acmeLocal], workspaceRoot: ws, flagOn: true)?.slug == "acme",
           "PB-328: a project this Mac reads as M1 still opens its wiped call from the server")
    expect(CallHistoryPlaces.workspaceProject(personalCall, projects: [acme, own], workspaceRoot: ws, flagOn: true) == nil,
           "PB-328: a project-folder call is not a workspace call")

    // the app's lists call these rules (source contracts: CoreChecks does not link the app)
    func src(_ f: String) -> String {
        (try? String(contentsOf: intcRepo.appendingPathComponent("app/Sources/LiveTips/" + f), encoding: .utf8)) ?? ""
    }
    let org = src("OrgViews.swift"), home = src("HomeData.swift"), page = src("CallPage.swift"), win = src("HomeWindow.swift")
    expect(org.contains("CallHistoryPlaces.projectRoot(") && org.contains("CallHistoryPlaces.listOrg("),
           "PB-328: CallFilter maps workspace calls to their project and organization")
    expect(home.contains("CallHistoryPlaces.keepsWithoutFile(") && home.contains("listed from the server copy"),
           "PB-328: the history keeps wiped calls by the core rule and logs their count")
    expect(page.contains("CallHistoryPlaces.workspaceProject("), "PB-328: the call page opens a wiped call by the core rule")
    expect(win.contains("CallFilter.projects(in: history.visible).contains { $0.root == filterProject } ? filterProject : \"\""),
           "PB-328: All past calls ignores a remembered project that has no calls in the list")
}
