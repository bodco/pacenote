import Foundation

// PB-122-int-H (BUG J, privacy): a call's recording is played inside Pacenote, never handed to the Mac's default app.
// On the GUI test Music was the default for .m4a and imported a permanent copy of the decrypted recording into
// ~/Music/Music/Media.localized/, outside every Pacenote folder. A project on the Pacenote server must not leave a copy
// anywhere Pacenote does not manage. The app plays the file with AVPlayer (RecordingPlayer.swift); these are the rules
// the views follow, kept here so CoreChecks can pin them.

public enum RecordingPlayback {
    /// The extensions Pacenote plays itself (sound and video recordings, and a colleague's opened recording).
    public static let mediaExtensions: Set<String> = ["m4a", "mp3", "wav", "aac", "caf", "aiff", "mp4", "mov", "m4v"]

    public static func isMedia(_ path: String) -> Bool {
        mediaExtensions.contains((path as NSString).pathExtension.lowercased())
    }

    /// The first part of the recording that is on disk (the parts are in call order); nil when none is.
    public static func firstPlayable(_ paths: [String], exists: (String) -> Bool) -> String? {
        paths.first { exists($0) }
    }

    /// The recording is never opened by the default app: always in Pacenote's own player.
    public static let usesDefaultApp = false

    /// "Show in Finder" names a file: shown only when there is one. In a project on the server the files are wiped
    /// after the upload, so the link goes away with them instead of selecting nothing.
    public static func showsFinder(onServer: Bool, onDisk: Bool) -> Bool { !onServer || onDisk }
}
