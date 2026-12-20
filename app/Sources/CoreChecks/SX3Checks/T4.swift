import Foundation
import LiveTipsCore

// PB-122 (SX3) app-T4: the CoreChecks of the first-start screen, the wizard default and the grace banner (spec 8.0, 1A.2, answer 10).
func sx3CheckT4() async {
    let forbids = OrgStoragePolicy(["allow_local_only": false, "org_local_grace_days": 14])

    // who is who, and what is preselected (the sample project is not "an existing user")
    expect(StorageAudience.of(onboardedBefore: true, ownProjectCount: 0) == .existing && StorageAudience.of(onboardedBefore: false, ownProjectCount: 2) == .existing
           && StorageAudience.of(onboardedBefore: false, ownProjectCount: 0) == .newAccount, "SX3 T4: existing = onboarded or has a project; else a new account")
    let old = StorageFirstRun(audience: .existing)
    expect(old.selected == .serverCopy && old.suggestedMode == .serverCopy, "SX3 T4: an existing user sees M3 preselected")
    let new = StorageFirstRun(audience: .newAccount)
    expect(new.selected == .server && new.suggestedMode == .server, "SX3 T4: a new account sees M2 preselected")
    expect(old.offered == [.local, .server, .serverCopy], "SX3 T4: all three modes are offered (the policy is per project)")
    expect(StorageAudience.resolve(stored: "newAccount", onboardedBefore: true, ownProjectCount: 3) == .newAccount
           && StorageAudience.resolve(stored: "existing", onboardedBefore: false, ownProjectCount: 0) == .existing
           && StorageAudience.resolve(stored: nil, onboardedBefore: true, ownProjectCount: 0) == .existing
           && StorageAudience.resolve(stored: "junk", onboardedBefore: false, ownProjectCount: 0) == .newAccount,
           "SX3 T4: the stored audience wins, so finishing the first-start steps does not turn a new account into an existing user")

    // fix round 1: with the flag off nothing is stored (7.2 item 4), so onboarding before the switch reads as existing later
    expect(StorageAudience.toStore(flagOn: false, stored: nil, onboardedBefore: false, ownProjectCount: 0) == nil,
           "SX3 T4: with the flag off the first-start steps store no audience")
    let laterStored = StorageAudience.toStore(flagOn: true, stored: nil, onboardedBefore: true, ownProjectCount: 0)
    expect(laterStored == "existing" && StorageFirstRun(audience: StorageAudience.resolve(stored: laterStored, onboardedBefore: true, ownProjectCount: 0)).selected == .serverCopy,
           "SX3 T4: onboarded with the flag off, then the flag on: an existing user with M3 preselected")
    expect(StorageAudience.toStore(flagOn: true, stored: nil, onboardedBefore: false, ownProjectCount: 0) == "newAccount"
           && StorageAudience.toStore(flagOn: true, stored: "newAccount", onboardedBefore: true, ownProjectCount: 4) == nil
           && StorageAudience.toStore(flagOn: true, stored: "junk", onboardedBefore: true, ownProjectCount: 0) == "existing",
           "SX3 T4: with the flag on the first answer is stored once and never replaced")
    var sample = Project(name: "Sample", slug: "sample", root: "/p/sample"); sample.sample = true
    var north = Project(name: "Northwind Sales", slug: "northwind-sales", root: "/p/northwind-sales"); north.storageMode = .serverCopy
    expect(StorageFirstRun.own([sample, north, Project(name: "Orbit", slug: "orbit", root: "/p/orbit")])
           == [StorageFirstRunProject(slug: "northwind-sales", mode: .serverCopy), StorageFirstRunProject(slug: "orbit", mode: .local)],
           "SX3 T4: the screen lists own projects with their mode, never the sample project")

    // closing: no decision, nothing answered, the screen comes back; the registry is not part of the model at all
    var s = StorageFirstRun(audience: .existing)
    s.applyToAll = true
    s.select(.server)
    s.close()
    expect(s.decision == nil && !s.answered, "SX3 T4: closing the screen makes no decision")
    expect(StorageFirstRun.due(flagOn: true, signedIn: true, confirmedBefore: s.answered), "SX3 T4: a closed screen comes back at the next start")
    var reopened = StorageFirstRun(audience: .existing)
    expect(reopened.selected == .serverCopy && !reopened.applyToAll, "SX3 T4: the screen reopens at the suggestion")
    _ = reopened.confirm(projects: [])
    expect(reopened.answered, "SX3 T4: confirming answers")

    // confirm returns a decision; the model holds no project, so it cannot write a mode (the migration does, 1A.3)
    let list = [StorageFirstRunProject(slug: "orbit", mode: .local), StorageFirstRunProject(slug: "beta", mode: .serverCopy),
                StorageFirstRunProject(slug: "gamma", mode: .local, m1Allowed: false)]
    var c = StorageFirstRun(audience: .existing)
    let plain = c.confirm(projects: list)
    expect(c.answered && plain.defaultMode == .serverCopy && !plain.applyToAll && plain.moveSlugs.isEmpty && plain.skippedSlugs.isEmpty,
           "SX3 T4: confirming sets the default and moves no project on its own")
    var all = StorageFirstRun(audience: .existing)
    all.applyToAll = true
    let d = all.confirm(projects: list)
    expect(d.applyToAll && d.moveSlugs == ["orbit", "gamma"] && d.skippedSlugs.isEmpty, "SX3 T4: 'all my projects' lists only the projects not already in that mode")
    var toLocal = StorageFirstRun(audience: .existing)
    toLocal.select(.local); toLocal.applyToAll = true
    let l = toLocal.confirm(projects: list)
    expect(l.moveSlugs == ["beta"] && l.skippedSlugs == [] && l.defaultMode == .local, "SX3 T4: choosing M1 for all moves the projects that are elsewhere")
    var toLocal2 = StorageFirstRun(audience: .existing)
    toLocal2.select(.local); toLocal2.applyToAll = true
    let l2 = toLocal2.confirm(projects: [StorageFirstRunProject(slug: "gamma", mode: .server, m1Allowed: false), StorageFirstRunProject(slug: "orbit", mode: .server)])
    expect(l2.moveSlugs == ["orbit"] && l2.skippedSlugs == ["gamma"], "SX3 T4: a project whose organization forbids M1 is skipped and named")
    expect(!StorageFirstRun.due(flagOn: true, signedIn: true, confirmedBefore: true), "SX3 T4: a confirmed screen does not come back")

    // flag off or signed out: not due
    expect(!StorageFirstRun.due(flagOn: false, signedIn: true, confirmedBefore: false) && !StorageFirstRun.due(flagOn: true, signedIn: false, confirmedBefore: false),
           "SX3 T4: nothing shows with the flag off or signed out")
    var cfg = AppConfig()
    expect(StorageFirstRun.due(flagOn: SX3Flag.on(cfg), signedIn: true, confirmedBefore: false), "SX3 T4: the default config (flag on, PB-285) shows the screen once")
    cfg.features = ["sx3": false]
    expect(!StorageFirstRun.due(flagOn: SX3Flag.on(cfg), signedIn: true, confirmedBefore: false), "SX3 T4: an explicit false shows nothing")

    // PB-285: with the flag on by default an existing install keeps every M1 project as it is until the person chooses
    let m1 = Project(name: "Orbit", slug: "orbit", root: "/Users/example/Projects/Orbit")
    expect(CallSync.mode(of: m1, flagOn: SX3Flag.on(AppConfig())) == .local && !WorkspaceService.applies(m1, flagOn: SX3Flag.on(AppConfig()))
           && CallSync.syncs(m1, flagOn: SX3Flag.on(AppConfig())) == CallSync.syncs(m1, flagOn: false),
           "SX3 PB-285: a project with no stored mode is M1 with the flag on by default: no workspace, no sync of its own")
    var firstRun = StorageFirstRun(audience: .existing)
    let notAnswered = !firstRun.answered
    let confirmed = firstRun.confirm(projects: [StorageFirstRunProject(slug: "orbit", mode: .local)])
    expect(notAnswered && confirmed.moveSlugs.isEmpty && firstRun.answered,
           "SX3 PB-285: confirming the first-start screen moves no project unless the person ticked all")

    // the wizard default: the account default (unknown = M1, as AccountStorageDefault), never M1 where the organization forbids it
    expect(StorageWizardDefault.mode(accountDefault: .serverCopy) == .serverCopy && StorageWizardDefault.mode(accountDefault: .server) == .server
           && StorageWizardDefault.mode(accountDefault: nil) == AccountStorageDefault.mode(nil), "SX3 T4: the wizard takes the account default, unknown reads as the app-T1 rule")
    expect(StorageWizardDefault.mode(accountDefault: .local, policy: forbids) == .server && StorageWizardDefault.mode(accountDefault: nil, policy: forbids) == .server
           && StorageWizardDefault.offered(policy: forbids) == [.server, .serverCopy] && StorageWizardDefault.offered(policy: OrgStoragePolicy()).count == 3,
           "SX3 T4: the wizard never preselects or offers M1 under a forbidding policy")

    // the grace banner counts from the day the policy was first seen, and ends
    let cal = Calendar(identifier: .gregorian)
    let day0 = cal.date(from: DateComponents(year: 2026, month: 12, day: 1))!
    func at(_ n: Int) -> Date { cal.date(byAdding: .day, value: n, to: day0)! }
    expect(OrgNoLocalGrace.state(mode: .local, policy: forbids, since: day0, now: at(0)) == .banner(daysLeft: 14), "SX3 T4: the banner shows 14 days on the first day")
    expect(OrgNoLocalGrace.state(mode: .local, policy: forbids, since: day0, now: at(13)) == .banner(daysLeft: 1), "SX3 T4: the banner counts down")
    expect(OrgNoLocalGrace.state(mode: .local, policy: forbids, since: day0, now: at(14)) == .mustChoose, "SX3 T4: after the grace period a choice is needed")
    expect(OrgNoLocalGrace.state(mode: .local, policy: forbids, since: day0, now: at(-3)) == .banner(daysLeft: 14), "SX3 T4: a clock before the start never lengthens the period")
    expect(OrgNoLocalGrace.state(mode: .server, policy: forbids, since: day0, now: at(30)) == .none
           && OrgNoLocalGrace.state(mode: .local, policy: OrgStoragePolicy(), since: day0, now: at(30)) == .none, "SX3 T4: no banner for M2 or M3, or when M1 is allowed")
    expect(OrgNoLocalGrace.state(mode: .local, policy: OrgStoragePolicy(["allow_local_only": false, "org_local_grace_days": 0]), since: day0, now: at(0)) == .mustChoose,
           "SX3 T4: a zero-day grace asks at once")
    // the start day is kept, so the period ends; it is dropped when nothing is counted, so a later ban starts afresh
    let kept = OrgNoLocalGrace.since(stored: nil, mode: .local, policy: forbids, now: day0)
    expect(kept == day0 && OrgNoLocalGrace.since(stored: kept, mode: .local, policy: forbids, now: at(20)) == day0
           && OrgNoLocalGrace.state(mode: .local, policy: forbids, since: OrgNoLocalGrace.since(stored: kept, mode: .local, policy: forbids, now: at(20)), now: at(20)) == .mustChoose,
           "SX3 T4: the first day the ban was seen is kept and the grace period ends")
    expect(OrgNoLocalGrace.since(stored: day0, mode: .server, policy: forbids, now: at(3)) == nil
           && OrgNoLocalGrace.since(stored: day0, mode: .local, policy: OrgStoragePolicy(), now: at(3)) == nil,
           "SX3 T4: no start day once the project left M1 or M1 is allowed again")
}
