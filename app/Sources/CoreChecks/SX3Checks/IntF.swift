import Foundation
import LiveTipsCore

// PB-122 (SX3) integration block, row PB-122-int-F: fixes from the GUI test of 17.12 on Pacenote Dev.
// Failing first (BUG C): on the base the notes, the Notion links and the `.work` files a call wrote after its last
// register never reach the manifest, so a pass never sees them and the call is never wiped. The core checks run the
// real `livetips_m0.sx3.workspace` through the app's bridge.
func sx3CheckIntF() async {
    sx3IntFKnownCalls()
    sx3IntFSources()
    let module = intcRepo.appendingPathComponent("spikes/m0/livetips_m0/sx3/workspace.py").path
    guard FileManager.default.fileExists(atPath: module) else {
        expect(false, "SX3 IntF: spikes/m0/livetips_m0/sx3/workspace.py is not in this tree; the core checks did not run")
        return
    }
    guard let bridge = intcBridge() else {
        expect(false, "SX3 IntF: no candidate Python could import livetips_m0.sx3.workspace; the core checks did not run")
        return
    }
    sx3IntFLateFiles(bridge)
}

/// Which manifest calls a pass registers again: a recorded call's transcript key, never prepared material only, never a
/// call that still records, never a key outside `<projectID>/live/`.
func sx3IntFKnownCalls() {
    let t0 = 1_800_000_000.0
    let call = "orbit/live/2026-12-17-weekly-sync/2026-12-17-1354-weekly-sync.app.md"
    let other = "orbit/live/2026-12-18-review/2026-12-18-0900-review.app.md"
    let prep = "orbit/live/2026-12-19-kickoff/2026-12-19-1000-kickoff.app.md"
    let e: [String: WorkspaceService.Entry] = [
        call: .init(state: "confirmed", call: call, preparedAt: t0),
        "orbit/live/2026-12-17-weekly-sync/.work/2026-12-17-1354-weekly-sync.app.tips.jsonl": .init(state: "pending", call: call, preparedAt: t0),
        other: .init(state: "pending", call: other, preparedAt: t0),
        "orbit/live/2026-12-19-kickoff/prep-2026-12-19-1000-kickoff.sheet.md": .init(state: "downloaded", call: prep, preparedAt: t0),
        "orbit/notes.txt": .init(state: "pending", call: "2026-12-17-1354-weekly-sync", preparedAt: t0),
        "orbit/x.md": .init(state: "pending", call: "../orbit/live/x.md", preparedAt: t0),
    ]
    expect(WorkspaceService.knownCalls(e) == [call, other].sorted(), "SX3 IntF: only recorded calls with a transcript key are registered again (\(WorkspaceService.knownCalls(e)))")
    expect(WorkspaceService.knownCalls(e, active: [other]) == [call], "SX3 IntF: a call still recording is left to its own register")
}

/// BUG C through the core: a call registered at its start, then the notes, the Notion links and four `.work` files
/// written after that register. One sweep registers each of them pending under the call's key; a lock file and a voice
/// print are never registered; a second sweep adds nothing.
func sx3IntFLateFiles(_ bridge: WorkspaceService.Bridge) {
    let fm = FileManager.default
    let support = intcTemp("intf")
    defer { try? fm.removeItem(at: support) }
    let root = WorkspaceService.root(support: support.path)
    let stem = "2026-12-17-1354-weekly-sync"
    let dir = (root as NSString).appendingPathComponent("orbit/live/2026-12-17-weekly-sync")
    func put(_ rel: String) -> String {
        let p = (dir as NSString).appendingPathComponent(rel)
        try? fm.createDirectory(atPath: (p as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        fm.createFile(atPath: p, contents: Data("Mike and Emily, \((p as NSString).lastPathComponent)\n".utf8))
        return p
    }
    let md = put(stem + ".app.md"), tips = put(".work/" + stem + ".app.tips.jsonl")
    let key = WorkspaceService.callKey(transcript: md, root: root) ?? ""
    let first = WorkspaceService.register(files: WorkspaceService.callFiles(transcript: md), call: key, root: root, bridge: bridge)
    expect(first.error == nil && Set(first.added) == Set([md, tips].compactMap { WorkspaceService.relative($0, root: root) }),
           "SX3 IntF: the call's first register (\(first.error ?? ""))")
    let late = [put(stem + ".app.notes.md"), put(".work/" + stem + ".app.clean.md"), put(".work/" + stem + ".app.decision-register.json"),
                put(".work/" + stem + ".app.notion.json"), put(".work/" + stem + ".app.outlang.json"), put(".work/" + stem + ".app.prompts.json")]
    let never = [put(".work/" + stem + ".app.prompts.json.lock"), put(".work/" + stem + ".app.voices.json")]
    let r = WorkspaceService.registerKnownCalls(root: root, bridge: bridge)
    let lateRel = Set(late.compactMap { WorkspaceService.relative($0, root: root) })
    expect(r.error == nil && Set(r.added) == lateRel, "SX3 IntF: every file written after the register is registered (\(r.added.map { ($0 as NSString).lastPathComponent }))")
    expect(lateRel.allSatisfy { r.entries[$0]?.state == "pending" && r.entries[$0]?.call == key },
           "SX3 IntF: the late files wait under the call's key")
    expect(never.compactMap { WorkspaceService.relative($0, root: root) }.allSatisfy { r.entries[$0] == nil },
           "SX3 IntF: a lock file and a voice print are never registered")
    let again = WorkspaceService.registerKnownCalls(root: root, bridge: bridge)
    expect(again.error == nil && again.added.isEmpty && again.entries.count == r.entries.count, "SX3 IntF: a second sweep adds nothing")
    let missing = WorkspaceService.registerKnownCalls(root: (support.path as NSString).appendingPathComponent("none"), bridge: bridge)
    expect(missing.error == nil && missing.entries.isEmpty, "SX3 IntF: no workspace, nothing to register")
}

/// The pass registers the known calls before the refresh, off the main thread, and skips the pass when that fails.
func sx3IntFSources() {
    let engine = (try? String(contentsOf: intcRepo.appendingPathComponent("app/Sources/LiveTips/CallEngine.swift"), encoding: .utf8)) ?? ""
    let sweep = engine.range(of: "WorkspaceService.registerKnownCalls(root: root, bridge: bridge, active: active)")
    let refresh = engine.range(of: "WorkspaceService.refresh(root: root, bridge: bridge)")
    expect(sweep != nil && refresh != nil && sweep!.lowerBound < refresh!.lowerBound,
           "SX3 IntF: the upload pass registers every known call's new files before it refreshes and uploads")
    expect(engine.contains("Self.workspaceQueue.async { k.resume(returning: WorkspaceService.registerKnownCalls(")
           && engine.contains("if swept.error == nil {"), "SX3 IntF: the sweep runs on the workspace queue and a failed one skips the pass")
}
