import Foundation

/// PB-134: the Save and Cancel under the Setup tab of an upcoming call's page (opened from the calendar, Up next or
/// Home). Both end the edit and close the page: Save stores the call and never restores; Cancel puts the saved values
/// back and never stores. The close comes last: the page's "unsaved changes" question runs when it closes, so by then
/// nothing may be pending. A Save whose write failed keeps the page open with the edits on it (review 1).
/// Value in, value out: the caller passes the navigation path and assigns the returned one, so the close is tested here.
public enum SetupPageExit {
    public enum Action { case save, cancel }
    public enum Outcome: Equatable { case closed, saveFailed }

    /// `persist` returns false when the call could not be written. The page is popped only while it is on top.
    public static func run<Route: Equatable>(_ action: Action, path: [Route], page: Route,
                                             persist: () -> Bool, restore: () -> Void) -> (path: [Route], outcome: Outcome) {
        switch action {
        case .save: if !persist() { return (path, .saveFailed) }
        case .cancel: restore()
        }
        return (path.last == page ? Array(path.dropLast()) : path, .closed)
    }
}
