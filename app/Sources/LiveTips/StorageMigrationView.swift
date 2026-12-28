import AppKit
import LiveTipsCore
import SwiftUI

// PB-122 app-T7 (SX3, spec 8.2 and 4.6): the migration screen of one project (dry run, the confirmation text, progress
// and the pause states) and the one delete confirmation after the flip, plus their appshots. The logic and every text
// key are in LiveTipsCore/CloudFolder.swift (`StorageMigrationScreen`, checked by CoreChecks). The view does no file
// work: the folder verdict (`CloudFolder.live`) and the counts come in with the model, computed off the main thread by
// the caller. The switch window (StorageSwitchWindow.swift, PB-122-int-S) mounts it with the worker's dry run and events.
// Buttons hand the choice to the callbacks; nothing here starts, deletes or moves anything.

struct StorageMigrationView: View {
    let screen: StorageMigrationScreen
    /// A line under the progress (done, failed, finishing on the server), already localized; nil = none.
    var note: String? = nil
    /// PB-438: "Files that stay on this computer: N" once the move ended, already localized; nil = none.
    var keptHere: String? = nil
    var onStart: () -> Void = {}
    var onResume: () -> Void = {}
    var onClose: () -> Void = {}

    private func T(_ t: MigrationText) -> String { L(t.key, t.args) }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(T(screen.title)).font(PN.sys(15, .semibold))
            Text(screen.project).font(PN.sys(13, .medium)).foregroundStyle(PN.C.text3)
            if screen.phase == .dryRun {
                Text(T(screen.subtitle)).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
            if let d = screen.doneLine {
                // PB-438: the ended move shows a check and the count, not the lines of the dry run
                HStack(alignment: .top, spacing: 8) {
                    Image(systemName: "checkmark.circle.fill").frame(width: 18).foregroundStyle(PN.C.accent)
                    Text(T(d)).font(PN.sys(13, .medium)).fixedSize(horizontal: false, vertical: true)
                }
                if let keptHere {
                    Text(keptHere).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
                }
                if let note, note != T(d) {
                    Text(note).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
                }
            } else {
                beforeTheEnd
            }
            Spacer(minLength: 0)
            HStack {
                // before the move Cancel; once it runs the window only closes (the move goes on)
                Button(L(screen.phase == .dryRun ? "common.cancel" : "common.close")) { onClose() }.buttonStyle(.pnTertiary).keyboardShortcut(.cancelAction)
                Spacer()
                if screen.canResume {
                    Button(L("storage.migrate.resume")) { onResume() }.buttonStyle(.pnSecondary)
                }
                if screen.phase == .dryRun {
                    Button(L("storage.migrate.start")) { onStart() }.buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction)
                        .disabled(!screen.canStart)
                }
            }
        }
        .padding(20).frame(width: 520, height: 470)
    }

    /// The dry run's lines, the progress and the note: everything until the move ended.
    @ViewBuilder private var beforeTheEnd: some View {
        line(screen.summary, icon: "shippingbox")
        if let e = screen.excluded {
            line(e, icon: "minus.circle")
            ForEach(Array(screen.dryRun.excluded.enumerated()), id: \.offset) { _, r in
                Text("\(r.rule)  \(r.files) (\(StorageMigrationScreen.size(r.bytes)))")
                    .font(PN.Font.caption.monospaced()).foregroundStyle(PN.C.text3).padding(.leading, 26)
            }
        }
        if let r = screen.removeAfter { line(r, icon: "trash") }
        if let c = screen.cloudNotice { line(c, icon: "icloud") }
        if !screen.dryRun.syncedFolders.isEmpty {
            ForEach(screen.dryRun.syncedFolders, id: \.self) { f in
                Text(f).font(PN.Font.caption.monospaced()).foregroundStyle(PN.C.text3).padding(.leading, 26)
            }
        }
        if let c = screen.callsFirst { line(c, icon: "phone.arrow.up.right") }   // PB-438: the calls go to the server first
        if let c = screen.confirmation, screen.phase == .dryRun {
            Text(T(c)).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
                .padding(10).background(RoundedRectangle(cornerRadius: 8).fill(PN.C.accent.opacity(0.08)))
        }
        progress
        if let note {
            Text(note).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder private var progress: some View {
        if let p = screen.progress {
            VStack(alignment: .leading, spacing: 6) {
                ProgressView(value: screen.fraction).progressViewStyle(.linear)
                HStack(spacing: 6) {
                    if case .paused = screen.phase { Image(systemName: "pause.circle").foregroundStyle(PN.C.text3) }
                    Text(T(p)).font(PN.Font.caption)
                }
                if let moved = screen.pausedProgress {
                    Text(T(moved)).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                }
            }
        }
    }

    private func line(_ t: MigrationText, icon: String) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: icon).frame(width: 18).foregroundStyle(PN.C.text3)
            Text(T(t)).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// The one confirmation of 4.6 after the flip: the count and size of everything it covers, then Delete or Keep. Only
/// built from `StorageMigrationScreen.deleteOffer`, which is nil in a synced or unknown folder and in M3.
struct StorageMigrationDeleteConfirm: View {
    let screen: StorageMigrationScreen
    let offer: MigrationDeleteOffer
    var onConfirm: (String) -> Void = { _ in }
    var onKeep: () -> Void = {}

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(L("storage.delete.offer.title")).font(PN.sys(15, .semibold))
            Text(screen.project).font(PN.sys(13, .medium)).foregroundStyle(PN.C.text3)
            Text(L("storage.migrate.removeAfter", ["n": "\(offer.count)", "size": StorageMigrationScreen.size(offer.bytes)]))
                .font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
            if let c = screen.confirmation {
                Text(L(c.key, c.args)).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
            HStack {
                Button(L("storage.ownRemoved.keep")) { onKeep() }.buttonStyle(.pnTertiary).keyboardShortcut(.cancelAction)
                Spacer()
                Button(L("common.continue")) { onConfirm(offer.planId) }.buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction)
            }
        }
        .padding(20).frame(width: 520, height: 290)
    }
}

// The gate's appshots (`--render-sheet-shots`, prefix `storage-migrate-`; `LT_SHEETSHOTS_ONLY=storage-` draws these too),
// EN and UK. Fixed demo projects (Orbit, Northwind Sales) and fixed counts and sizes; nothing is read from disk.
extension SheetShots {
    func storageMigrationScenes() -> [Scene] {
        let dry = MigrationDryRun(files: 1_284, bytes: 2_400_000_000, recordingBytes: 2_100_000_000,
                                  excluded: [MigrationExcludedRule(rule: "aws-logs/", files: 212, bytes: 38_000_000),
                                             MigrationExcludedRule(rule: "*.zip", files: 2, bytes: 140_000_000)],
                                  removeFiles: 940, removeBytes: 2_250_000_000)
        func screen(_ target: StorageMode, _ folder: CloudFolder.Verdict, _ phase: MigrationPhase = .dryRun) -> StorageMigrationScreen {
            StorageMigrationScreen(project: "Orbit", target: target, folder: folder, dryRun: dry, phase: phase)
        }
        func scene(_ name: String, _ s: StorageMigrationScreen) -> Scene {
            Scene(name: name, size: NSSize(width: 520, height: 470), make: {
                AnyView(StorageMigrationView(screen: s).background(Color(nsColor: .windowBackgroundColor)))
            }, still: true)
        }
        var s: [Scene] = []
        s.append(scene("storage-migrate-dry-m2", screen(.server, .notSynced)))                         // the M2 text and the removal line
        s.append(scene("storage-migrate-dry-m3", screen(.serverCopy, .notSynced)))                     // the M3 text, nothing removed
        var drive = screen(.server, .synced(.googleDrive))
        drive.project = "Northwind Sales"
        s.append(scene("storage-migrate-dry-drive", drive))                                            // M2 in Drive: never deletes
        s.append(scene("storage-migrate-progress", screen(.server, .notSynced, .running(done: 412, total: 1_284, fraction: 0.31))))
        for r in StorageMigrationScreen.pauseReasons {
            s.append(scene("storage-migrate-paused-" + r, screen(.server, .notSynced, .paused(reason: r, done: 412, total: 1_284))))
        }
        let plain = screen(.server, .notSynced, .done)
        if let offer = plain.deleteOffer(MigrationDeletePlan(confirmCount: 940, confirmBytes: 2_250_000_000, planId: "demo")) {
            s.append(Scene(name: "storage-migrate-delete-confirm", size: NSSize(width: 520, height: 290), make: {
                AnyView(StorageMigrationDeleteConfirm(screen: plain, offer: offer).background(Color(nsColor: .windowBackgroundColor)))
            }, still: true))
        }
        s += storageSwitchWindowScenes(dry: dry)
        return s
    }

    /// PB-122-int-S: the live switch window in each of its states, from fixed hosts (`StorageSwitchHost(shot:)`), so the
    /// gate draws them without a worker or a server.
    func storageSwitchWindowScenes(dry: MigrationDryRun) -> [Scene] {
        let orbit = Project(name: "Orbit", slug: "orbit", root: "/Users/you/Projects/Orbit")
        let plan = StorageSwitchPlan(count: 1_284, bytes: 2_400_000_000, expired: ["", ""])
        func flow(_ from: StorageMode, _ to: StorageMode, folder: CloudFolder.Verdict = .notSynced) -> StorageSwitchFlow {
            var f = StorageSwitchFlow(project: "Orbit", facts: StorageSwitchFacts(current: from, folder: folder))
            _ = f.choose(to, plan: plan)
            return f
        }
        func scene(_ name: String, _ height: CGFloat, _ target: StorageMode, _ stage: StorageSwitchHost.Stage, _ f: StorageSwitchFlow? = nil) -> Scene {
            let host = StorageSwitchHost(shot: orbit, target: target, stage: stage, flow: f)
            return Scene(name: name, size: NSSize(width: 520, height: height), make: {
                AnyView(StorageSwitchView(host: host).background(Color(nsColor: .windowBackgroundColor)))
            }, still: true)
        }
        let m2 = StorageMigrationScreen(project: "Orbit", target: .server, folder: .notSynced, dryRun: dry, phase: .done)
        var s: [Scene] = []
        s.append(scene("storage-migrate-switch-checking", 300, .server, .checking))
        s.append(scene("storage-migrate-switch-refused", 300, .local, .refused(StorageSwitchRefusal.otherMacPending("").text)))
        s.append(scene("storage-migrate-switch-confirm-copy", 300, .serverCopy, .confirmSwitch, flow(.server, .serverCopy, folder: .synced(.googleDrive))))
        s.append(scene("storage-migrate-switch-confirm-local", 300, .local, .confirmSwitch, flow(.serverCopy, .local)))
        s.append(scene("storage-migrate-switch-progress-local", 300, .local,
                       .switching(MigrationText("storage.toLocal.progress", ["done": "412", "n": "1284"]), fraction: 0.32)))
        s.append(scene("storage-migrate-switch-deleting-local", 300, .local, .switching(MigrationText("storage.toLocal.deleting"), fraction: 1)))
        s.append(scene("storage-migrate-switch-progress-copy", 300, .serverCopy,
                       .switching(MigrationText("storage.toCopy.progress", ["done": "412", "n": "1284"]), fraction: 0.32)))
        s.append(scene("storage-migrate-switch-done-local", 300, .local, .result(MigrationText("storage.toLocal.done"), ok: true)))
        s.append(scene("storage-migrate-live-done", 470, .server, .migration(m2, note: MigrationText("storage.migrate.done", ["n": "1284"]))))
        s.append(scene("storage-migrate-live-finishing", 470, .server,
                       .migration(StorageMigrationScreen(project: "Orbit", target: .server, folder: .notSynced, dryRun: dry,
                                                         phase: .running(done: 1_284, total: 1_284, fraction: 1)),
                                  note: MigrationText("storage.migrate.finishing"))))
        s.append(scene("storage-migrate-live-failed", 300, .server, .result(MigrationText("storage.migrate.failed", ["reason": "server_unreadable"]), ok: false)))
        return s
    }
}
