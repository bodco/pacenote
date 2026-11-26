import Foundation

/// PB-134: the Save and Cancel under the Setup tab of an upcoming call's page (opened from the calendar, Up next or
/// Home). Both end the edit and close the page: Save stores the call and never restores; Cancel puts the saved values
/// back and never stores. The close comes last: the page's "unsaved changes" question runs when it closes, so by then
/// nothing may be pending.
public enum SetupPageExit {
    public enum Action { case save, cancel }

    public static func run(_ action: Action, persist: () -> Void, restore: () -> Void, leave: () -> Void) {
        switch action {
        case .save: persist()
        case .cancel: restore()
        }
        leave()
    }
}
