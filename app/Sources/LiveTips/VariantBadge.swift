import SwiftUI
import LiveTipsCore

/// PB-278 (owner 15.12): the Dev build shows a small label next to the mark on Home, so it is never mixed up with
/// Prod. The text comes from the variant file ("badge"); empty (Prod) draws nothing at all, so Prod's Home is the
/// same as before. Never a bundle id check.
enum VariantBadgeText {
    /// The appshots draw both variants in one run: nil = this build's own variant, "" = no label.
    nonisolated(unsafe) static var shotOverride: String?
    static var text: String { (shotOverride ?? BuildVariant.current.badge).trimmingCharacters(in: .whitespaces) }
}

/// A small capsule in system colors (readable in light and dark), set to the height of Home's mark.
struct VariantBadge: View {
    let text: String
    var body: some View {
        Text(text)
            .font(.system(size: 11, weight: .semibold, design: .rounded))
            .tracking(0.4)
            .foregroundStyle(Color.primary)
            .padding(.horizontal, 8)
            .padding(.vertical, 2)
            .background(Capsule().fill(Color.accentColor.opacity(0.18)))
            .overlay(Capsule().strokeBorder(Color.primary.opacity(0.35), lineWidth: 1))
            .fixedSize()
            .accessibilityLabel(L("home.badge.a11y", ["badge": text]))
    }
}
