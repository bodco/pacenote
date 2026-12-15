import Foundation
import LiveTipsCore

/// PB-9 fix round 5: the gate's sheet-shot run pictures every pb9 scene once and every style x Light/Dark x EN/UK
/// combination at least once, within the cap that keeps the run under its time limit.
func shotRotationPB9() {
    let scenes = 20, styles = 4   // pb9Scenes: 8 onboarding steps, 7 sign-in states, What's new, Components x2, 2 failures
    let plan = ShotRotation.cover(scenes: scenes, styles: styles)
    expect(plan.count == scenes && plan.count <= ShotRotation.gateCap, "PB-9: one shot per pb9 scene, at most the gate cap")
    expect(plan.map(\.scene) == Array(0..<scenes), "PB-9: every pb9 scene once, none twice")
    var seen = Set<String>()
    for p in plan { seen.insert("\(p.style)-\(p.dark)-\(p.uk)") }
    expect(seen.count == styles * 4, "PB-9: every style, Light and Dark, EN and UK at least once (\(seen.count) of \(styles * 4))")
    for s in 0..<styles { expect(plan.filter { $0.style == s }.count >= 4, "PB-9: style \(s) pictured at least 4 times") }
    expect(ShotRotation.cover(scenes: 0, styles: 4).isEmpty && ShotRotation.cover(scenes: 5, styles: 0).isEmpty, "PB-9: empty input, no shots")
}

/// PB-9 fix round 7 (owner 04.12), merged with PB-207: the required heading gives the size and minutes while anything
/// is still to install and the plain Required heading once all is installed; the shot modes show a neutral folder,
/// never the rendering Mac's own.
func serviceLayoutRulesPB9() {
    let head = ServiceLayoutRules.requiredHeadKey
    expect(head(true, false, true) == "cl.req.head2", "PB-9: installing, the size and minutes heading")
    expect(head(false, false, true) == "cl.req.head2", "PB-9: parts waiting, the size and minutes heading")
    expect(head(false, false, false) == "cmp.required", "PB-9: all installed, the plain Required heading")
    expect(head(false, true, false) == "cl.req.head2", "PB-9: a part failed, Retry fetches it: the size and minutes heading")
    expect(head(false, true, true) == "cl.req.head2", "PB-9: one failed, later ones waiting: the size and minutes heading")
    expect(head(true, true, true) == "cl.req.head2", "PB-9: Retry running after a failure: the size and minutes heading")
    let real = NSHomeDirectory() + "/shots/work"
    expect(ServiceLayoutRules.shownFolder(real, shot: true) == "/Users/example/Documents/Projects", "PB-9: shots show the neutral folder")
    expect(ServiceLayoutRules.shownFolder(real, shot: false) == real, "PB-9: the app shows the real folder")
    expect(ServiceLayoutRules.shownFolder("", shot: true) == "", "PB-9: no folder chosen stays empty in shots")
}
