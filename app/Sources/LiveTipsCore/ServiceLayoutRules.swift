import Foundation

/// PB-9 fix round 7 (owner session 04.12): the small rules of the onboarding and service screens that can be checked
/// without drawing them.
public enum ServiceLayoutRules {
    /// The heading of the required parts on the install step and in What to install. While anything is still ahead
    /// (the install runs, a part is installing, waiting or being checked, or one failed and Retry will fetch it) the
    /// PB-207 heading with the download size and the usual minutes (`cl.req.head2`). Once every part is installed, the
    /// plain "Required · can't be removed" (the Settings > Components heading): no size or time left to promise.
    /// Merge with main (15.12): `cl.req.head2` replaced "Required · already installing", so no heading claims an
    /// install that is not running.
    public static func requiredHeadKey(busy: Bool, anyFailed: Bool, anyPending: Bool) -> String {
        busy || anyFailed || anyPending ? "cl.req.head2" : "cmp.required"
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
