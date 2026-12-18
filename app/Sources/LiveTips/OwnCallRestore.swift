import Foundation
import LiveTipsCore

/// PB-122-int-H (BUG L): brings back the text files of the person's own call of a project on the Pacenote server (the
/// transcript, the notes, the service files; never the recording) so a tool that reads the call can run after the wipe.
/// The files are `downloaded` copies of a RemoteOpen session (see RemoteOpen.swift, BUG K): never uploaded, wiped when the
/// caller closes the session. Returns the session to close, or nil when the call is not one of a project on the server,
/// the server is down, signed out, or has nothing of the call.
@MainActor
enum OwnCallRestore {
    static func restoreText(file: String) async -> String? {
        guard let env = RemoteOpen.appEnv(), let rel = WorkspaceService.relative(file, root: env.root),
              let folder = rel.split(separator: "/").first.map(String.init),
              let p = ProjectRegistryStore.shared.registry.projects.first(where: { $0.storageMode.onServer && WorkspaceService.projectID($0) == folder })
        else { return nil }
        let prefixes = RemoteOpen.ownPrefixes(transcript: file, projectDir: (env.root as NSString).appendingPathComponent(folder))
        guard let sid = try? await SX3Service.shared.serverProjectID(for: p), !sid.isEmpty else { return nil }
        let session = RemoteOpen.newSession()
        RemoteOpen.activate(session)
        let target = RemoteOpen.Target.own(projectID: sid, folder: folder, prefixes: prefixes)
        guard case .items(let items) = await RemoteOpen.list(target, env: env) else { RemoteOpen.close(session: session, env: env); return nil }
        let text = RemoteOpen.picks(items, target: target).filter { $0.item.kind != "recording" }
        if !text.isEmpty, case .opened(let o) = await RemoteOpen.open(session: session, target: target, picks: text, env: env), !o.files.isEmpty {
            return session
        }
        RemoteOpen.close(session: session, env: env)
        return nil
    }

    static func close(_ session: String) {
        guard let env = RemoteOpen.appEnv() else { return }
        RemoteOpen.close(session: session, env: env)
    }
}
