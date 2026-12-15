// PB-9 (layouts R6, Volya): the Volya halves of the service window pieces (ServiceLayout.swift) used by the onboarding,
// the sign-in window, What's new and Components. Layout only: the screens keep their state, texts and actions; every
// size is a VM or VH token, every colour a Volya token.

import SwiftUI
import LiveTipsCore

extension ServiceHead {
    /// A caption over a display S title (the dialog size: the windows are fixed), the line under it in ink2.
    var volyaBody: some View {
        VStack(alignment: .leading, spacing: VM.tight) {
            if !meta.isEmpty { VolyaServiceLabel(text: meta) }
            VTitle(text: title, size: .s)
            if !sub.isEmpty { VolyaServiceText(text: sub) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

extension ServiceCard {
    /// A white card with the 2 pt frame; the content keeps its own spacing (VCard would put a gap between every row
    /// and divider, which does not fit the fixed onboarding window).
    var volyaBody: some View { VCard { VStack(alignment: .leading, spacing: 0) { content() } } }
}

extension ServiceProblem {
    /// A white card with the danger border (the notice look of an error, spec 5: VBanner).
    var volyaBody: some View { VolyaProblemCard { content() } }
}

extension ServiceProgress {
    /// The rounded progress bar, inside the page padding.
    var volyaBody: some View {
        VProgress(value: value).padding(.horizontal, VH.page).padding(.top, VM.gap)
    }
}

extension ServiceFieldLabel {
    var volyaBody: some View { VolyaServiceLabel(text: text) }
}

extension ServiceFieldFrame {
    /// The rounded field: the dark field on Dark, the error border when the field has an error.
    func volyaBody<C: View>(_ c: C) -> some View { c.modifier(VolyaFieldFrame(error: error)) }
}

extension ServiceFooter {
    /// A hairline over the buttons.
    var volyaBody: some View { VolyaFooterFrame { content() } }
}

extension ComponentStatePill {
    /// The state as a chip with its word (never colour alone).
    var volyaBody: some View { VChip(text: label, kind: .state(volyaState), small: true) }

    private var volyaState: VChipState {
        switch status {
        case .installed: return .ready
        case .installing: return .info
        case .waiting, .mismatch: return .needs
        case .failed: return .error
        case .checking: return .off
        }
    }
}

extension PermissionStatePill {
    /// The permission state as a chip with its word (never colour alone), as the component states above.
    var volyaBody: some View {
        VChip(text: label, kind: .state(state == .granted ? .ready : state == .denied ? .error : .needs), small: true)
    }
}

/// A label line (spec 3.5: 12 pt semibold, label tracking, ink3).
struct VolyaServiceLabel: View {
    let text: String
    @Environment(\.volya) private var v

    var body: some View {
        Text(text).font(v.t.font(.text, VM.label, .semibold)).tracking(v.t.lblTrack * VM.label).foregroundStyle(v.ink3)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// The line under a title (body size, ink2).
struct VolyaServiceText: View {
    let text: String
    @Environment(\.volya) private var v

    var body: some View {
        Text(text).font(v.t.font(.text, VM.body)).foregroundStyle(v.ink2)
            .lineSpacing(VM.leading(VM.body, VM.lineText))
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// An error card: white, the danger border of the token, the card radius.
struct VolyaProblemCard<Content: View>: View {
    @ViewBuilder var content: () -> Content
    @Environment(\.volya) private var env

    var body: some View {
        let v = env.page
        let shape = RoundedRectangle(cornerRadius: v.t.radiusCard, style: .continuous)
        VStack(alignment: .leading, spacing: VM.tight, content: content)
            .environment(\.volyaInPanel, false)
            .padding(.vertical, VM.rowPadV)
            .padding(.horizontal, VM.cardPadH)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(shape.fill(v.surface))
            .overlay(shape.strokeBorder(v.danger, lineWidth: v.t.border))
    }
}

/// The frame of a field of a service window.
struct VolyaFieldFrame: ViewModifier {
    let error: Bool
    @Environment(\.volya) private var v

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: v.t.radiusField, style: .continuous)
        content
            .font(v.t.font(.text, VM.body))
            .foregroundStyle(v.fieldInk)
            .padding(.horizontal, VM.fieldPadH)
            .frame(minHeight: VM.fieldLight, alignment: .leading)
            .background(shape.fill(v.fieldFill))
            .overlay(shape.strokeBorder(error ? v.fieldDanger : v.edge, lineWidth: v.t.border))
    }
}

/// A hairline over the footer of a service window.
struct VolyaFooterFrame<Content: View>: View {
    @ViewBuilder var content: () -> Content
    @Environment(\.volya) private var v

    var body: some View {
        VStack(alignment: .leading, spacing: VM.gap, content: content)
            .padding(.top, VM.gapCard)
            .frame(maxWidth: .infinity, alignment: .leading)
            .overlay(alignment: .top) { Rectangle().fill(v.rule).frame(height: v.t.hairline) }
    }
}
