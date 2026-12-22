import Foundation

/// PB-313: what the file panel of a web page (an `<input type=file>`) offers. The console and the browser are WKWebViews, and a
/// WKWebView shows no panel unless its UI delegate answers `runOpenPanelWith`. This is the pure part: the page's request in,
/// the NSOpenPanel flags and the answer to the page out. The panel itself is in ConsoleTab.swift and PacenoteBrowser.swift.
public struct FilePanelOptions: Equatable, Sendable {
    public let allowsMultipleSelection: Bool
    public let canChooseDirectories: Bool
    public let canChooseFiles: Bool

    /// A page that does not allow several files gets one; a folder is offered only when the page asks for one (webkitdirectory).
    public init(allowsMultiple: Bool, allowsDirectories: Bool) {
        allowsMultipleSelection = allowsMultiple
        canChooseDirectories = allowsDirectories
        canChooseFiles = true
    }

    /// What the page gets back: Cancel (or no choice) is nil, so the input stays as it was; one file without multiple.
    public static func answer(urls: [URL], accepted: Bool, allowsMultiple: Bool) -> [URL]? {
        guard accepted, !urls.isEmpty else { return nil }
        return allowsMultiple ? urls : [urls[0]]
    }
}
