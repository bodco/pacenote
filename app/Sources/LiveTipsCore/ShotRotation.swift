import Foundation

/// PB-9 fix round 5: the plain `--render-sheet-shots` run of the gate draws each pb9 scene once instead of the full
/// 320 (that set stays behind `LT_SHEETSHOTS_ONLY=pb9` for the screenshot QA before the release). The rotation gives
/// scene i a style, an appearance and a language so that every style x Light/Dark x EN/UK combination is pictured at
/// least once when there are at least `styles * 4` scenes, and no scene is drawn twice.
public enum ShotRotation {
    /// The most pb9 scenes the gate's default run may add (each costs about 1.8 to 7 s of the 420 s render limit).
    public static let gateCap = 24

    public struct Pick: Equatable {
        public let scene: Int
        public let style: Int
        public let dark: Bool
        public let uk: Bool
    }

    public static func cover(scenes: Int, styles: Int) -> [Pick] {
        guard scenes > 0, styles > 0 else { return [] }
        let combos = styles * 4
        return (0..<scenes).map { i in
            let c = i % combos
            return Pick(scene: i, style: c % styles, dark: (c / styles) % 2 == 1, uk: (c / (styles * 2)) % 2 == 1)
        }
    }
}
