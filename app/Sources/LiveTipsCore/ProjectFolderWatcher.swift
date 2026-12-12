import CoreServices
import Foundation

// PB-122 app-T8 (SX3, spec 1A.4 and 4.6): FSEvents on a project folder in M3. It covers the copy files (a Pacenote file
// changed, deleted, renamed or made writable outside Pacenote) and the person's own files (new or changed ones are
// uploaded) in one stream; the engine pass decides which is which. The watcher only says "look again".
//
// No loop: a pass writes into the folder itself (a restore moves a file in and makes it read-only, an unchanged copy
// file is made read-only again). Events in the engine's reserved `.sx3-tmp` folder are ignored, and an event that is
// only a permission or metadata change on a file that is read-only now is ignored too: that is the engine's own
// chmod. A restore's move-in does count, so it causes at most one follow-up pass (M3CopyService runs a trigger that
// arrives during a pass once more, never in parallel), and that pass changes nothing more.
public final class ProjectFolderWatcher: @unchecked Sendable {
    public let root: String
    private let latency: Double
    private let queue: DispatchQueue
    private let onChange: ([String]) -> Void
    private let lock = NSLock()
    private var stream: FSEventStreamRef?

    static let contentFlags = UInt32(kFSEventStreamEventFlagItemCreated | kFSEventStreamEventFlagItemRemoved
                                     | kFSEventStreamEventFlagItemRenamed | kFSEventStreamEventFlagItemModified)
    static let metaFlags = UInt32(kFSEventStreamEventFlagItemInodeMetaMod | kFSEventStreamEventFlagItemChangeOwner
                                  | kFSEventStreamEventFlagItemXattrMod | kFSEventStreamEventFlagItemFinderInfoMod)
    /// The stream lost events or the folder itself moved: look at everything again.
    static let rescanFlags = UInt32(kFSEventStreamEventFlagMustScanSubDirs | kFSEventStreamEventFlagUserDropped
                                    | kFSEventStreamEventFlagKernelDropped | kFSEventStreamEventFlagRootChanged)

    /// `latency`: seconds FSEvents gathers events before one callback (the debounce).
    public init(root: String, latency: Double = 2, queue: DispatchQueue = DispatchQueue(label: "pacenote.sx3.folder-watcher"),
                onChange: @escaping ([String]) -> Void) {
        self.root = root; self.latency = latency; self.queue = queue; self.onChange = onChange
    }

    deinit { stop() }

    /// The real path (FSEvents reports `/private/var/...` for `/var/...`). `resolvingSymlinksInPath` strips `/private`,
    /// so realpath(3) is used.
    public static func canonical(_ path: String) -> String {
        guard let p = realpath(path, nil) else { return (path as NSString).standardizingPath }
        defer { free(p) }
        return String(cString: p)
    }

    /// The path of `path` inside `root`, or nil when it is outside (or the root itself).
    public static func rel(_ path: String, root: String) -> String? {
        for r in Set([root, canonical(root)]) {
            let base = r.hasSuffix("/") ? String(r.dropLast()) : r
            guard !base.isEmpty, path.count > base.count + 1, path.hasPrefix(base + "/") else { continue }
            return String(path.dropFirst(base.count + 1))
        }
        return nil
    }

    /// Whether one event asks for a pass. `readOnlyNow` reads the file's permissions as they are now.
    public static func relevant(path: String, flags: UInt32, root: String,
                                readOnlyNow: (String) -> Bool = M3Copy.isReadOnly) -> Bool {
        if flags & rescanFlags != 0 { return true }
        guard let rel = rel(path, root: root) else { return false }
        if rel.split(separator: "/").first.map(String.init) == M3Copy.tmpDir { return false }
        if flags & contentFlags != 0 { return true }
        if flags & metaFlags != 0 { return !readOnlyNow(path) }     // made writable again: yes; the engine's chmod: no
        return false
    }

    /// The paths of a batch that ask for a pass.
    public static func relevantPaths(_ paths: [String], flags: [UInt32], root: String,
                                     readOnlyNow: (String) -> Bool = M3Copy.isReadOnly) -> [String] {
        zip(paths, flags).filter { relevant(path: $0.0, flags: $0.1, root: root, readOnlyNow: readOnlyNow) }.map(\.0)
    }

    public var running: Bool { lock.withLock { stream != nil } }

    @discardableResult
    public func start() -> Bool {
        lock.lock(); defer { lock.unlock() }
        guard stream == nil else { return true }
        var isDir: ObjCBool = false
        guard FileManager.default.fileExists(atPath: root, isDirectory: &isDir), isDir.boolValue else { return false }
        // The stream holds a retained box with a weak reference, not the watcher itself: a callback still in flight
        // while the watcher is freed finds nil and does nothing, and the watcher's lifetime stays its owner's.
        let box = WatcherBox(self)
        var ctx = FSEventStreamContext(version: 0, info: Unmanaged.passUnretained(box).toOpaque(),
                                       retain: { info in
                                           guard let info else { return nil }
                                           _ = Unmanaged<WatcherBox>.fromOpaque(info).retain()
                                           return info
                                       },
                                       release: { info in
                                           guard let info else { return }
                                           Unmanaged<WatcherBox>.fromOpaque(info).release()
                                       },
                                       copyDescription: nil)
        let cb: FSEventStreamCallback = { _, info, n, pathsPtr, flagsPtr, _ in
            guard let info, let me = Unmanaged<WatcherBox>.fromOpaque(info).takeUnretainedValue().watcher else { return }
            let arr = unsafeBitCast(pathsPtr, to: NSArray.self) as? [String] ?? []
            let flags = (0..<n).map { flagsPtr[$0] }
            me.received(Array(arr.prefix(n)), flags)
        }
        let createFlags = UInt32(kFSEventStreamCreateFlagUseCFTypes | kFSEventStreamCreateFlagFileEvents)
        guard let s = FSEventStreamCreate(nil, cb, &ctx, [Self.canonical(root)] as CFArray,
                                          FSEventStreamEventId(kFSEventStreamEventIdSinceNow), latency, createFlags) else { return false }
        FSEventStreamSetDispatchQueue(s, queue)
        guard FSEventStreamStart(s) else { FSEventStreamInvalidate(s); FSEventStreamRelease(s); return false }
        stream = s
        return true
    }

    public func stop() {
        lock.lock()
        let s = stream; stream = nil
        lock.unlock()
        guard let s else { return }
        FSEventStreamStop(s); FSEventStreamInvalidate(s); FSEventStreamRelease(s)
    }

    fileprivate func received(_ paths: [String], _ flags: [UInt32]) {
        guard running else { return }
        let hits = Self.relevantPaths(paths, flags: flags, root: root)
        if !hits.isEmpty { onChange(hits) }
    }
}

/// The FSEvents context object: retained by the stream, released by it, and only weakly pointing at the watcher.
private final class WatcherBox: @unchecked Sendable {
    weak var watcher: ProjectFolderWatcher?
    init(_ watcher: ProjectFolderWatcher) { self.watcher = watcher }
}
