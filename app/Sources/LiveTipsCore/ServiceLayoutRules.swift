import Foundation

/// PB-9 fix round 7 (owner session 04.12): the small rules of the onboarding and service screens that can be checked
/// without drawing them.
public enum ServiceLayoutRules {
    /// The heading of the required parts on the install step and in What to install: "Required · already installing"
    /// only while the install runs, or while nothing failed and a required part is still installing, waiting or being
    /// checked. Once every part is installed, or one failed (the later ones then wait with nothing running), the plain
    /// "Required · can't be removed" (the Settings > Components heading).
    public static func requiredHeadKey(busy: Bool, anyFailed: Bool, anyPending: Bool) -> String {
        busy || (!anyFailed && anyPending) ? "cl.req.head" : "cmp.required"
    }

    /// The folder the shot modes show on the onboarding's folder step: a neutral example, never the folder of the
    /// Mac that renders the shots (that is the demo folder under the render's output, often in a home folder). The
    /// `example` home is the one the anonymization lint allows (tools/check_anonymized.py).
    public static let shotFolder = "/Users/example/Documents/Projects"

    /// The folder line of the folder step: the chosen folder, or the neutral example in the shot modes.
    public static func shownFolder(_ workRoot: String, shot: Bool) -> String {
        shot && !workRoot.isEmpty ? shotFolder : workRoot
    }
}
