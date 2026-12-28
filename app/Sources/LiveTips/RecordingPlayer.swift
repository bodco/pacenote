import AppKit
import AVKit
import LiveTipsCore

/// PB-122-int-H (BUG J): plays a recording (sound or video) inside Pacenote with AVPlayer. Nothing is handed to the
/// default app (Music imported a permanent copy of a decrypted .m4a), so no copy leaves Pacenote's own folders.
/// One window per file; closing it stops the sound and lets the player go.
@MainActor
final class RecordingPlayerWindow: NSObject, NSWindowDelegate {
    private static var windows: [String: RecordingPlayerWindow] = [:]
    private let path: String
    private let window: NSWindow
    private let player: AVPlayer

    static func show(path: String) {
        guard SignInGate.pass("recording player", again: { show(path: path) }) else { return }      // PB-443
        if let w = windows[path] { w.window.makeKeyAndOrderFront(nil); return }
        let w = RecordingPlayerWindow(path: path)
        windows[path] = w
        w.window.center()
        w.window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        w.player.play()
    }

    /// Daybook: a call begins, no recording is heard in it.
    static func pauseAll() { for w in windows.values { w.player.pause() } }

    private init(path: String) {
        self.path = path
        player = AVPlayer(url: URL(fileURLWithPath: path))
        let view = AVPlayerView()
        view.player = player
        view.controlsStyle = .inline
        let video = ["mp4", "mov", "m4v"].contains((path as NSString).pathExtension.lowercased())
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: video ? 720 : 520, height: video ? 440 : 140), styleMask: [.titled, .closable, .resizable, .miniaturizable],
                          backing: .buffered, defer: false)
        window.title = (path as NSString).lastPathComponent
        window.contentView = view
        window.isReleasedWhenClosed = false
        super.init()
        window.delegate = self
    }

    func windowWillClose(_ notification: Notification) {
        player.pause()
        player.replaceCurrentItem(with: nil)
        window.contentView = nil
        Self.windows.removeValue(forKey: path)
    }
}
