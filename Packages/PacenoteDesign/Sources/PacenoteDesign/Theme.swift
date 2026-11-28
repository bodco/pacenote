import AppKit
import SwiftUI

/// One look for every window (2026-10-26, owner: "the same design as the welcome tour"): an icon tile and a
/// title on top, soft rounded cards without borders, one big blue capsule button for the main action.
public enum LT {
    public static let radius: CGFloat = PN.Radius.m
    public static let cardFill = Color.secondary.opacity(0.08)
    public static let tileFill = Color.secondary.opacity(0.12)
}

/// The rounded square with a symbol (or an app's own icon) used by the tour, the window headers and the sidebar.
public struct IconTile: View {
    var symbol: String
    var image: NSImage? = nil
    var size: CGFloat = 64
    var tint: Color = .accentColor
    public init(symbol: String, image: NSImage? = nil, size: CGFloat = 64, tint: Color = .accentColor) {
        self.symbol = symbol; self.image = image; self.size = size; self.tint = tint
    }

    public var body: some View {
        if let image = image {
            Image(nsImage: image).resizable().interpolation(.high).frame(width: size, height: size)
        } else {
            Image(systemName: symbol)
                .font(PN.sys(size * 0.5, .regular))
                .foregroundStyle(tint)
                .frame(width: size, height: size)
                .background(RoundedRectangle(cornerRadius: size * 0.25).fill(LT.tileFill))
        }
    }
}

/// Window header: centered like the tour, or compact (tile on the left) for working windows.
public struct WindowHeader: View {
    var symbol: String
    var title: String
    var subtitle: String = ""
    var image: NSImage? = nil
    var compact = true
    public init(symbol: String, title: String, subtitle: String = "", image: NSImage? = nil, compact: Bool = true) {
        self.symbol = symbol; self.title = title; self.subtitle = subtitle; self.image = image; self.compact = compact
    }

    public var body: some View {
        if compact {
            HStack(alignment: .center, spacing: 14) {
                IconTile(symbol: symbol, image: image, size: 44)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(PN.sys(.title2.weight(.semibold), 17, .semibold))
                    if !subtitle.isEmpty {
                        Text(subtitle).font(PN.sys(.callout, 12)).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                    }
                }
                Spacer(minLength: 0)
            }
        } else {
            VStack(spacing: 14) {
                IconTile(symbol: symbol, image: image)
                Text(title).font(PN.sys(.title.weight(.semibold), 22, .bold)).multilineTextAlignment(.center)
                if !subtitle.isEmpty {
                    Text(subtitle).foregroundStyle(PN.C.text3).multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true).frame(maxWidth: 520)
                }
            }
        }
    }
}

public struct LTCard: ViewModifier {
    var padding: CGFloat = 12
    public init(padding: CGFloat = 12) { self.padding = padding }
    public func body(content: Content) -> some View {
        content.padding(padding).frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: LT.radius).fill(LT.cardFill))
    }
}

extension View {
    public func ltCard(padding: CGFloat = 12) -> some View { modifier(LTCard(padding: padding)) }
}

/// The main action of a window (Pacenote 0.8, F1): the primary style from PacenoteTheme, bound to Return.
/// One per window; everything else is .pnSecondary or .pnTertiary.
public struct LTPrimaryButton: View {
    var title: String
    var symbol: String? = nil
    var minWidth: CGFloat = 0
    var action: () -> Void
    public init(title: String, symbol: String? = nil, minWidth: CGFloat = 0, action: @escaping () -> Void) {
        self.title = title; self.symbol = symbol; self.minWidth = minWidth; self.action = action
    }

    public var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                if let s = symbol { Image(systemName: s) }
                Text(title)
            }
            .frame(minWidth: minWidth)
        }
        .buttonStyle(.pnPrimary)
        .keyboardShortcut(.defaultAction)
    }
}
