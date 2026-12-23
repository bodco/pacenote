import SwiftUI
import LiveTipsCore

// PB-9 (layouts R6): the frame of the onboarding and the service windows (sign-in, What's new, Components, the install
// and sign-in errors), from the same pieces as the preparation screens (R3, PrepFlat.swift), the call pages (R2) and
// their confirmation sheet (PageConfirmSheet, the dialog size of the head):
// a left-aligned head in the display face, flat blocks under a rule instead of rounded cards, square framed fields,
// errors on a tinted block with a bar in the danger colour. Volya takes its own pieces (Volya/VolyaService.swift),
// branched here at the leaf, so the screens keep one body each: the same steps, texts, checks and actions.

/// The head of a service window or an onboarding step: a mono meta line, the title in the display face at the dialog
/// size of the boards (24, as PageConfirmSheet: the windows are fixed, the old title was 22), the line under it.
struct ServiceHead: View {
    var meta: String = ""
    let title: String
    var sub: String = ""
    var note: String = ""      // Daybook only: what the step explains, behind a "?"
    @Environment(\.pnTheme) private var t

    var body: some View {
        if t.style == .volya { volyaBody } else { standardBody }      // PB-9: Volya/VolyaService.swift
    }

    private var standardBody: some View {
        VStack(alignment: .leading, spacing: 6) {
            if !meta.isEmpty { PrepFieldLabel(text: daySentence(meta)).padding(.bottom, 2) }
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(t.cased(title)).font(t.homeDisplay(24, t.titleWeight)).tracking(t.dTrack * 24).foregroundStyle(PN.C.text)
                    .fixedSize(horizontal: false, vertical: true).accessibilityAddTraits(.isHeader)
                if t.style == .daybook { DayHint(text: note) }
            }
            if !sub.isEmpty {
                Text(sub).font(t.homeText(14)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// A flat block (board: a section under the heavy rule, or a row under the thin rule); a white card in Volya.
struct ServiceCard<Content: View>: View {
    /// true: a section (heavy rule); false: a row of a list (thin rule).
    var section = true
    var padding: CGFloat = 12
    @ViewBuilder var content: () -> Content
    @Environment(\.pnTheme) private var t

    var body: some View {
        if t.style == .volya { volyaBody } else { standardBody }      // PB-9: Volya/VolyaService.swift
    }

    @ViewBuilder private var standardBody: some View {
        if t.style == .daybook {      // a quiet plate, no rules
            VStack(alignment: .leading, spacing: 0, content: content)
                .padding(.vertical, max(padding, 4)).padding(.horizontal, 16)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusTile))
        } else {
        VStack(alignment: .leading, spacing: 0, content: content)
            .padding(.vertical, padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .overlay(alignment: .top) {
                Rectangle().fill(section ? PN.C.ruleStrong : PN.C.rule).frame(height: section ? t.ruleHeavy : 1)
            }
        }
    }
}

/// An error of a service window (install failed, no Python, sign-in refused): a tinted block with a bar in the
/// danger colour (board: like the "no project" block of Start a call); a white card with the error border in Volya.
struct ServiceProblem<Content: View>: View {
    @ViewBuilder var content: () -> Content
    @Environment(\.pnTheme) private var t

    var body: some View {
        if t.style == .volya { volyaBody } else { standardBody }      // PB-9: Volya/VolyaService.swift
    }

    private var standardBody: some View {
        VStack(alignment: .leading, spacing: 6, content: content)
            .padding(.horizontal, 12).padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(PN.C.surface2)
            .overlay(alignment: .leading) { Rectangle().fill(PN.C.danger).frame(width: 3) }
    }
}

/// The progress of the onboarding over the window: the 3 pt line in the accent; a rounded bar in Volya.
struct ServiceProgress: View {
    let value: Double
    @Environment(\.pnTheme) private var t

    var body: some View {
        if t.style == .volya { volyaBody } else { standardBody }      // PB-9: Volya/VolyaService.swift
    }

    private var standardBody: some View {
        GeometryReader { g in
            ZStack(alignment: .leading) {
                Rectangle().fill(PN.C.surface2)
                Rectangle().fill(PN.C.accentFill).frame(width: g.size.width * value)
            }
        }
        .frame(height: 3)
    }
}

/// The label over a field (board LBL, as in Start a call); the Volya label otherwise.
struct ServiceFieldLabel: View {
    let text: String
    @Environment(\.pnTheme) private var t

    var body: some View {
        if t.style == .volya { volyaBody } else { PrepFieldLabel(text: text) }      // PB-9: Volya/VolyaService.swift
    }
}

/// The frame of a text field (board: square, 1.5 pt in the field colour; Volya: the rounded field). The field stays
/// the real TextField or SecureField of the screen with its focus; only the frame changes.
struct ServiceFieldFrame: ViewModifier {
    var height: CGFloat = 36
    var error = false
    @Environment(\.pnTheme) private var t

    func body(content: Content) -> some View {
        Group {
            if t.style == .volya {
                volyaBody(content.textFieldStyle(.plain))      // PB-9: Volya/VolyaService.swift
            } else if t.style == .daybook && !error {
                content.dayField(height: height)
            } else {
                content.textFieldStyle(.plain).font(t.homeText(15))
                    .prepField(height: height, border: error ? PN.C.danger : nil)
            }
        }
    }
}

extension View {
    func serviceField(height: CGFloat = 36, error: Bool = false) -> some View {
        modifier(ServiceFieldFrame(height: height, error: error))
    }
}

/// The bar under a service window: a rule over the buttons (board footer, as in Start a call).
struct ServiceFooter<Content: View>: View {
    @ViewBuilder var content: () -> Content
    @Environment(\.pnTheme) private var t

    var body: some View {
        if t.style == .volya { volyaBody } else { standardBody }      // PB-9: Volya/VolyaService.swift
    }

    private var standardBody: some View {
        VStack(alignment: .leading, spacing: 8, content: content)
            .padding(.top, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .overlay(alignment: .top) { if t.style != .daybook { Rectangle().fill(PN.C.rule).frame(height: 1) } }
    }
}
