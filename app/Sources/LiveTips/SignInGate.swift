import AppKit
import LiveTipsCore

/// PB-443: the one sign-in gate in the windows themselves. Every window that shows calls, tasks, search, projects,
/// people, preparations or settings calls `pass` first, before anything is built, so whatever asked for it (a menu, a
/// button, a link, a shortcut, a notification, a Dock drop, Try it) gets the same answer:
/// - signed in, or a live call: the window opens (and is remembered for the sign-out);
/// - the Keychain is still read: nothing opens; the asked window opens once the session is known;
/// - signed out or a required two-factor setup: the sign-in window instead. A file dropped on the Dock waits through
///   the sign-in and opens once (`keep`), a menu request does not.
/// Sign out and a session the server ended close every window that went through the gate (`closeAll`).
/// The screenshot modes and the demo prompter have no AppDelegate: the gate is open there.
/// Memory only: no file is read here (PB-164 call graph).
@MainActor
enum SignInGate {
    /// The windows that opened through the gate (weak: a released window leaves by itself).
    private static let opened = NSHashTable<NSWindow>.weakObjects()
    private struct Request { let name: String; let at: Date; let keep: Bool; let again: () -> Void }
    private static var pending: Request?

    static var decision: WindowGate.Decision {
        guard let app = NSApp.delegate as? AppDelegate else { return .open }
        let a = PacenoteAccount.shared
        return WindowGate.decide(sessionKnown: a.sessionKnown, signedIn: a.signedIn, twoFactorSetup: a.twoFactorGate,
                                 callLive: app.callIsLive)
    }
    static var isOpen: Bool { decision == .open }

    /// True: open the window now. False: nothing opens (the sign-in window does, or the request waits for the session).
    /// `again` reopens the same window; it runs once when the gate opens.
    @discardableResult
    static func pass(_ name: String, keep: Bool = false, again: (() -> Void)? = nil) -> Bool {
        switch decision {
        case .open:
            // the windows this request makes are built in this turn of the main loop: remember them for the sign-out
            let before = Set(NSApp.windows.map { ObjectIdentifier($0) })
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    for w in NSApp.windows where !before.contains(ObjectIdentifier(w)) && w !== SignInWindow.window { opened.add(w) }
                }
            }
            return true
        case .wait:
            // a kept request (a file dropped on the Dock) is not replaced by a later one that would not wait
            if let again, keep || pending?.keep != true { pending = Request(name: name, at: Date(), keep: keep, again: again) }
            AppLog.app("window gate: \(name) waits for the session")
            return false
        case .signIn:
            if keep, let again { pending = Request(name: name, at: Date(), keep: true, again: again) }
            AppLog.app("window gate: \(name) asks for sign-in")
            SignInWindow.show()
            return false
        }
    }

    /// The gate answered again (the session is known, signed in or out): the waiting window opens once, keeps waiting
    /// or is dropped. AppDelegate.routeSignIn calls it on every session change.
    static func settle() {
        guard let p = pending else { return }
        switch WindowGate.pending(decision, keepThroughSignIn: p.keep, age: Date().timeIntervalSince(p.at)) {
        case .hold: return
        case .drop:
            pending = nil
            AppLog.app("window gate: \(p.name) dropped")
        case .run:
            pending = nil
            AppLog.app("window gate: \(p.name) opens after the session is known")
            p.again()
        }
    }

    /// Sign out, or a session the server ended: every window that went through the gate closes, the way its close
    /// button closes it (what a window keeps on close, it keeps here too), and Home starts at Home after the next
    /// sign-in. The menu bar panel closes too. Nothing comes back: every way in asks the gate again.
    /// The open question goes first, as Cancel (Unsaved saves on Cancel): a closing window would otherwise move it to
    /// the menu bar panel. routeSignIn calls this only when the gate is closed, so a live call's questions stay.
    static func closeAll() {
        AskCenter.shared.cancel()
        if let p = pending, !p.keep { pending = nil }
        HomeNav.shared.path = []
        HomeNav.shared.followUp = nil
        (NSApp.delegate as? AppDelegate)?.panel?.close()
        // a hidden app (Command-H) reports its windows as not visible: they would come back with the sign-in window
        if NSApp.isHidden { NSApp.unhide(nil) }
        for w in opened.allObjects where w !== SignInWindow.window && (w.isVisible || w.isMiniaturized) {
            if let s = w.attachedSheet { w.endSheet(s) }
            w.close()
        }
    }
}
