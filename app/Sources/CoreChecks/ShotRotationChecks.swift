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
