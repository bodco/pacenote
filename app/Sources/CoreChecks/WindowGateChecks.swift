import Foundation
import LiveTipsCore

/// PB-443: one gate for every window with calls, tasks, search, projects, people, preparations or settings. Signed out
/// (or with a required two-factor setup) it leads to the sign-in window; while the Keychain is still read it waits; a
/// live call goes through. A window asked for while it waits opens once the session is known, a file dropped on the
/// Dock waits through the sign-in too; everything else asked signed out is dropped.
func windowGatePB443() {
    typealias G = WindowGate
    func d(_ known: Bool, _ signedIn: Bool, _ twoFactor: Bool = false, live: Bool = false) -> G.Decision {
        G.decide(sessionKnown: known, signedIn: signedIn, twoFactorSetup: twoFactor, callLive: live)
    }
    expect(d(true, true) == .open, "PB-443: signed in, the window opens")
    expect(d(true, false) == .signIn, "PB-443: signed out, the sign-in window instead")
    expect(d(true, true, true) == .signIn, "PB-443: a required two-factor setup holds every window like the sign-in")
    expect(d(false, false) == .wait && d(false, true) == .wait, "PB-443: nothing opens before the Keychain answers")
    expect(d(true, false, live: true) == .open && d(true, true, true, live: true) == .open && d(false, false, live: true) == .open,
           "PB-443: a live call is never cut, its windows work signed out")

    // the asked window, kept while the gate waits
    expect(G.pending(.open, keepThroughSignIn: false, age: 5) == .run, "PB-443: the session is known: the asked window opens once")
    expect(G.pending(.wait, keepThroughSignIn: false, age: 5) == .hold, "PB-443: still reading the Keychain: it waits")
    expect(G.pending(.signIn, keepThroughSignIn: false, age: 5) == .drop, "PB-443: signed out: a menu request is not kept for later")
    expect(G.pending(.signIn, keepThroughSignIn: true, age: 5) == .hold, "PB-443: a dropped file waits for the sign-in")
    expect(G.pending(.open, keepThroughSignIn: true, age: 5) == .run, "PB-443: after the sign-in the file opens once")
    expect(G.pending(.open, keepThroughSignIn: true, age: G.keepFor + 1) == .drop
           && G.pending(.wait, keepThroughSignIn: false, age: G.keepFor + 1) == .drop,
           "PB-443: a request older than the links' 3 minutes is dropped")
    expect(G.keepFor == 180, "PB-443: the same 3 minutes as a waiting pacenote:// link")
}
