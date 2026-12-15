// Volya components (PB-75, step 2 of 4; handoff spec sections 5, 6 and 9). The 16 shared pieces every Volya screen is built from:
// VTitle, VPanel, VCard, VChip, VButton, VSegmented, VToggle, VCheckbox, VField, VTile, VRow, VStepBar, VProgress,
// VBanner, VSidebar, VSectionHead. No screen uses them yet (steps 3 and 4 do); VolyaPreview.swift draws all of them.
//
// Tokens only: colours, radii, line widths and fonts come from PNTheme resolved for .volya in the mode of the view's
// colorScheme (never from the global style, so a component looks the same whatever style the app is on); every other
// size, opacity and duration is a named VM constant (VolyaMetrics.swift). No literal colour or size in this file.
// Accessibility (spec 9): real Button, Toggle and TextField; an accessibility label on every icon-only button; state
// chips say their word; dots, tiles and decor are hidden from VoiceOver; Reduce Motion drops the animations.

import SwiftUI
import LiveTipsCore

// MARK: - Tokens in the environment

struct VolyaInPanelKey: EnvironmentKey { static let defaultValue = false }

extension EnvironmentValues {
    /// True inside a VPanel: text, links and controls take their panel colours.
    var volyaInPanel: Bool {
        get { self[VolyaInPanelKey.self] }
        set { self[VolyaInPanelKey.self] = newValue }
    }
    /// The Volya tokens for this view's mode, with the panel flag.
    var volya: VolyaCtx { VolyaCtx(t: PNTheme.resolve(.volya, dark: colorScheme == .dark), inPanel: volyaInPanel) }
}

/// The Volya tokens a component needs, with the panel switch applied in one place.
struct VolyaCtx {
    let t: PNTheme
    let inPanel: Bool

    private func c(_ v: UInt32) -> Color { Color(pnHex: v) }
    var dark: Bool { t.dark }
    /// The same tokens on the page: what a control that paints its own white surface uses, even inside a panel.
    var page: VolyaCtx { VolyaCtx(t: t, inPanel: false) }
    var ink: Color { c(inPanel ? t.panelInk : t.ink) }
    var ink2: Color { c(inPanel ? t.panelInk2 : t.ink2) }
    var ink3: Color { c(inPanel ? t.panelInk2 : t.ink3) }
    var surface: Color { c(t.surface) }
    var surface2: Color { c(t.surface2) }
    var frame: Color { c(t.frame) }
    /// The resting edge of a white control (chip, secondary button): none where the theme lifts controls with a shadow
    /// (Light: owner, 2026-12-08, no ring around a button), the frame where it has none (Dark).
    var rest: Color { t.chipShadow == nil ? frame : .clear }
    var rule: Color { inPanel ? t.panelRule.color : c(t.rule) }
    var accent: Color { c(t.accent) }
    var onAccent: Color { c(t.onAccent) }
    /// Links and accent words: the deep teal on a light ground, the turquoise on a dark one (and in every panel: 3.2).
    var link: Color { c(inPanel ? t.accent : t.link) }
    /// The keyboard focus ring (the turquoise in a panel: the deep teal is not readable on the deep blue).
    var ring: Color { c(inPanel ? t.accent : t.actEdge) }
    var edge: Color { inPanel ? c(t.panelInk2) : c(t.field) }
    var danger: Color { c(t.danger) }
    /// The field error border: in a panel the danger of the dark grounds (the light danger is 2.66:1 on the deep blue).
    var fieldDanger: Color { inPanel ? c(PNTheme.resolve(.volya, dark: true).danger) : c(t.danger) }
    var fieldFill: Color { (inPanel || dark) ? c(t.darkFieldBg) : c(t.surface) }
    var fieldInk: Color { (inPanel || dark) ? c(t.panelInk) : c(t.ink) }
    /// Placeholders: the token on the page; in a panel the field is the dark field, so the light panel grey.
    var placeholder: Color { inPanel ? c(t.panelInk2) : c(t.placeholder) }
    /// Dark has nothing darker than its page: a panel is then a glass card.
    var panelIsGlass: Bool { t.panelBg == nil }
}

private func vFont(_ t: PNTheme, _ role: PNFontRole, _ size: CGFloat, _ weight: Font.Weight = .regular) -> Font {
    t.font(role, size, weight)
}

// MARK: - Shared modifiers

/// The 2 pt keyboard focus ring in `actEdge`, 2 pt outside the control, following its radius (spec 6).
private struct VFocusRing: ViewModifier {
    let radius: CGFloat
    @Environment(\.volya) private var v
    @Environment(\.isFocused) private var focused

    func body(content: Content) -> some View { content.vRing(radius, active: focused, v) }
}

private extension View {
    func vFocusRing(_ radius: CGFloat) -> some View { modifier(VFocusRing(radius: radius)) }

    /// The ring itself, for a control that knows its focus another way (VField has a @FocusState).
    func vRing(_ radius: CGFloat, active: Bool, _ v: VolyaCtx) -> some View {
        let w = v.t.border, off = VM.ringOffset
        return overlay {
            if active {
                RoundedRectangle(cornerRadius: radius + off + w / 2, style: .continuous)
                    .stroke(v.ring, lineWidth: w)
                    .padding(-(off + w / 2))
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
            }
        }
    }

    /// The shadow of a white or turquoise control: the design's drop (0 12 5) lifted by two thirds, so it sits under the control
    /// and never rings it (owner, 2026-12-07: the 12 pt drop read as detached; 2026-12-08: the tight 1 pt shadow read as a ring). It is drawn only where the theme has a chip shadow (Volya Light), in the token's colour, or in `tint`
    /// for an accent control, so a turquoise button and a white one carry the same shadow.
    func vShadow(_ s: PNShadow?, tint: Color? = nil) -> some View {
        let base = tint.map { $0.opacity(VM.shadowTintOpacity) } ?? s.map { Color(pnHex: $0.color.rgb).opacity(VM.shadowOpacity) }
        return shadow(color: s == nil ? .clear : (base ?? .clear), radius: VM.shadowRadius, x: 0, y: VM.shadowY)
    }
}

/// Which ground a control sits on: the page (light) or a panel.
enum VVariant { case light, panel }

// MARK: - VTitle

enum VTitleSize { case xl, l, m, s, section }

/// A title in Hanken Grotesk with up to two accent words from accent.json (a key without an entry has no accent).
struct VTitle: View {
    private let text: String
    private let accentWords: String?
    var size: VTitleSize
    @Environment(\.volya) private var v

    /// A title from the interface catalog; the accent words come from accent.json.
    init(_ key: String, size: VTitleSize = .m, args: [String: String] = [:]) {
        self.text = L(key, args)
        self.accentWords = VolyaAccentStore.words(forKey: key)
        self.size = size
    }
    /// A title that is already text (a call's name); `accent` is optional.
    init(text: String, accent: String? = nil, size: VTitleSize = .m) {
        self.text = text
        self.accentWords = accent
        self.size = size
    }

    private var points: CGFloat {
        switch size {
        case .xl: return VM.titleXL
        case .l: return VM.titleL
        case .m: return VM.titleM
        case .s: return VM.titleS
        case .section: return VM.titleSection
        }
    }

    var body: some View {
        var out = AttributedString()
        for run in VolyaAccent.runs(of: text, accentWords: accentWords) {
            var piece = AttributedString(run.text)
            if run.accent { piece.foregroundColor = v.link }
            out += piece
        }
        let multiplier = size == .section ? VM.lineSection : VM.lineDisplay
        return Text(out)
            .font(vFont(v.t, .display, points, .semibold))
            .tracking(v.t.dTrack * points)
            .lineSpacing(VM.leading(points, multiplier))
            .foregroundStyle(v.ink)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }
}

// MARK: - VPanel

/// A deep blue panel inside a light page (Light), a glass card on Dark and when nested in a panel. The Route P outline
/// sits in the lower right corner, clipped and hidden from VoiceOver.
struct VPanel<Content: View>: View {
    var decor = true
    var glass = false
    @ViewBuilder var content: () -> Content
    @Environment(\.volya) private var v

    var body: some View {
        let useGlass = glass || v.panelIsGlass || v.inPanel
        let radius = useGlass ? v.t.radiusGlass : v.t.radiusCard
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        let line = VM.glassLine()
        let gradient = LinearGradient(colors: [v.t.glassTop.color, v.t.glassBottom.color], startPoint: line.start, endPoint: line.end)
        VStack(alignment: .leading, spacing: VM.gap, content: content)
            .environment(\.volyaInPanel, true)
            .padding(.vertical, VM.cardPadV)
            .padding(.horizontal, VM.cardPadH)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(alignment: .bottomTrailing) {
                ZStack(alignment: .bottomTrailing) {
                    if useGlass { shape.fill(gradient) } else { shape.fill(Color(pnHex: v.t.panelBg ?? v.t.bg)) }
                    // behind the content: the outline never crosses text or a button
                    if decor { VDecor(size: VM.decor, color: Color(pnHex: v.t.panelDecor)) }
                }
            }
            .clipShape(shape)
            .overlay {
                if useGlass { shape.strokeBorder(v.t.glassBorder.color, lineWidth: v.t.hairline) }
            }
    }
}

/// The Route P outline of a panel corner (decorative).
private struct VDecor: View {
    let size: CGFloat
    let color: Color

    var body: some View {
        Canvas { ctx, sz in
            let s = sz.height / Brand.markBox.height
            let tf = RouteGeometry.transform(height: sz.height, x: (sz.width - Brand.markBox.width * s) / 2, y: 0)
            ctx.stroke(RouteGeometry.path.applying(tf), with: .color(color),
                       style: StrokeStyle(lineWidth: Brand.markStroke * s, lineCap: .round, lineJoin: .round))
        }
        .frame(width: size, height: size)
        .offset(x: size * VM.decorShift, y: size * VM.decorShift)
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }
}

// MARK: - VCard

/// A white card with a 2 pt frame; selectable: a button whose chosen state is a 2 pt accent border.
struct VCard<Content: View>: View {
    var selected: Bool? = nil
    var action: (() -> Void)? = nil
    @ViewBuilder var content: () -> Content
    @Environment(\.volya) private var env
    @State private var hovering = false

    var body: some View {
        // a white card is a page colour even inside a panel: its content is not in a panel
        let v = env.page
        let shape = RoundedRectangle(cornerRadius: v.t.radiusCard, style: .continuous)
        let border = (selected ?? false) ? v.accent : (hovering && action != nil ? v.link : v.frame)
        let card = VStack(alignment: .leading, spacing: VM.gap, content: content)
            .environment(\.volyaInPanel, false)
            .padding(.vertical, VM.cardPadV)
            .padding(.horizontal, VM.cardPadH)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(shape.fill(v.surface))
            .overlay(shape.strokeBorder(border, lineWidth: v.t.border))
            .contentShape(shape)
            .onHover { hovering = $0 }
        if let action {
            Button(action: action) { card }
                .buttonStyle(VPlainButtonStyle(radius: v.t.radiusCard))
            .focusEffectDisabled()
                .accessibilityAddTraits((selected ?? false) ? .isSelected : [])
        } else {
            card
        }
    }
}

/// A button that adds nothing of its own except the focus ring.
private struct VPlainButtonStyle: ButtonStyle {
    let radius: CGFloat
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.vFocusRing(radius)
    }
}

// MARK: - VChip

enum VChipState { case ready, needs, rec, off, info, error }
enum VChipKind: Equatable { case plain, selected, state(VChipState) }

/// A capsule: a filter or tab (plain, selected; a button when it has an action) or a status with a dot and its word.
struct VChip: View {
    let text: String
    var kind: VChipKind = .plain
    var small = false
    var action: (() -> Void)? = nil
    @Environment(\.volya) private var env
    @State private var hovering = false

    private var v: VolyaCtx { env.page }
    private var height: CGFloat { small ? VM.chipSmall : VM.chip }

    var body: some View {
        let face = Face(text: text, kind: kind, small: small, hovering: hovering && action != nil)
            .onHover { hovering = $0 }
        if let action {
            Button(action: action) { face }
                .buttonStyle(VPlainButtonStyle(radius: min(v.t.radiusChip, height / 2)))
            .focusEffectDisabled()
        } else {
            face
        }
    }

    private struct Face: View {
        let text: String
        let kind: VChipKind
        let small: Bool
        let hovering: Bool
        @Environment(\.volya) private var env
        /// A chip is white: page colours, also inside a panel.
        private var v: VolyaCtx { env.page }

        var body: some View {
            let h = small ? VM.chipSmall : VM.chip
            let shape = RoundedRectangle(cornerRadius: min(v.t.radiusChip, h / 2), style: .continuous)
            let look = style
            HStack(spacing: VM.tight) {
                if let dot = look.dot {
                    Circle().fill(dot).frame(width: VM.dot, height: VM.dot).accessibilityHidden(true)
                }
                Text(text)
                    .font(vFont(v.t, .text, small ? VM.chipTextSmall : VM.chipText, .semibold))
                    .foregroundStyle(look.text)
                    .lineLimit(1)
                    .fixedSize()
            }
            .padding(.horizontal, small ? VM.chipPadHSmall : VM.chipPadH)
            .frame(height: h)
            .background(shape.fill(look.fill))
            .overlay(shape.strokeBorder(hovering && look.hoverable ? v.link : look.border, lineWidth: v.t.border))
            .vShadow(look.shadow ? v.t.chipShadow : nil, tint: kind == .selected ? v.accent : nil)
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(kind == .selected ? .isSelected : [])
        }

        private var style: (fill: Color, border: Color, text: Color, dot: Color?, shadow: Bool, hoverable: Bool) {
            func c(_ x: UInt32) -> Color { Color(pnHex: x) }
            switch kind {
            case .plain: return (v.surface, v.rest, v.ink, nil, true, true)
            case .selected: return (v.accent, v.accent, v.onAccent, nil, true, false)
            case .state(let s):
                switch s {
                case .ready: return (v.surface, v.rest, c(v.t.readyText), c(v.t.ready), true, true)
                case .needs: return (v.surface, c(v.t.notready), c(v.t.notreadyText), c(v.t.notready), true, false)
                case .rec: return (v.surface, v.rest, c(v.t.recText), c(v.t.rec), true, true)
                case .off: return (v.surface, v.rest, v.ink2, v.edge, true, true)
                case .info: return (v.surface, v.rest, v.ink, v.link, true, true)
                case .error: return (v.surface, v.danger, v.ink, v.danger, true, false)
                }
            }
        }
    }
}

// MARK: - VButton

enum VButtonKind { case primary, secondary, panelPrimary, panelSecondary, link, quiet }

/// A real button. Primary starts something (arrow ↗); secondary is a white button; link is an underlined text;
/// quiet has no frame. `isRunning` puts the brand spinner in place of the icon and disables it.
struct VButton: View {
    private let title: String?
    private let symbol: String?
    private let label: String
    var kind: VButtonKind
    var arrow: Bool
    var height: CGFloat
    var isRunning: Bool
    let action: () -> Void
    @Environment(\.volya) private var env
    /// A secondary button is white: page colours, also inside a panel (the panel pair is panelSecondary).
    private var v: VolyaCtx { kind == .secondary ? env.page : env }

    init(_ title: String, kind: VButtonKind = .primary, arrow: Bool = false, symbol: String? = nil,
         height: CGFloat = VM.buttonDialog, isRunning: Bool = false, action: @escaping () -> Void) {
        self.title = title; self.symbol = symbol; self.label = title
        self.kind = kind; self.arrow = arrow; self.height = height; self.isRunning = isRunning; self.action = action
    }
    /// An icon-only button: the accessibility label is required.
    init(symbol: String, accessibilityLabel: String, kind: VButtonKind = .secondary,
         height: CGFloat = VM.buttonInline, isRunning: Bool = false, action: @escaping () -> Void) {
        self.title = nil; self.symbol = symbol; self.label = accessibilityLabel
        self.kind = kind; self.arrow = false; self.height = height; self.isRunning = isRunning; self.action = action
    }

    var body: some View {
        Button(action: action) {
            HStack(spacing: VM.tight) {
                if isRunning {
                    PNSpinner(size: VM.spinner, line: textColor, dot: Color(pnHex: v.t.spDot), track: textColor.opacity(VM.disabled), theme: v.t)
                } else if let symbol {
                    Image(systemName: symbol).font(.system(size: VM.iconSize, weight: .semibold)).accessibilityHidden(true)
                }
                if let title {
                    Text(title).lineLimit(1).fixedSize()
                    if arrow { Text(VM.arrow).accessibilityHidden(true) }
                }
            }
        }
        .buttonStyle(VButtonStyle(kind: kind, height: height, symbolOnly: title == nil))
        .focusEffectDisabled()
        .disabled(isRunning)
        .accessibilityLabel(label)
    }

    private var textColor: Color {
        switch kind {
        case .primary, .panelPrimary: return v.onAccent
        case .secondary: return v.ink
        case .panelSecondary: return Color(pnHex: v.t.panelInk)
        case .link: return v.link
        case .quiet: return v.ink2
        }
    }
}

private struct VButtonStyle: ButtonStyle {
    let kind: VButtonKind
    let height: CGFloat
    let symbolOnly: Bool

    func makeBody(configuration: Configuration) -> some View {
        Face(kind: kind, height: height, symbolOnly: symbolOnly, pressed: configuration.isPressed, label: configuration.label)
    }

    private struct Face<Label: View>: View {
        let kind: VButtonKind
        let height: CGFloat
        let symbolOnly: Bool
        let pressed: Bool
        let label: Label
        @Environment(\.volya) private var env
        @Environment(\.isEnabled) private var enabled
        @State private var hovering = false
        private var v: VolyaCtx { kind == .secondary ? env.page : env }

        var body: some View {
            let t = v.t
            let shape = RoundedRectangle(cornerRadius: t.radiusButton, style: .continuous)
            let font = vFont(t, .text, VM.button, .semibold)
            Group {
                switch kind {
                case .link:
                    VStack(spacing: VM.underlineOffset) {
                        label.font(font).foregroundStyle(v.link)
                        Rectangle().fill(v.link).frame(height: t.border)
                    }
                    .fixedSize()
                    .vFocusRing(t.radiusField)
                case .primary, .panelPrimary:
                    label.font(font).foregroundStyle(v.onAccent)
                        .frame(minWidth: symbolOnly ? height : nil)
                        .padding(.horizontal, symbolOnly ? 0 : VM.buttonPadH)
                        .frame(height: height)
                        .background(shape.fill(v.accent))
                        .overlay(shape.fill(v.onAccent.opacity(pressed ? VM.pressed : (hovering ? VM.hover : 0))))
                        .vShadow(kind == .primary && !v.inPanel ? t.chipShadow : nil, tint: v.accent)
                        .vFocusRing(t.radiusButton)
                case .secondary, .panelSecondary:
                    let panel = kind == .panelSecondary
                    let border = hovering ? (panel ? v.accent : v.link) : (panel ? t.glassBorder.color : v.rest)
                    label.font(font).foregroundStyle(panel ? Color(pnHex: t.panelInk) : v.ink)
                        .frame(minWidth: symbolOnly ? height : nil)
                        .padding(.horizontal, symbolOnly ? 0 : VM.buttonPadH)
                        .frame(height: height)
                        .background(shape.fill(panel ? Color.clear : v.surface))
                        .overlay(shape.strokeBorder(border, lineWidth: t.border))
                        .vShadow(panel ? nil : t.chipShadow)
                        .vFocusRing(t.radiusButton)
                case .quiet:
                    label.font(font).foregroundStyle(v.ink2)
                        .frame(minWidth: symbolOnly ? height : nil)
                        .padding(.horizontal, symbolOnly ? 0 : VM.buttonPadH)
                        .frame(height: height)
                        .background(shape.fill(hovering ? (v.inPanel ? t.panelRule.color : v.surface2) : Color.clear))
                        .vFocusRing(t.radiusButton)
                }
            }
            .opacity(enabled ? 1 : VM.disabled)
            .contentShape(shape)
            .onHover { hovering = $0 }
        }
    }
}

// MARK: - VSegmented

struct VOption<Value: Hashable>: Hashable {
    let value: Value
    let title: String
    init(_ value: Value, _ title: String) { self.value = value; self.title = title }
}

/// One group with a 2 pt border; the chosen segment is filled with the accent.
struct VSegmented<Value: Hashable>: View {
    let options: [VOption<Value>]
    @Binding var selection: Value
    var variant: VVariant = .light
    @Environment(\.volya) private var v

    var body: some View {
        let panel = variant == .panel
        // it paints its own surface: the variant says which ground, not where it happens to sit
        let ctx = VolyaCtx(t: v.t, inPanel: panel)
        let group = RoundedRectangle(cornerRadius: v.t.radiusChip, style: .continuous)
        HStack(spacing: 0) {
            ForEach(options, id: \.value) { o in
                Segment(title: o.title, chosen: o.value == selection, ctx: ctx) { selection = o.value }
            }
        }
        .padding(VM.segmentInset)
        .background(group.fill(panel ? Color.clear : ctx.surface))
        .overlay(group.strokeBorder(panel ? v.t.glassBorder.color : ctx.frame, lineWidth: v.t.border))
        .accessibilityElement(children: .contain)
    }

    private struct Segment: View {
        let title: String
        let chosen: Bool
        let ctx: VolyaCtx
        let action: () -> Void
        @State private var hovering = false

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: ctx.t.radiusSegment, style: .continuous)
            Button(action: action) {
                Text(title)
                    .font(vFont(ctx.t, .text, VM.button, .semibold))
                    .foregroundStyle(chosen ? ctx.onAccent : ctx.ink2)
                    .lineLimit(1)
                    .padding(.horizontal, VM.buttonPadH)
                    .frame(height: VM.buttonInline)
                    .background(shape.fill(chosen ? ctx.accent : (hovering ? (ctx.inPanel ? ctx.t.panelRule.color : ctx.surface2) : Color.clear)))
                    .contentShape(shape)
            }
            .buttonStyle(VPlainButtonStyle(radius: ctx.t.radiusSegment))
            .focusEffectDisabled()
            .onHover { hovering = $0 }
            .accessibilityAddTraits(chosen ? .isSelected : [])
        }
    }
}

// MARK: - VToggle and VCheckbox

/// A switch: accent track when on, the field edge when off, a knob that slides in 0.12 s (not with Reduce Motion).
struct VToggle: View {
    let label: String
    @Binding var isOn: Bool
    var variant: VVariant = .light
    var showsLabel = true

    var body: some View {
        Toggle(isOn: $isOn) { Text(label) }
            .toggleStyle(VToggleStyle(variant: variant, title: label, showsLabel: showsLabel))
    }
}

private struct VToggleStyle: ToggleStyle {
    let variant: VVariant
    let title: String
    let showsLabel: Bool

    func makeBody(configuration: Configuration) -> some View {
        Face(variant: variant, title: title, showsLabel: showsLabel, configuration: configuration)
    }

    private struct Face: View {
        let variant: VVariant
        let title: String
        let showsLabel: Bool
        let configuration: ToggleStyleConfiguration
        @Environment(\.volya) private var base
        @Environment(\.isEnabled) private var enabled
        @Environment(\.accessibilityReduceMotion) private var reduce

        var body: some View {
            let v = VolyaCtx(t: base.t, inPanel: variant == .panel || base.inPanel)
            let on = configuration.isOn
            let track = Capsule()
            let travel = VM.toggleWidth - VM.toggleKnob - v.t.border - v.t.border
            Button { configuration.isOn.toggle() } label: {
                HStack(spacing: VM.gap) {
                    if showsLabel {
                        configuration.label.font(vFont(v.t, .text, VM.body)).foregroundStyle(v.ink)
                        Spacer(minLength: VM.gap)
                    }
                    ZStack(alignment: .leading) {
                        track.fill(on ? v.accent : Color.clear)
                        track.strokeBorder(on ? v.accent : v.edge, lineWidth: v.t.border)
                        Circle()
                            .fill(on ? Color(pnHex: v.t.panelInk) : v.edge)
                            .frame(width: VM.toggleKnob, height: VM.toggleKnob)
                            .offset(x: v.t.border + (on ? travel : 0))
                    }
                    .frame(width: VM.toggleWidth, height: VM.toggleHeight)
                    .animation(reduce ? nil : .easeOut(duration: VM.toggleSeconds), value: on)
                    .accessibilityHidden(true)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(VPlainButtonStyle(radius: VM.toggleHeight / 2))
            .focusEffectDisabled()
            .opacity(enabled ? 1 : VM.disabled)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(title)
            .accessibilityAddTraits(.isToggle)
            .accessibilityAddTraits(on ? .isSelected : [])
        }
    }
}

/// A checkbox: radius 6, an accent fill with a check when on.
struct VCheckbox: View {
    let label: String
    @Binding var isOn: Bool
    var variant: VVariant = .light

    var body: some View {
        Toggle(isOn: $isOn) { Text(label) }
            .toggleStyle(VCheckboxStyle(variant: variant, title: label))
    }
}

private struct VCheckboxStyle: ToggleStyle {
    let variant: VVariant
    let title: String

    func makeBody(configuration: Configuration) -> some View {
        Face(variant: variant, title: title, configuration: configuration)
    }

    private struct Face: View {
        let variant: VVariant
        let title: String
        let configuration: ToggleStyleConfiguration
        @Environment(\.volya) private var base
        @Environment(\.isEnabled) private var enabled

        var body: some View {
            let v = VolyaCtx(t: base.t, inPanel: variant == .panel || base.inPanel)
            let on = configuration.isOn
            let box = RoundedRectangle(cornerRadius: v.t.radiusCheckbox, style: .continuous)
            Button { configuration.isOn.toggle() } label: {
                HStack(spacing: VM.gap) {
                    ZStack {
                        box.fill(on ? v.accent : Color.clear)
                        box.strokeBorder(on ? v.accent : v.edge, lineWidth: v.t.border)
                        if on {
                            Image(systemName: "checkmark").font(.system(size: VM.checkSize, weight: .bold)).foregroundStyle(v.onAccent)
                        }
                    }
                    .frame(width: VM.checkbox, height: VM.checkbox)
                    .accessibilityHidden(true)
                    configuration.label.font(vFont(v.t, .text, VM.body)).foregroundStyle(v.ink)
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(VPlainButtonStyle(radius: v.t.radiusCheckbox))
            .focusEffectDisabled()
            .opacity(enabled ? 1 : VM.disabled)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(title)
            .accessibilityAddTraits(.isToggle)
            .accessibilityAddTraits(on ? .isSelected : [])
        }
    }
}

// MARK: - VField

enum VFieldKind { case light, panel, mono, search }

/// A text field: resting border `field` (3:1), focus border `actEdge` plus the 2 pt focus ring 2 pt outside,
/// error border `danger` with the message under it in ink; focus and error show together.
struct VField: View {
    @Binding var text: String
    let placeholder: String
    var kind: VFieldKind = .light
    var error: String? = nil
    var onSubmit: () -> Void = {}
    @Environment(\.volya) private var base
    @FocusState private var focused: Bool

    var body: some View {
        let v = VolyaCtx(t: base.t, inPanel: kind == .panel || base.inPanel)
        let shape = RoundedRectangle(cornerRadius: v.t.radiusField, style: .continuous)
        let tall = v.inPanel || v.dark
        let fill = kind == .search && !tall ? v.surface2 : v.fieldFill
        // 3.2: the resting edge is `field` (panelInk2 in a panel), at least 3:1 on the ground and on the field fill
        let border: Color = error != nil ? v.fieldDanger : (focused ? v.ring : v.edge)
        VStack(alignment: .leading, spacing: VM.tight) {
            HStack(spacing: VM.gap) {
                if kind == .search {
                    Image(systemName: "magnifyingglass").font(.system(size: VM.iconSize)).foregroundStyle(v.placeholder).accessibilityHidden(true)
                }
                TextField(placeholder, text: $text, prompt: Text(placeholder).foregroundColor(v.placeholder))
                    .textFieldStyle(.plain)
                    .font(kind == .mono ? vFont(v.t, .mono, VM.mono) : vFont(v.t, .text, VM.body))
                    .foregroundStyle(v.fieldInk)
                    .focused($focused)
                    .onSubmit(onSubmit)
            }
            .padding(.horizontal, VM.fieldPadH)
            .frame(height: tall ? VM.fieldDark : VM.fieldLight)
            .background(shape.fill(fill))
            .overlay(shape.strokeBorder(border, lineWidth: v.t.border))
            .vRing(v.t.radiusField, active: focused, v)   // spec 6: the focus ring outside, also over an error border
            if let error {
                Text(error).font(vFont(v.t, .text, VM.caption)).foregroundStyle(v.ink)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityHint(error ?? "")
    }
}

// MARK: - VTile

enum VTileContent { case icon(String), number(String) }

/// An icon or number tile (radius 4). An icon tile is decorative and hidden from VoiceOver; a number is read.
struct VTile: View {
    let content: VTileContent
    var size: CGFloat = VM.tileRow
    @Environment(\.volya) private var v

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: v.t.radiusTile, style: .continuous)
        let ink = Color(pnHex: v.t.tileInk)
        ZStack {
            shape.fill(v.t.tileBg.color)
            switch content {
            case .icon(let name):
                Image(systemName: name).font(.system(size: size * VM.tileGlyph, weight: .semibold)).foregroundStyle(ink)
            case .number(let n):
                Text(n).font(vFont(v.t, .display, size * VM.tileGlyph, .semibold)).foregroundStyle(ink)
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden({ if case .icon = content { return true } else { return false } }())
    }
}

// MARK: - VRow

/// A list row: title, an optional sub line, a trailing view, a hairline under it, surface2 on hover.
struct VRow<Trailing: View>: View {
    let title: String
    var sub: String? = nil
    var showsDivider = true
    @ViewBuilder var trailing: () -> Trailing
    @Environment(\.volya) private var v
    @State private var hovering = false

    var body: some View {
        HStack(spacing: VM.gapCard) {
            VStack(alignment: .leading, spacing: VM.subGap) {
                Text(title).font(vFont(v.t, .text, VM.rowTitle, .medium)).foregroundStyle(v.ink)
                if let sub {
                    Text(sub).font(vFont(v.t, .text, VM.caption)).foregroundStyle(v.ink3)
                        .lineSpacing(VM.leading(VM.caption, VM.lineText))
                }
            }
            Spacer(minLength: VM.gap)
            trailing()
        }
        .padding(.vertical, VM.rowPadV)
        .background(hovering ? (v.inPanel ? v.t.panelRule.color : v.surface2) : Color.clear)
        .overlay(alignment: .bottom) {
            if showsDivider { Rectangle().fill(v.rule).frame(height: v.t.hairline) }
        }
        .onHover { hovering = $0 }
        .accessibilityElement(children: .contain)
    }
}

extension VRow where Trailing == EmptyView {
    init(title: String, sub: String? = nil, showsDivider: Bool = true) {
        self.init(title: title, sub: sub, showsDivider: showsDivider) { EmptyView() }
    }
}

// MARK: - VStepBar

/// "STEP n OF total" and one segment per step; the done and current steps are accent.
struct VStepBar: View {
    let n: Int
    let total: Int
    @Environment(\.volya) private var v

    var body: some View {
        VStack(alignment: .leading, spacing: VM.gap) {
            Text(L("onb.stepOf", ["n": String(n), "total": String(total)]))
                .font(vFont(v.t, .text, VM.label, .semibold))
                .tracking(v.t.lblTrack * VM.label)
                .foregroundStyle(v.ink3)
            HStack(spacing: VM.stepGap) {
                ForEach(0..<max(total, 0), id: \.self) { i in
                    Capsule().fill(i < n ? v.accent : v.rule).frame(height: VM.stepBar)
                }
            }
            .accessibilityHidden(true)
        }
        .accessibilityElement(children: .combine)
    }
}

// MARK: - VProgress

/// A 6 pt rounded bar, `value` 0...1.
struct VProgress: View {
    let value: Double
    var variant: VVariant = .light
    @Environment(\.volya) private var base
    @Environment(\.accessibilityReduceMotion) private var reduce

    var body: some View {
        let v = VolyaCtx(t: base.t, inPanel: variant == .panel || base.inPanel)
        let share = max(0, min(1, value))
        GeometryReader { g in
            ZStack(alignment: .leading) {
                Capsule().fill(v.rule)
                Capsule().fill(v.accent).frame(width: g.size.width * share)
                    .animation(reduce ? nil : .easeOut(duration: VM.disclosureSeconds), value: share)
            }
        }
        .frame(height: VM.progress)
        .accessibilityElement()
        .accessibilityValue("\(Int((share * 100).rounded()))%")
    }
}

// MARK: - VBanner

enum VBannerKind { case error, warning, info, ask }

struct VBannerAction {
    let title: String
    let run: () -> Void
    init(_ title: String, run: @escaping () -> Void) { self.title = title; self.run = run }
}

/// A notice (error, warning, info) or the Ask bar (a panel). It comes from the top and fades; with Reduce Motion it only fades.
struct VBanner: View {
    let kind: VBannerKind
    let text: String
    var action: VBannerAction? = nil
    @Environment(\.volya) private var env
    @Environment(\.accessibilityReduceMotion) private var reduce
    /// A notice is a white card: page colours, also when shown inside a panel.
    private var v: VolyaCtx { env.page }

    private var word: String? {
        switch kind {
        case .error: return L("notice.level.error")
        case .warning: return L("notice.level.warning")
        case .info: return L("notice.level.info")
        case .ask: return nil
        }
    }

    var body: some View {
        Group {
            if kind == .ask {
                VPanel(decor: false) {
                    HStack(spacing: VM.gapCard) {
                        Text(text).font(vFont(v.t, .text, VM.body)).foregroundStyle(Color(pnHex: v.t.panelInk))
                        Spacer(minLength: VM.gap)
                        if let action { VButton(action.title, kind: .panelPrimary, height: VM.buttonPanel, action: action.run) }
                    }
                }
            } else {
                let shape = RoundedRectangle(cornerRadius: v.t.radiusCard, style: .continuous)
                let tone = tone
                HStack(spacing: VM.gapCard) {
                    Image(systemName: tone.symbol).font(.system(size: VM.iconSize, weight: .semibold))
                        .foregroundStyle(tone.color).accessibilityHidden(true)
                    Text(text).font(vFont(v.t, .text, VM.body)).foregroundStyle(v.ink)
                    Spacer(minLength: VM.gap)
                    if let action { VButton(action.title, kind: .secondary, height: VM.buttonInline, action: action.run) }
                }
                .padding(.vertical, VM.rowPadV)
                .padding(.horizontal, VM.cardPadH)
                .background(shape.fill(v.surface))
                .overlay(shape.strokeBorder(tone.color, lineWidth: v.t.border))
                .environment(\.volyaInPanel, false)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(word.map { $0 + ": " + text } ?? text)
        .transition(reduce ? .opacity : .move(edge: .top).combined(with: .opacity))
        .animation(reduce ? nil : .easeOut(duration: VM.bannerSeconds), value: text)
    }

    private var tone: (symbol: String, color: Color) {
        switch kind {
        case .error: return ("exclamationmark.octagon", v.danger)
        case .warning: return ("exclamationmark.triangle", Color(pnHex: v.t.notready))
        case .info, .ask: return ("info.circle", v.link)
        }
    }
}

// MARK: - VSidebar

struct VNavItem<ID: Hashable>: Identifiable {
    let id: ID
    let title: String
    let symbol: String
    init(_ id: ID, _ title: String, symbol: String) { self.id = id; self.title = title; self.symbol = symbol }
}

struct VNavGroup<ID: Hashable>: Identifiable {
    let title: String
    let items: [VNavItem<ID>]
    var id: String { title }
    init(_ title: String, _ items: [VNavItem<ID>]) { self.title = title; self.items = items }
}

/// The Settings navigation: groups with a label, items 34 pt high, the chosen one filled with the accent.
struct VSidebar<ID: Hashable>: View {
    let groups: [VNavGroup<ID>]
    @Binding var selection: ID
    @Environment(\.volya) private var v

    var body: some View {
        VStack(alignment: .leading, spacing: VM.cardPadV) {
            ForEach(groups) { g in
                VStack(alignment: .leading, spacing: VM.subGap) {
                    Text(g.title)
                        .font(vFont(v.t, .text, VM.label, .semibold))
                        .tracking(v.t.lblTrack * VM.label)
                        .foregroundStyle(v.ink3)
                        .padding(.horizontal, VM.chipPadH)
                        .accessibilityAddTraits(.isHeader)
                    ForEach(g.items) { item in
                        Item(item: item, chosen: item.id == selection) { selection = item.id }
                    }
                }
            }
        }
        .frame(width: VM.sidebarWidth, alignment: .leading)
        .accessibilityElement(children: .contain)
    }

    private struct Item: View {
        let item: VNavItem<ID>
        let chosen: Bool
        let action: () -> Void
        @Environment(\.volya) private var v
        @State private var hovering = false

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: v.t.radiusSegment, style: .continuous)
            Button(action: action) {
                HStack(spacing: VM.gap) {
                    Image(systemName: item.symbol).font(.system(size: VM.iconSize, weight: .medium)).accessibilityHidden(true)
                    Text(item.title).font(vFont(v.t, .text, VM.rowTitle, .medium)).lineLimit(1)
                    Spacer(minLength: 0)
                }
                .foregroundStyle(chosen ? v.onAccent : v.ink2)
                .padding(.horizontal, VM.chipPadH)
                .frame(height: VM.navItem)
                .background(shape.fill(chosen ? v.accent : (hovering ? v.surface2 : Color.clear)))
                .contentShape(shape)
            }
            .buttonStyle(VPlainButtonStyle(radius: v.t.radiusSegment))
            .focusEffectDisabled()
            .onHover { hovering = $0 }
            .accessibilityAddTraits(chosen ? .isSelected : [])
        }
    }
}

// MARK: - VSectionHead

/// A numbered section head: a number tile, the title, and the heavy 2 pt rule under both.
struct VSectionHead: View {
    let number: Int
    let title: String
    @Environment(\.volya) private var v

    init(number: Int, titleKey: String) { self.number = number; self.title = titleKey }

    var body: some View {
        VStack(alignment: .leading, spacing: VM.gap) {
            HStack(spacing: VM.gapCard) {
                VTile(content: .number(String(number)), size: VM.tileNumber)
                VTitle(title, size: .section)
            }
            Rectangle().fill(Color(pnHex: v.t.ruleStrong)).frame(height: v.t.ruleHeavy).accessibilityHidden(true)
        }
        .accessibilityElement(children: .combine)
    }
}
