import AppKit
import LiveTipsCore
import SwiftUI

// PB-9 (layouts R6): `LT_SHEETSHOTS_ONLY=pb9 LiveTips --render-sheet-shots <outdir>` draws the onboarding steps, the
// sign-in window (choose, email, code, two-factor, an error), What's new and the Components window (installed and an
// install that failed) in every style (Roadbook, Classic, Broadsheet, Volya), Light and Dark, English and Ukrainian, at
// the windows' own sizes (the onboarding and What's new are fixed at 760 x 680, Components at 640 x 640, sign-in is
// 420 wide), for the design pass and the one screenshot QA before the release. Shot code only: no screen changes here.
extension SheetShots {
    nonisolated static var pb9: Bool { ProcessInfo.processInfo.environment["LT_SHEETSHOTS_ONLY"] == "pb9" }

    /// The sign-in steps that are pictured, with what each needs set.
    static let pb9SignIn: [(name: String, step: SignInModel.Step, creating: Bool, error: String?, field: SignInModel.Field?)] = [
        ("choose", .choose, false, nil, nil),
        ("email", .email, false, nil, nil),
        ("create", .email, true, nil, nil),
        ("password-error", .email, false, "auth.err.credentials", .password),
        ("form-error", .email, false, "auth.err.emailFormat", nil),
        ("code", .code, false, nil, nil),
        ("two-factor", .twoFactor, false, nil, nil),
    ]

    /// The demo failure of the failed scenes: one part (Whisper) stopped downloading.
    static func pb9FailOnePart() {
        let m = SetupWindow.model
        m.steps = m.steps.map { var x = $0; if x.id == "whisper" { x.state = .failed; x.detail = "download stopped (network)" }; return x }
    }

    func pb9Scenes(_ style: PNStyle) -> [Scene] {
        let sx = "-" + style.rawValue
        var s: [Scene] = []
        let window = NSSize(width: 760, height: 680)
        for st in OnboardingModel.Step.allCases {
            s.append(Scene(name: "pb9-onb-\(st.rawValue)-\(st)\(sx)", size: window, make: {
                let m = OnboardingModel()
                m.step = st
                return AnyView(OnboardingView(m: m, close: {}))
            }))
        }
        for c in Self.pb9SignIn {
            s.append(Scene(name: "pb9-signin-\(c.name)\(sx)", size: NSSize(width: 420, height: 720), make: { [unowned self] in
                let m = SignInModel()
                m.quiet = true
                m.step = c.step
                m.creating = c.creating
                m.email = "emily@example.com"
                m.codeEmail = "emily@example.com"
                if let e = c.error { m.error = L(e); m.errorField = c.field }
                keep.append(m)
                return AnyView(SignInView(m: m, quit: {}))
            }))
        }
        s.append(Scene(name: "pb9-whatsnew\(sx)", size: window, make: {
            let all = WhatsNew.pending(WhatsNewStore.items, lastSeen: "0.14.0", current: "0.16.0", facts: ["provider:claude", "module:tracker", "os:15"])
            return AnyView(WhatsNewView(items: all, from: "0.14.0") { _ in })
        }))
        s.append(Scene(name: "pb9-components\(sx)", size: NSSize(width: 640, height: 640), make: {
            ShotDemoState.apply()
            return AnyView(SetupView(model: SetupWindow.model))
        }))
        // the error of the Components window and the onboarding footer: one part failed (demo reason)
        s.append(Scene(name: "pb9-components-failed\(sx)", size: NSSize(width: 640, height: 640), make: {
            Self.pb9FailOnePart()
            return AnyView(SetupView(model: SetupWindow.model))
        }))
        // fix round 1: the install step's own error block (ComponentsChecklist > SetupLoader), same failed part
        // fix round 5: each failed scene sets the failure itself (the gate run applies the demo state before every scene)
        s.append(Scene(name: "pb9-onb-install-failed\(sx)", size: window, make: {
            Self.pb9FailOnePart()
            let m = OnboardingModel()
            m.step = .install
            return AnyView(OnboardingView(m: m, close: {}))
        }))
        s.append(Scene(name: "pb9-onb-failed\(sx)", size: window, make: {
            Self.pb9FailOnePart()
            let m = OnboardingModel()
            m.step = .folder
            return AnyView(OnboardingView(m: m, close: {}))
        }))      // the next round's first step puts the demo state back (ShotDemoState.apply)
        return s
    }

    /// The pb9 queue: every style, Light and Dark, English and Ukrainian.
    func pb9Queue() {
        _ = PNFonts.once
        for lang in ["en", "uk"] {
            queue.append { [unowned self] in L10n.set(lang); next(0.3) }
            for style in PNStyle.allCases {
                for t in ["light", "dark"] {
                    queue.append { [unowned self] in
                        theme = t; PNThemeModel.shared.style = style; ShotDemoState.apply()
                        NSApp.appearance = NSAppearance(named: t == "dark" ? .darkAqua : .aqua); next(0.5)
                    }
                    for sc in pb9Scenes(style) {
                        queue.append { [unowned self] in shoot(sc, suffix: "-" + t + (lang == "uk" ? "-uk" : "")) }
                    }
                }
            }
        }
        queue.append { [unowned self] in PNThemeModel.shared.style = PNStyle.buildDefault; ShotDemoState.apply(); next(0.1) }
    }

    /// Fix round 5: the gate's plain run (no `LT_SHEETSHOTS_ONLY`) draws every pb9 scene once, rotated over the four
    /// styles, Light and Dark, English and Ukrainian (ShotRotation), so the design pass gets pictures from every gate.
    func pb9GateQueue() {
        _ = PNFonts.once
        let styles = PNStyle.allCases
        for p in ShotRotation.cover(scenes: pb9Scenes(styles[0]).count, styles: styles.count).prefix(ShotRotation.gateCap) {
            let style = styles[p.style], t = p.dark ? "dark" : "light", lang = p.uk ? "uk" : "en"
            let sc = pb9Scenes(style)[p.scene]
            queue.append { [unowned self] in
                L10n.set(lang); theme = t; PNThemeModel.shared.style = style; ShotDemoState.apply()
                NSApp.appearance = NSAppearance(named: p.dark ? .darkAqua : .aqua); next(0.5)
            }
            queue.append { [unowned self] in shoot(sc, suffix: "-" + t + (p.uk ? "-uk" : "")) }
        }
        queue.append { [unowned self] in PNThemeModel.shared.style = PNStyle.buildDefault; ShotDemoState.apply(); next(0.1) }
    }
}
