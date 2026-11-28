"""PB-75 (Volya theme 2/4): the 16 Volya components in SwiftUI (Sources/LiveTips/Volya/VolyaComponents.swift).
One test per acceptance line. SwiftUI cannot be drawn in this sandbox (no app, no browser), so the tests read the source
the app builds: which components exist, that they take every colour, radius, line width and font from the tokens and
every other number from the VM table, the states of the handoff spec section 6, the accessibility of section 9, the
accent words resource, the preview of every component in Light and Dark, and that no screen uses them yet.
The behaviour of the accent words themselves is a CoreChecks section (volyaAccentPB75)."""
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).absolute().parents[2]
APP = ROOT / "app"
SRC = APP / "Sources" / "LiveTips"
PKG = ROOT / "Packages" / "PacenoteDesign" / "Sources" / "PacenoteDesign"   # PB-144: themes and shared components
VOLYA = SRC / "Volya"
COMPONENTS = VOLYA / "VolyaComponents.swift"
METRICS = VOLYA / "VolyaMetrics.swift"
PREVIEW = VOLYA / "VolyaPreview.swift"
ACCENT_JSON = APP / "Resources" / "i18n" / "accent.json"

NAMES = ["VTitle", "VPanel", "VCard", "VChip", "VButton", "VSegmented", "VToggle", "VCheckbox", "VField",
         "VTile", "VRow", "VStepBar", "VProgress", "VBanner", "VSidebar", "VSectionHead"]


def code(path):
    """The Swift code of a file without comments and string contents."""
    out = []
    for line in path.read_text().splitlines():
        line = re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)
        line = line.split("//")[0]
        out.append(line)
    return "\n".join(out)


def metric(name):
    m = re.search(r"static let " + name + r": (?:CGFloat|Double) = ([0-9.]+)", METRICS.read_text())
    assert m, name
    return float(m.group(1))


# --- acceptance: the 16 components of spec 5 exist in VolyaComponents.swift ---

@pytest.mark.parametrize("name", NAMES)
def test_component_exists(name):
    assert re.search(r"\bstruct " + name + r"\b", COMPONENTS.read_text()), name


def test_exactly_the_sixteen_public_components():
    # the V-types that are components (not helpers): everything declared `struct V...: View`
    declared = re.findall(r"^struct (V[A-Za-z]+)(?:<[^>]*>)?: View", COMPONENTS.read_text(), re.M)
    assert sorted(declared) == sorted(NAMES)


def test_variants_of_spec_5():
    s = COMPONENTS.read_text()
    assert re.search(r"enum VTitleSize \{ case xl, l, m, s, section \}", s)
    assert re.search(r"enum VChipState \{ case ready, needs, rec, off, info, error \}", s)
    assert re.search(r"enum VChipKind: Equatable \{ case plain, selected, state\(VChipState\) \}", s)
    assert re.search(r"enum VButtonKind \{ case primary, secondary, panelPrimary, panelSecondary, link, quiet \}", s)
    assert re.search(r"enum VVariant \{ case light, panel \}", s)
    assert re.search(r"enum VFieldKind \{ case light, panel, mono, search \}", s)
    assert re.search(r"enum VTileContent \{ case icon\(String\), number\(String\) \}", s)
    assert re.search(r"enum VBannerKind \{ case error, warning, info, ask \}", s)
    # card: plain and selectable; panel and glass; row with and without sub
    assert "var selected: Bool? = nil" in s and "var glass = false" in s and "var sub: String? = nil" in s
    # segmented, toggle, checkbox, progress take the light and panel variants
    for comp in ("VSegmented", "VToggle", "VCheckbox", "VProgress"):
        body = re.search(r"struct " + comp + r"\b.*?\n\}\n", s, re.S).group(0)
        assert "var variant: VVariant = .light" in body, comp


# --- acceptance: tokens only, no literal colours or sizes ---

def test_no_literal_colours_in_components():
    c = code(COMPONENTS)
    assert not re.search(r"0x[0-9A-Fa-f]{3,}", c)
    assert not re.search(r"Color\((?:red|white|\.sRGB|hue|\"|\.display)", c)
    assert not re.search(r"NSColor|UIColor|#colorLiteral", c)
    assert not re.search(r"\.(?:black|white|red|blue|green|orange|yellow|gray|purple|pink)\b", c)
    assert not re.search(r"Color\.(?:primary|secondary|accentColor)|\.foregroundColor\(\.", c)


def test_no_literal_sizes_opacities_or_durations_in_components():
    c = code(COMPONENTS)
    bad = []
    for n, line in enumerate(c.splitlines(), 1):
        for m in re.finditer(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w])", line):
            # 0 and 1 (identity), and "/ 2" (half of a measured size: a capsule radius, the centre of a box) are geometry, not design values
            if m.group(1) in ("0", "1") or (m.group(1) == "2" and line[:m.start()].rstrip().endswith("/")):
                continue
            if True:
                bad.append((n, m.group(1), line.strip()))
    assert not bad, bad


def test_every_component_number_is_in_the_vm_table():
    c = code(COMPONENTS)
    used = set(re.findall(r"\bVM\.(\w+)", c))
    have = set(re.findall(r"static (?:let|func) (\w+)", METRICS.read_text()))
    assert used <= have, used - have
    assert not re.search(r"\.font\(\.system\(size: \d", c)
    assert not re.search(r"\.font\(\.custom", c)


def test_vm_table_has_the_spec_numbers():
    # spec 3.4 and 3.6
    assert (metric("buttonHero"), metric("buttonDialog"), metric("buttonPanel")) == (56, 44, 40)
    assert (metric("chip"), metric("chipSmall"), metric("fieldLight"), metric("fieldDark")) == (28, 24, 44, 48)
    assert (metric("toggleWidth"), metric("toggleHeight"), metric("toggleKnob"), metric("checkbox")) == (44, 26, 20, 20)
    assert (metric("tileRow"), metric("tileList"), metric("tileNumber")) == (40, 32, 28)
    assert (metric("navItem"), metric("sidebarWidth"), metric("stepBar"), metric("stepGap"), metric("progress")) == (34, 220, 4, 6, 6)
    assert (metric("dot"), metric("decor"), metric("underlineOffset"), metric("ringOffset")) == (7, 110, 3, 2)
    assert (metric("titleXL"), metric("titleL"), metric("titleS"), metric("titleSection")) == (36, 34, 20, 18)
    assert (metric("body"), metric("caption"), metric("label")) == (14, 12, 12)
    assert (metric("lineDisplay"), metric("lineSection"), metric("lineText")) == (1.15, 1.2, 1.4)
    assert (metric("gapCard"), metric("glassAngle")) == (14, 160)
    # spec 6: overlay 8% and 16%, disabled 40%; motion 0.12 toggle, 0.15 disclosure
    assert (metric("hover"), metric("pressed"), metric("disabled")) == (0.08, 0.16, 0.4)
    assert (metric("toggleSeconds"), metric("disclosureSeconds")) == (0.12, 0.15)


def test_shape_comes_from_the_theme_tokens():
    c = code(COMPONENTS)
    for token in ("radiusButton", "radiusCard", "radiusGlass", "radiusChip", "radiusSegment", "radiusField", "radiusTile",
                  "radiusCheckbox", "border", "hairline", "ruleHeavy", "chipShadow", "glassBorder", "glassTop", "glassBottom",
                  "panelBg", "panelDecor", "tileBg", "tileInk", "darkFieldBg", "placeholder", "actEdge"):
        assert re.search(r"\.t\.\s*" + token + r"\b|\bt\." + token + r"\b|\bv\.t\." + token + r"\b", c), token
    assert not re.search(r"cornerRadius: \d", c) and not re.search(r"lineWidth: \d", c)


def test_components_follow_volya_in_the_mode_of_the_view_not_the_global_style():
    s = COMPONENTS.read_text()
    assert "PNTheme.resolve(.volya, dark: colorScheme == .dark)" in s
    c = code(COMPONENTS)
    assert "PNThemeModel" not in c and "pnTheme" not in c and not re.search(r"\bPN\.C\.", c)


def test_panel_is_glass_on_dark_and_when_nested_and_link_is_light_on_panels():
    s = COMPONENTS.read_text()
    assert "let useGlass = glass || v.panelIsGlass || v.inPanel" in s
    assert "var panelIsGlass: Bool { t.panelBg == nil }" in s
    # 3.2: the deep teal link is never text on the deep blue panel: in a panel links and accent words take the accent
    assert "var link: Color { c(inPanel ? t.accent : t.link) }" in s


# --- acceptance: all states of spec 6 ---

def test_states_of_spec_6():
    s = COMPONENTS.read_text()
    # primary: hover 8 %, pressed 16 %, disabled 40 %, the text colour does not change
    assert "pressed ? VM.pressed : (hovering ? VM.hover : 0)" in s
    assert "opacity(enabled ? 1 : VM.disabled)" in s
    # secondary button and chip: hover border link
    assert "hovering ? (panel ? v.accent : v.link)" in s
    assert "hovering && look.hoverable ? v.link" in s
    # keyboard focus: a 2 pt actEdge ring, 2 pt offset, follows the radius, on every control kind
    assert "@Environment(\\.isFocused)" in s and "VM.ringOffset" in s and "v.t.border" in s
    assert "var ring: Color { c(inPanel ? t.accent : t.actEdge) }" in s
    assert len(re.findall(r"vFocusRing\(", s)) >= 5 and s.count("VPlainButtonStyle(radius:") >= 6
    # selectable card: 2 pt accent border; field: focus actEdge, error danger with a caption in ink; row hover surface2
    assert "(selected ?? false) ? v.accent" in s
    assert "error != nil ? v.fieldDanger : (focused ? v.ring : v.edge)" in s
    assert re.search(r"Text\(error\)\.font\(.*\)\.foregroundStyle\(v\.ink\)", s)
    assert "hovering ? (v.inPanel ? v.t.panelRule.color : v.surface2)" in s
    # async action: the brand spinner at 16 in place of the icon, the button disabled
    assert "if isRunning {" in s and "PNSpinner(size: VM.spinner" in s and ".disabled(isRunning)" in s


def test_state_chips_follow_rule_3_of_the_layout_rules():
    s = COMPONENTS.read_text()
    assert "case .ready: return (v.surface, v.frame, c(v.t.readyText), c(v.t.ready)" in s
    assert "case .needs: return (v.surface, c(v.t.notready), c(v.t.notreadyText), c(v.t.notready)" in s
    assert "case .rec: return (v.surface, v.frame, c(v.t.recText), c(v.t.rec)" in s
    assert "case .off: return (v.surface, v.frame, v.ink2, v.edge" in s
    assert "case .error: return (v.surface, v.danger, v.ink, v.danger" in s
    # selected = accent fill with onAccent text; capsule at 24 to 28 pt; chip shadow only where the token has one
    assert "case .selected: return (v.accent, v.accent, v.onAccent" in s
    assert "min(v.t.radiusChip, h / 2)" in s


def test_motion_follows_reduce_motion():
    s = COMPONENTS.read_text()
    assert s.count("accessibilityReduceMotion") >= 3
    assert "reduce ? nil : .easeOut(duration: VM.toggleSeconds)" in s
    assert "reduce ? .opacity : .move(edge: .top).combined(with: .opacity)" in s


# --- acceptance: accessibility of spec 9 ---

def test_real_controls_not_tappable_shapes():
    c = code(COMPONENTS)
    assert not re.search(r"onTapGesture|TapGesture|\.gesture\(", c)
    for control in ("Button(", "Toggle(isOn:", "TextField("):
        assert control in c, control
    assert "ToggleStyle" in c and "ButtonStyle" in c


def test_icon_only_buttons_require_a_label():
    s = COMPONENTS.read_text()
    m = re.search(r"init\(symbol: String, accessibilityLabel: String,", s)
    assert m, "the icon-only VButton needs a non-optional accessibilityLabel"
    assert ".accessibilityLabel(label)" in s


def test_chips_dots_tiles_and_decor_are_read_right():
    s = COMPONENTS.read_text()
    # the dot of a state chip and the glyphs are hidden; the chip is one element that says its word
    assert re.search(r"Circle\(\)\.fill\(dot\)\.frame\(width: VM\.dot, height: VM\.dot\)\.accessibilityHidden\(true\)", s)
    assert ".accessibilityElement(children: .combine)" in s
    # decorative Route P outline and icon tiles hidden from VoiceOver
    decor = re.search(r"private struct VDecor.*?\n\}\n", s, re.S).group(0)
    assert ".accessibilityHidden(true)" in decor and "allowsHitTesting(false)" in decor
    assert "accessibilityHidden({ if case .icon = content" in s
    # headings, toggles, selected states
    assert ".accessibilityAddTraits(.isHeader)" in s and ".accessibilityAddTraits(.isToggle)" in s
    assert s.count(".accessibilityAddTraits(chosen ? .isSelected") >= 2 and ".isSelected" in s
    # a banner tells its level; a field tells its error
    assert 'L("notice.level.error")' in s and ".accessibilityHint(error ?? \"\")" in s


def test_return_and_escape_are_left_to_the_screens():
    # Return triggers the primary button and Escape closes a sheet: set by the screen with keyboardShortcut / onExitCommand
    # on its own controls (this step has no screens); the components must not swallow either key.
    c = code(COMPONENTS)
    assert "keyboardShortcut" not in c and "onExitCommand" not in c and "onKeyPress" not in c
    assert "var onSubmit: () -> Void" in COMPONENTS.read_text()


# --- acceptance: accent.json for title accent words ---

def test_accent_json_is_en_and_uk_and_loaded_by_vtitle():
    data = json.loads(ACCENT_JSON.read_text())
    assert set(data) == {"en", "uk"} and set(data["en"]) == set(data["uk"])
    en = json.loads((APP / "Resources" / "i18n" / "en.json").read_text())
    uk = json.loads((APP / "Resources" / "i18n" / "uk.json").read_text())
    for lang, cat in (("en", en), ("uk", uk)):
        for key, words in data[lang].items():
            assert key in cat, key
            assert 1 <= len(words.split()) <= 2, key
            assert re.search(r"(?<!\w)" + re.escape(words) + r"(?!\w)", cat[key], re.I), (lang, key)
    s = COMPONENTS.read_text()
    assert "VolyaAccentStore.words(forKey: key)" in s and "VolyaAccent.runs(of: text, accentWords: accentWords)" in s
    store = (VOLYA / "VolyaAccentStore.swift").read_text()
    assert "i18n/accent.json" in store and "Resources/i18n/accent.json" in store
    # the bundle step copies every json of the folder, so accent.json ships without a change
    assert 'cp "$HERE/Resources/i18n/"*.json' in (APP / "buildtools" / "bundle.sh").read_text()


def test_accent_logic_is_in_core_where_core_checks_can_test_it():
    core = (APP / "Sources" / "LiveTipsCore" / "VolyaAccent.swift").read_text()
    assert "public static let maxWords = 2" in core
    checks = (APP / "Sources" / "CoreChecks" / "VolyaAccentChecks.swift").read_text()
    assert "func volyaAccentPB75()" in checks
    assert "volyaAccentPB75()" in (APP / "Sources" / "CoreChecks" / "main.swift").read_text()


# --- acceptance: a preview of every component in both modes ---

@pytest.mark.parametrize("name", NAMES)
def test_gallery_shows_every_component(name):
    assert re.search(r"\b" + name + r"\(", PREVIEW.read_text()), name


def test_gallery_is_previewed_in_light_and_dark():
    s = PREVIEW.read_text()
    assert "struct VolyaGallery_Previews: PreviewProvider" in s
    assert "environment(\\.colorScheme, .light)" in s and "environment(\\.colorScheme, .dark)" in s
    # #Preview needs the full Xcode; the package builds with the Command Line Tools
    assert "#Preview" not in code(PREVIEW)


def test_panel_and_card_stack_several_children_in_one_shape():
    s = COMPONENTS.read_text()
    # modifiers on a multi-view ViewBuilder closure would be applied to each child: one shape per child
    assert s.count("VStack(alignment: .leading, spacing: VM.gap, content: content)") == 2
    assert not re.search(r"(?:let card = |^\s+)content\(\)\s*$", s, re.M)
    # the placeholder of a field in a panel is the light panel grey (the page grey is 1.5:1 on the dark field)
    assert "var placeholder: Color { inPanel ? c(t.panelInk2) : c(t.placeholder) }" in s


def test_a_panel_never_puts_white_text_on_a_white_surface():
    s = COMPONENTS.read_text()
    # controls that paint their own white surface use page colours even inside a panel
    assert s.count("var page: VolyaCtx { VolyaCtx(t: t, inPanel: false) }") == 1
    assert s.count("env.page") >= 4
    assert "let ctx = VolyaCtx(t: v.t, inPanel: panel)" in s
    # the decor sits behind the content, not over it
    panel = re.search(r"struct VPanel.*?\n\}\n", s, re.S).group(0)
    assert ".overlay(alignment: .bottomTrailing)" not in panel and ".background(alignment: .bottomTrailing)" in panel
    # the system's focus ring is off, ours is the only one
    assert s.count(".focusEffectDisabled()") >= 6


def test_gallery_shows_the_variants_and_states():
    s = PREVIEW.read_text()
    for token in (".xl", ".section", "glass: true", "selected: true", ".state(.ready)", ".state(.needs)", ".state(.rec)", ".state(.off)",
                  ".state(.info)", ".state(.error)", "small: true", ".panelPrimary", ".panelSecondary", ".link", ".quiet", "isRunning: true",
                  "variant: .panel", "kind: .mono", "kind: .search", "error:", ".number(", ".icon(", "showsDivider: false",
                  ".error", ".warning", ".info", ".ask"):
        assert token in s, token


# --- acceptance: no screen changes yet ---

def test_components_are_referenced_only_from_the_volya_folder():
    # PB-77: screens take the components through their Volya layout files (Sources/LiveTips/Volya), never from the old layouts.
    pattern = re.compile(r"\b(?:" + "|".join(NAMES) + r")\(|VolyaGallery|VolyaAccentStore|\bVM\.")
    files = list(SRC.rglob("*.swift")) + list(PKG.rglob("*.swift"))   # PB-144: the package holds moved views
    users = [str(p.relative_to(ROOT)) for p in files if VOLYA not in p.parents and pattern.search(p.read_text())]
    assert users == [], users


# --- repo rules on the new files ---

def test_no_long_dash_no_stray_files_in_the_new_files():
    files = list(VOLYA.glob("*")) + [APP / "Sources/LiveTipsCore/VolyaAccent.swift", APP / "Sources/CoreChecks/VolyaAccentChecks.swift", ACCENT_JSON]
    assert all(p.suffix == ".swift" for p in VOLYA.glob("*")), "only Swift sources in Volya/ (no scratch, backups or output)"
    assert {"VolyaAccentStore.swift", "VolyaComponents.swift", "VolyaMetrics.swift", "VolyaPreview.swift"} <= {p.name for p in VOLYA.glob("*")}
    for p in files:
        assert chr(0x2014) not in p.read_text(), p


# --- fix round 1: field edges at 3:1, the field focus ring, the spinner motion of Volya ---

def block(src, name):
    """The source of `struct <name>` up to the next top-level declaration or MARK."""
    m = re.search(r"^struct " + name + r"\b.*?(?=^// MARK|^struct |^enum |^private |\Z)", src, re.S | re.M)
    assert m, name
    return m.group(0)


def test_vfield_draws_the_focus_ring_outside_and_with_an_error():
    f = block(code(COMPONENTS), "VField")
    # the field knows its focus by @FocusState (the environment isFocused is false outside the TextField), so the ring
    # is drawn from that state, on the box (not the caption), whatever the border colour is (error included)
    assert "@FocusState private var focused" in f
    assert ".vRing(v.t.radiusField, active: focused, v)" in f
    assert f.index(".overlay(shape.strokeBorder(border") < f.index(".vRing(") < f.index("if let error")
    # the resting edge is never invisible or the 1.15:1 frame grey
    assert "Color.clear" not in f and "v.frame" not in f
    assert "let border: Color = error != nil ? v.fieldDanger : (focused ? v.ring : v.edge)" in f
    ring = code(COMPONENTS)
    assert "func vRing(_ radius: CGFloat, active: Bool, _ v: VolyaCtx)" in ring and "VM.ringOffset" in ring
    assert "content.vRing(radius, active: focused, v)" in ring


def _theme(name):
    src = (PKG / "PNTheme+Tokens.swift").read_text()
    m = re.search(r"static let " + name + r" = PNTheme\((.*?hairline: \d+)\)", src, re.S)
    assert m, name
    body = m.group(1)

    def tok(k):
        mm = re.search(r"\b" + k + r": (?:PNRGBA\()?0x([0-9A-F]{6})", body)
        return mm.group(1) if mm else None
    return tok


def _over(fg, alpha, bg):
    """A colour with alpha composited over an opaque ground."""
    a = [int(fg[i:i + 2], 16) for i in (0, 2, 4)]
    b = [int(bg[i:i + 2], 16) for i in (0, 2, 4)]
    return "".join("%02X" % round(x * alpha + y * (1 - alpha)) for x, y in zip(a, b))


@pytest.mark.parametrize("mode", ["volyaLight", "volyaDark"])
def test_field_edges_reach_3_to_1_on_every_ground_and_fill(mode):
    from test_theme_volya import contrast
    t, dark = _theme(mode), _theme("volyaDark")
    grounds = {"bg": t("bg"), "surface": t("surface")}
    # VolyaCtx: page field fill is surface (Light) or darkFieldBg (Dark); the search field on Light is surface2
    page_fills = [t("darkFieldBg")] if mode == "volyaDark" else [t("surface"), t("surface2")]
    for g, gc in grounds.items():
        for fill in page_fills:
            for name, edge in (("field", t("field")), ("actEdge", t("actEdge")), ("danger", t("danger"))):
                for against, col in ((g, gc), ("fill " + fill, fill)):
                    assert contrast(edge, col) >= 3, f"{mode} page {name} on {against}: {contrast(edge, col):.2f}"
    # in a panel: the deep blue (Light) or the glass card (Dark, 0.9 over bg); the fill is darkFieldBg
    panel = t("panelBg") or _over(t("glassTop"), 0.9, t("bg"))
    fill = t("darkFieldBg")
    for name, edge in (("panelInk2", t("panelInk2")), ("ring accent", t("accent")), ("fieldDanger", dark("danger"))):
        for against, col in (("panel", panel), ("fill", fill)):
            assert contrast(edge, col) >= 3, f"{mode} panel {name} on {against}: {contrast(edge, col):.2f}"
    s = COMPONENTS.read_text()
    assert "var edge: Color { inPanel ? c(t.panelInk2) : c(t.field) }" in s
    assert "var fieldDanger: Color { inPanel ? c(PNTheme.resolve(.volya, dark: true).danger) : c(t.danger) }" in s


def test_volya_spinner_moves_by_volya_tokens_not_the_app_style():
    # PNSpinner read drawSteps from the app style (Roadbook: 6 steps); the Volya button passes its own tokens
    s = COMPONENTS.read_text()
    assert re.search(r"PNSpinner\(size: VM\.spinner,[^\n]*theme: v\.t\)", s)
    brand = (SRC / "BrandComponents.swift").read_text()
    assert "var theme: PNTheme? = nil" in brand and "let t = theme ?? appTheme" in brand
    assert "PNMotion.draw(tl.date, steps: t.drawSteps)" in brand
    # and nothing in the Volya files reads the app style any other way
    for f in VOLYA.glob("*.swift"):
        c = code(f)
        for api in ("PN.C.", "PN.Font", "\\.pnTheme", "PNThemeModel", "pnRole"):
            assert api not in c, (f.name, api)
