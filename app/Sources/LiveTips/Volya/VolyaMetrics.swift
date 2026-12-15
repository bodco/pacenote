// Volya sizes (PB-75, handoff spec 3.4 to 3.6 and 6): the one table of numbers the Volya components use.
// Colours, radii, line widths and fonts come from PNTheme (generated tokens); everything else a component needs is
// named here, so VolyaComponents.swift has no literal size, opacity or duration (checked by tools/tests/test_volya_components.py).

import SwiftUI

enum VM {
    // Heights (3.4)
    static let buttonHero: CGFloat = 56
    static let buttonDialog: CGFloat = 44
    static let buttonPanel: CGFloat = 40
    static let buttonInline: CGFloat = 36
    static let chip: CGFloat = 28
    static let chipSmall: CGFloat = 24
    static let fieldLight: CGFloat = 44
    static let fieldDark: CGFloat = 48
    static let toggleWidth: CGFloat = 44
    static let toggleHeight: CGFloat = 26
    static let toggleKnob: CGFloat = 20
    static let checkbox: CGFloat = 20
    static let tileRow: CGFloat = 40
    static let tileList: CGFloat = 32
    static let tileNumber: CGFloat = 28
    static let navItem: CGFloat = 34
    static let sidebarWidth: CGFloat = 220
    static let stepBar: CGFloat = 4
    static let stepGap: CGFloat = 6
    static let progress: CGFloat = 6
    static let dot: CGFloat = 7
    static let decor: CGFloat = 110
    static let spinner: CGFloat = 16
    static let ringOffset: CGFloat = 2
    static let underlineOffset: CGFloat = 3
    static let iconSize: CGFloat = 14
    static let checkSize: CGFloat = 12
    /// A tile's glyph or number is this share of the tile; the panel decor sticks out of the corner by this share.
    static let tileGlyph: CGFloat = 0.5
    static let decorShift: CGFloat = 0.25
    /// Space between a row's title and its sub line.
    static let subGap: CGFloat = 2

    // Spacing (3.6)
    static let cardPadV: CGFloat = 16
    static let cardPadH: CGFloat = 20
    static let chipPadH: CGFloat = 12
    static let chipPadHSmall: CGFloat = 9
    static let buttonPadH: CGFloat = 20
    static let fieldPadH: CGFloat = 14
    static let rowPadV: CGFloat = 9
    static let tight: CGFloat = 6
    static let gap: CGFloat = 8
    static let gapCard: CGFloat = 14
    static let segmentInset: CGFloat = 2

    // Type (3.5): sizes; line height multipliers
    static let titleXL: CGFloat = 36
    static let titleL: CGFloat = 34
    static let titleM: CGFloat = 30
    static let titleS: CGFloat = 20
    static let titleSection: CGFloat = 18
    static let body: CGFloat = 14
    static let rowTitle: CGFloat = 14.5
    static let caption: CGFloat = 12
    static let label: CGFloat = 12
    static let button: CGFloat = 13.5
    static let chipText: CGFloat = 12.5
    static let chipTextSmall: CGFloat = 11.5
    static let mono: CGFloat = 12.5
    static let lineDisplay: CGFloat = 1.15
    static let lineSection: CGFloat = 1.2
    static let lineText: CGFloat = 1.4

    // States (6): overlay opacity of the ink on the primary button; disabled opacity
    static let hover: Double = 0.08
    static let pressed: Double = 0.16
    static let disabled: Double = 0.4

    // Shadow of white and turquoise controls (owner, 2026-12-08): the design's 0 12 5 drop lifted by two thirds to 0 4 5,
    // under the control only, no ring; the same values as --v-lift in tips.css
    static let shadowRadius: CGFloat = 2.5
    static let shadowY: CGFloat = 4
    static let shadowOpacity: Double = 0.12
    static let shadowTintOpacity: Double = 0.35

    // Motion (6, seconds)
    static let toggleSeconds: Double = 0.12
    static let disclosureSeconds: Double = 0.15
    static let bannerSeconds: Double = 0.25

    // Glass gradient direction (3.3: 160 degrees, CSS convention)
    static let glassAngle: Double = 160

    /// The start and end of the glass gradient: a line through the centre of the box at `glassAngle` (CSS angles run clockwise from "up").
    static func glassLine() -> (start: UnitPoint, end: UnitPoint) {
        let a = glassAngle * Double.pi / halfTurn
        let dx = sin(a) / 2, dy = -cos(a) / 2
        return (UnitPoint(x: centre - dx, y: centre - dy), UnitPoint(x: centre + dx, y: centre + dy))
    }
    private static let halfTurn: Double = 180
    private static let centre: Double = 0.5

    /// SwiftUI's lineSpacing is the extra space between lines: (multiplier - 1) of the font size.
    static func leading(_ size: CGFloat, _ multiplier: CGFloat) -> CGFloat { size * (multiplier - 1) }

    /// The arrow of a button that starts something ("Start call ↗").
    static let arrow = "\u{2197}"
}
