import Foundation
import LiveTipsCore

/// PB-206 (0.32.0 S3): where the app runs, the move to /Applications, the Screen Recording relaunch.
func appLocationPB206() {
    let home = "/Users/me"
    func k(_ p: String, ro: Bool = false) -> AppLocation.Kind { AppLocation.classify(path: p, home: home, isReadOnlyVolume: ro) }

    // where the copy lives
    expect(k("/Applications/Pacenote.app") == .applications && k(home + "/Applications/Pacenote.app") == .applications, "PB-206: Applications is home")
    expect(k("/Volumes/Pacenote 0.32.0/Pacenote.app", ro: true) == .diskImage, "PB-206: a read-only volume is a disk image")
    expect(k("/Volumes/Work/Pacenote.app", ro: false) == .other, "PB-206: a writable external disk is the person's choice")
    expect(k("/private/var/folders/ab/xyz/T/AppTranslocation/6F1C-22/d/Pacenote.app") == .translocated, "PB-206: App Translocation is found")
    expect(k(home + "/Downloads/Pacenote.app") == .downloads, "PB-206: Downloads")
    expect(k(home + "/Downloads/old/Pacenote.app") == .downloads, "PB-206: a folder inside Downloads")
    expect(k(home + "/Desktop/Pacenote.app") == .other && k(home + "/code/app/.build/debug/LiveTips") == .notABundle, "PB-206: Desktop is other; a bare binary is not a bundle")
    expect(k("/Applications/Pacenote.app/") == .applications, "PB-206: a trailing slash is the same path")
    expect(k(home + "/Downloads/AppTranslocation/x/d/Pacenote.app") == .translocated, "PB-206: translocation wins over Downloads")
    expect(k("/Users/example/Downloads/Pacenote.app") == .other, "PB-206: another person's Downloads is not this home's")

    // when to ask
    func offer(_ kind: AppLocation.Kind, _ path: String, declined: String? = nil) -> Bool { AppLocation.shouldOffer(kind: kind, path: path, declinedPath: declined) }
    expect(offer(.diskImage, "/Volumes/P/Pacenote.app") && offer(.translocated, "/x/AppTranslocation/a/d/Pacenote.app"), "PB-206: a disk image and a translocated copy always ask")
    expect(offer(.diskImage, "/Volumes/P/Pacenote.app", declined: "/Volumes/P/Pacenote.app"), "PB-206: they ask again after Not now (they cannot update)")
    expect(offer(.downloads, home + "/Downloads/Pacenote.app"), "PB-206: Downloads asks the first time")
    expect(!offer(.downloads, home + "/Downloads/Pacenote.app", declined: home + "/Downloads/Pacenote.app"), "PB-206: Not now is remembered for that path")
    expect(offer(.downloads, home + "/Downloads/Pacenote 2.app", declined: home + "/Downloads/Pacenote.app"), "PB-206: another copy in Downloads asks")
    expect(!offer(.applications, "/Applications/Pacenote.app") && !offer(.other, home + "/Desktop/Pacenote.app") && !offer(.notABundle, "/x/LiveTips"),
           "PB-206: Applications, other places and a bare binary are left alone")

    // the move
    expect(AppLocation.destination(bundleName: "Pacenote.app") == "/Applications/Pacenote.app" && AppLocation.destination(bundleName: "Pacenote.app", applications: "/Applications/") == "/Applications/Pacenote.app",
           "PB-206: the destination keeps the name")
    expect(AppLocation.partialName(bundleName: "Pacenote.app", token: "ab12") == ".Pacenote.app.moving-ab12", "PB-206: the temporary name is hidden and not an .app")
    expect(AppLocation.copyMatches(sourceID: "pm.bodco.pacenote", sourceBuild: "320", sourceExecutableBytes: 100, copyID: "pm.bodco.pacenote", copyBuild: "320", copyExecutableBytes: 100),
           "PB-206: the same app passes the check")
    expect(!AppLocation.copyMatches(sourceID: "a", sourceBuild: "1", sourceExecutableBytes: 100, copyID: "a", copyBuild: "1", copyExecutableBytes: 99), "PB-206: a cut executable fails")
    expect(!AppLocation.copyMatches(sourceID: "a", sourceBuild: "1", sourceExecutableBytes: 100, copyID: "b", copyBuild: "1", copyExecutableBytes: 100), "PB-206: another identifier fails")
    expect(!AppLocation.copyMatches(sourceID: "a", sourceBuild: "1", sourceExecutableBytes: 100, copyID: nil, copyBuild: nil, copyExecutableBytes: nil), "PB-206: an unreadable copy fails")
    expect(!AppLocation.copyMatches(sourceID: "a", sourceBuild: "1", sourceExecutableBytes: 0, copyID: "a", copyBuild: "1", copyExecutableBytes: 0), "PB-206: an empty executable fails")

    // the Screen Recording prompt: marker, resume step, relauncher
    let t = 1_000_000.0
    expect(ScreenGrantRelaunch.parse(marker: "1000000.5\n") == 1_000_000.5 && ScreenGrantRelaunch.parse(marker: "x") == nil && ScreenGrantRelaunch.parse(marker: nil) == nil && ScreenGrantRelaunch.parse(marker: "0") == nil,
           "PB-206: the marker text")
    expect(ScreenGrantRelaunch.isFresh(armedAt: t, now: t + 60) && !ScreenGrantRelaunch.isFresh(armedAt: t, now: t + 301) && !ScreenGrantRelaunch.isFresh(armedAt: nil, now: t)
           && !ScreenGrantRelaunch.isFresh(armedAt: t + 10, now: t), "PB-206: a marker counts for five minutes")
    // 8 steps: welcome 0, permissions 1, folder 2, ai 3, install 4, calls 5, tools 6, done 7
    expect(ScreenGrantRelaunch.resumeStep(saved: 1, count: 8, permissions: 1, armedAt: t, now: t + 5) == 1, "PB-206: resumes on the saved permissions step")
    expect(ScreenGrantRelaunch.resumeStep(saved: 5, count: 8, permissions: 1, armedAt: t, now: t + 5) == 5, "PB-206: the Your calls step stays where it was")
    expect(ScreenGrantRelaunch.resumeStep(saved: nil, count: 8, permissions: 1, armedAt: t, now: t + 5) == 1, "PB-206: a fresh marker without a saved step opens permissions")
    expect(ScreenGrantRelaunch.resumeStep(saved: nil, count: 8, permissions: 1, armedAt: nil, now: t) == 0 && ScreenGrantRelaunch.resumeStep(saved: 99, count: 8, permissions: 1, armedAt: nil, now: t) == 7,
           "PB-206: no marker, the old rule")
    expect(ScreenGrantRelaunch.keepsArmed(stepRaw: 1, permissions: 1, calls: 5) && ScreenGrantRelaunch.keepsArmed(stepRaw: 5, permissions: 1, calls: 5)
           && !ScreenGrantRelaunch.keepsArmed(stepRaw: 2, permissions: 1, calls: 5), "PB-206: leaving the two steps disarms")
    let script = ScreenGrantRelaunch.watcherScript(pid: 4242, marker: "/Users/me/Library/Application Support/Pacenote/.screen-grant-pending", bundle: "/Applications/It's Pacenote.app")
    expect(script.contains("kill -0 4242") && script.contains("'/Users/me/Library/Application Support/Pacenote/.screen-grant-pending'")
           && script.contains("/usr/bin/open '/Applications/It'\\''s Pacenote.app'") && !script.contains("open -n") && script.contains("[ -f "),
           "PB-206: the relauncher waits for the pid, quotes the paths, opens once and never with -n")
    expect(script.contains("exit 0") && script.contains("rm -f"), "PB-206: the relauncher gives up after the window and removes the marker before opening")

    // wiring (PB-187 pattern): hook order and the call sites
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: app.appendingPathComponent(f), encoding: .utf8)) ?? "" }
    let menu = src("Sources/LiveTips/MenuBar.swift")
    if let hook = menu.range(of: "MoveToApplications.offerIfNeeded()"), let repair = menu.range(of: "SetupModel.repairEnginePaths()"), let upd = menu.range(of: "UpdateService") {
        expect(hook.lowerBound < repair.lowerBound && hook.lowerBound < upd.lowerBound, "PB-206: the move is offered before the engine paths and the updater")
    } else { expect(false, "PB-206: the launch hook is in MenuBar.swift") }
    if let c = menu.range(of: "ScreenGrantFlow.consumeAtLaunch()"), let o = menu.range(of: "MoveToApplications.offerIfNeeded()") {
        expect(c.lowerBound < o.lowerBound, "PB-206: the marker is read before the move question (a long modal would outlast the relauncher)")
    } else { expect(false, "PB-206: launch reads the marker") }
    let move = src("Sources/LiveTips/MoveToApplications.swift")
    expect(move.contains("NSApp.runModal(for:") && move.contains("NSApp.stopModal()"), "PB-206: the copy runs in a modal session, so the launch does not go on in a copy that is about to quit")
    expect(move.contains("guard !ShotDemo.active"), "PB-206: shot modes never see the question")
    expect(move.contains("trashItem") && !move.contains("removeItem(at: dest") && !move.contains("removeItem(at: source"), "PB-206: an old copy goes to the Trash; the original and the destination are never deleted")
    expect(move.contains("com.apple.quarantine") && move.contains("createsNewApplicationInstance"), "PB-206: the copy loses the quarantine and opens as a new instance")
    let onb = src("Sources/LiveTips/Onboarding.swift")
    // PB-207 moved the permissions step into PermissionsStep.swift; the calls step stays in Onboarding.swift
    let perm = src("Sources/LiveTips/PermissionsStep.swift")
    expect(onb.components(separatedBy: "ScreenGrantFlow.request()").count == 2 && perm.contains("ScreenGrantFlow.request()")
           && !onb.contains("if !ScreenPermission.request() { ScreenPermission.openSettings() }")
           && !perm.contains("if !ScreenPermission.request() { ScreenPermission.openSettings() }"),
           "PB-206: both onboarding buttons that ask for Screen Recording go through the relaunch safety net")
    // design r1: no NSAlert in the new UI; the warning is the caption next to both Screen Recording buttons
    expect(!move.contains("NSAlert()") && !src("Sources/LiveTips/ScreenGrantFlow.swift").contains("NSAlert()") && move.contains("MovePrompt.run("),
           "PB-206 design r1: the move questions and the Screen Recording warning are Pacenote's own UI, never an NSAlert")
    expect(onb.contains("onboarding.permissions.screenRelaunch"), "PB-206 design r1: the Your calls step shows the same caption next to its button")
    // QA F1: the person's own Quit clears the marker, so the relauncher does not bring the app back
    expect(menu.contains("ScreenGrantFlow.disarm()") && menu.contains("#selector(quitByPerson)")
           && src("Sources/LiveTips/MenuBarPanel.swift").contains("ScreenGrantFlow.quitByPerson()"),
           "PB-206 QA F1: Quit from the app menu and the menu bar panel disarms the relauncher first")
    // QA F2: every placeholder of move.failed.body is passed
    expect(move.contains("L(\"move.failed.body\", [\"why\": why, \"app\": appName])"), "PB-206 QA F2: the failure text gets both {why} and {app}")
    expect(perm.contains("onboarding.permissions.screenRelaunch") && perm.contains("ScreenGrantFlow.reopened"),
           "PB-206: the permissions step says that macOS may reopen the app, and that it reopened")
    expect(perm.contains("if k == .screen, state(k) != .granted { ScreenGrantFlow.arm() }"),
           "PB-206: \"Open in System Settings\" for Screen Recording arms the marker and the relauncher too")
    expect(onb.contains("ScreenGrantFlow.resumeStep(") && onb.contains("ScreenGrantFlow.disarm()"), "PB-206: the step resumes with the marker and the marker is cleared")
    expect(src("Sources/LiveTips/UpdateService.swift").contains("SPUStandardUpdaterController(startingUpdater: true, updaterDelegate: self, userDriverDelegate: self)"),
           "PB-206: the updater uses the running bundle (default host), so a moved copy updates itself")
    // i18n: the new keys exist in both languages
    for key in ["move.title", "move.body", "move.move", "move.notNow", "move.exists.body", "move.failed.body", "move.failed.generic",
                "onboarding.permissions.screenRelaunch", "onboarding.permissions.reopened"] {
        expect(src("Resources/i18n/en.json").contains("\"\(key)\"") && src("Resources/i18n/uk.json").contains("\"\(key)\""), "PB-206: i18n key \(key) in en and uk")
    }
}
