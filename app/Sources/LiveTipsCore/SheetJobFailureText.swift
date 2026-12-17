import Foundation

// PB-122-int-I: the Get ready window follows two runners. The server step of an M2 or M3 project (retrieve and download, in
// `PrepRunner`) runs before the build (`SheetRunner`). When that step ends without a build (offline, signed out, Stop), the
// window used to stay at "0% Starting": it showed the build runner only. It now ends with the step's own reason.
public enum SheetJobFailureText {
    /// The line the job fails with: the step's short failure, else its result text; nil when neither says anything.
    public static func line(failure: String?, result: String) -> String? {
        if let f = failure, !f.isEmpty { return f }
        return result.isEmpty ? nil : result
    }
}
