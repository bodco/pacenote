import AppKit
import SwiftUI
import LiveTipsCore

/// The app's part of the brand: the menu bar icon and the app icon. The geometry, the colours, Route P (PacenoteSymbol)
/// and the wordmark are in the PacenoteDesign package (Packages/PacenoteDesign, Brand.swift there; PB-144).
extension Brand {
    /// The states of the menu bar icon (board MI-MenuIcon r15). The menu bar belongs to macOS, so the icon is the same in
    /// Classic, Roadbook and Broadsheet: the 18 pt drawing, no plate, system red, blue and orange, no clock beside it.
    enum MenuIconState {
        case idle         // open dot, a template (macOS tints it)
        case waiting      // armed, not recording yet: the dot filled in the colour of the bar text (a template)
        case recording    // the dot turns red and filled; no tint, no blinking
        case update       // a blue dot at the top right; never while recording
        case nearLimit    // the whole icon orange: the call's soft limit, 90% of the month, or a provider alert
    }

    /// Redesign block 2: the menu bar image for a state. A template (macOS tints it for a light or a dark bar) when it
    /// uses no colour; the others draw their line in the bar's own text colour (light or dark bar).
    static func menuBarImage(_ state: MenuIconState, notice: NoticeLevel? = nil) -> NSImage {
        let img = NSImage(size: NSSize(width: 18, height: 18), flipped: true) { _ in
            guard let ctx = NSGraphicsContext.current?.cgContext else { return false }
            let m = NSAppearance.currentDrawing().bestMatch(from: [.aqua, .darkAqua, .vibrantLight, .vibrantDark])
            let dark = m == .darkAqua || m == .vibrantDark
            let text = dark ? NSColor.white : NSColor.black
            let orange = NSColor(srgbRed: 1, green: 0x95 / 255, blue: 0, alpha: 1)      // system orange of the board
            let line: NSColor = state == .nearLimit ? orange : text
            ctx.setStrokeColor(line.cgColor)
            ctx.setLineCap(.round)
            ctx.setLineJoin(.round)
            ctx.setLineWidth(2)
            ctx.addPath(SVGPath.cgPath(barIdleD))
            ctx.strokePath()
            switch state {
            case .recording:
                let r: CGFloat = 2.3
                ctx.setFillColor(NSColor(srgbRed: 1, green: 0x3B / 255, blue: 0x30 / 255, alpha: 1).cgColor)   // PN.C.rec
                ctx.fillEllipse(in: CGRect(x: 6 - r, y: 15 - r, width: 2 * r, height: 2 * r))
            case .waiting:
                let r: CGFloat = 2.3
                ctx.setFillColor(line.cgColor)
                ctx.fillEllipse(in: CGRect(x: 6 - r, y: 15 - r, width: 2 * r, height: 2 * r))
            case .idle, .update, .nearLimit:
                let r: CGFloat = 1.75
                ctx.setLineWidth(1.4)
                ctx.strokeEllipse(in: CGRect(x: 6 - r, y: 15 - r, width: 2 * r, height: 2 * r))
            }
            // 0.26.0: a notice waits in the panel: a dot at the top right (over the update dot), red for an error,
            // orange for a warning, the bar's text colour for info.
            if let nl = notice {
                let r: CGFloat = 2.6
                let c: NSColor = nl == .error ? NSColor(srgbRed: 1, green: 0x3B / 255, blue: 0x30 / 255, alpha: 1) : nl == .warning ? orange : text
                ctx.setFillColor(c.cgColor)
                ctx.fillEllipse(in: CGRect(x: 15 - r, y: 3 - r, width: 2 * r, height: 2 * r))
            } else if state == .update {
                let r: CGFloat = 2.6
                ctx.setFillColor(NSColor(srgbRed: 0x0A / 255, green: 0x6C / 255, blue: 1, alpha: 1).cgColor)   // the Classic blue
                ctx.fillEllipse(in: CGRect(x: 15 - r, y: 3 - r, width: 2 * r, height: 2 * r))
            }
            return true
        }
        img.isTemplate = (state == .idle || state == .waiting) && (notice == nil || notice == .info)
        switch state {
        case .idle: img.accessibilityDescription = "Pacenote"
        case .waiting: img.accessibilityDescription = "Pacenote, waiting for the call"
        case .recording: img.accessibilityDescription = "Pacenote, recording"
        case .update: img.accessibilityDescription = "Pacenote, update available"
        case .nearLimit: img.accessibilityDescription = "Pacenote, near a spending limit"
        }
        if notice != nil { img.accessibilityDescription = (img.accessibilityDescription ?? "Pacenote") + ", " + L("notice.waiting") }
        return img
    }

    /// The older call (recording or an update dot), kept for the onboarding screen and the screenshot mode.
    /// 2026-11-05 (owner): while recording the P stays the same and only its small dot turns red and filled.
    /// 0.16.0 (D3): `update` adds a small blue dot at the top right when a new version is there (not while recording).
    static func menuBarImage(recording: Bool, update: Bool = false) -> NSImage {
        menuBarImage(recording ? .recording : update ? .update : .idle)
    }

    /// The app icon (from AppIcon.icns in the bundle; the generic icon when run outside the bundle).
    @MainActor static var appIcon: NSImage { NSApp.applicationIconImage ?? NSImage() }
}
