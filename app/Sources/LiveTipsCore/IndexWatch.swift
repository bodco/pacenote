import Foundation

/// PB-195: which changes under a project's `live/` folder queue a reindex. The index takes the call transcripts and the
/// summaries (`.md` files at the top of a call folder); recorder/src/semantic.py skip_file leaves out `.named.md`,
/// `.clean.md` and everything in hidden folders (`.work`). A finished call used to be ignored here, so the next search
/// did not find it until some other file of the project changed.
public enum IndexWatch {
    /// True when the path is inside a `live/` folder of a project.
    public static func isLive(_ path: String) -> Bool { path.contains("/live/") }

    /// True for a file in `live/` that the indexer reads (a transcript, a summary, a brief); false for tips, state,
    /// recordings and the other files of a call. Hidden folders are dropped by the caller's folder rules.
    public static func liveIndexed(_ path: String) -> Bool {
        let name = (path as NSString).lastPathComponent
        return isLive(path) && name.hasSuffix(".md") && !name.hasPrefix(".") && !name.hasSuffix(".named.md") && !name.hasSuffix(".clean.md")
    }
}
