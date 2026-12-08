"""PB-184: in Volya, the shared buttons, fields, chips and panels outside Home are rounded, not square.
The app wrote their corners as `style == .classic ? r : 0`, which left Volya square with Roadbook and Broadsheet.
They now go through `PNTheme.corner(r, role)`: Classic keeps r, the other styles take the theme's radius token for
the role (Volya rounds, Roadbook and Broadsheet have 0 there). SwiftUI cannot be drawn here, so the tests read the
source the app builds."""
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
SRC = ROOT / "app" / "Sources" / "LiveTips"
LAYOUT = SRC / "HomeLayout.swift"
TOKENS = ROOT / "Packages" / "PacenoteDesign" / "Sources" / "PacenoteDesign" / "PNTheme+Tokens.swift"

SQUARE = re.compile(r"cornerRadius:[^\n]*\.classic \?[^\n]*: 0\b|let r: CGFloat = \w+\.style == \.classic \?[^\n]*: 0\b")


def test_no_corner_is_square_outside_classic():
    hits = []
    for f in sorted(SRC.rglob("*.swift")):
        for n, line in enumerate(f.read_text().splitlines(), 1):
            if SQUARE.search(line):
                hits.append(f"{f.relative_to(SRC)}:{n}: {line.strip()}")
    assert not hits, "corners that are square in Volya too (use t.corner(r, .role)):\n" + "\n".join(hits)


def test_corner_uses_the_theme_tokens():
    src = LAYOUT.read_text()
    body = src[src.index("func corner("):]
    body = body[:body.index("\n    }\n")]
    assert "if style == .classic { return classic }" in body
    for role, token in (("button", "radiusButton"), ("field", "radiusField"), ("chip", "radiusChip"),
                        ("segment", "radiusSegment"), ("card", "radiusCard"), ("tile", "radiusTile"),
                        ("check", "radiusCheckbox")):
        assert f"case .{role}: return {token}" in body, role


def test_roadbook_and_broadsheet_stay_square():
    tokens = TOKENS.read_text()
    for name in ("radiusButton", "radiusField", "radiusChip", "radiusSegment", "radiusCard", "radiusTile", "radiusCheckbox"):
        values = re.findall(rf"{name}: ([0-9.]+)", tokens)
        assert len(values) >= 4 and values[:4] == ["0"] * 4, f"{name}: Roadbook and Broadsheet (light, dark) must be 0, got {values}"


def test_the_screens_of_the_report_use_corner():
    # The owner's screenshot: Get ready (PrepFlat, MeetingSheetPrep) and Upcoming call (HomeLayout button styles).
    for name in ("PrepFlat.swift", "MeetingSheetPrep.swift", "HomeLayout.swift", "CallPageLayout.swift"):
        assert ".corner(" in (SRC / name).read_text(), name


def test_rounded_corners_never_pass_half_the_side():
    # A 16 pt radius on a 28 or 32 pt control with a 1.5 pt strokeBorder drew square ears at the sides (seen on the
    # Upcoming call page): every themed corner goes through PNRoundRect, which caps the radius at half the side.
    layout = LAYOUT.read_text()
    assert "struct PNRoundRect: InsettableShape" in layout
    assert "min(radius - inset, r.height / 2, r.width / 2)" in layout
    hits = []
    for f in sorted(SRC.rglob("*.swift")):
        for n, line in enumerate(f.read_text().splitlines(), 1):
            if re.search(r"RoundedRectangle\(cornerRadius: \w+\.corner\(", line):
                hits.append(f"{f.relative_to(SRC)}:{n}")
    assert not hits, "use PNRoundRect(radius: t.corner(...)):\n" + "\n".join(hits)
