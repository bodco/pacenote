import AppKit

/// PB-189: a different Pacenote account signs in on a Mac that holds another account's keys. The default is Start clean.
@MainActor
enum KeyScopePrompt {
    /// true: "Use them" (copy the other account's keys); false: "Start clean" (the first, default button).
    static func useOtherKeys() -> Bool {
        let a = NSAlert()
        a.messageText = L("keys.other.title")
        a.informativeText = L("keys.other.text")
        a.addButton(withTitle: L("keys.other.clean"))      // first button = default
        a.addButton(withTitle: L("keys.other.use"))
        return a.runModal() == .alertSecondButtonReturn
    }
}
