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
    expect(!StorageFirstRun.due(flagOn: SX3Flag.on(cfg), signedIn: true, confirmedBefore: false), "SX3 T4: the default config (flag off) shows nothing")
    cfg.features = ["sx3": true]
    expect(StorageFirstRun.due(flagOn: SX3Flag.on(cfg), signedIn: true, confirmedBefore: false), "SX3 T4: the flag on shows the screen once")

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
}
