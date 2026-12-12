import AppKit
import LiveTipsCore
import SwiftUI

// PB-122 app-T7 (SX3, spec 8.2 and 4.6): the migration screen of one project (dry run, the confirmation text, progress
// and the pause states) and the one delete confirmation after the flip, plus their appshots. The logic and every text
// key are in LiveTipsCore/CloudFolder.swift (`StorageMigrationScreen`, checked by CoreChecks). The view does no file
// work: the folder verdict (`CloudFolder.live`) and the counts come in with the model, computed off the main thread by
// the caller. It has no live mount yet: the switch flows (app-T9) open it with the bridge's status (app-T2). Buttons
// hand the choice to the callbacks; nothing here starts, deletes or moves anything.

struct StorageMigrationView: View {
    let screen: StorageMigrationScreen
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
            if let c = screen.confirmation, screen.phase == .dryRun {
                Text(T(c)).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
                    .padding(10).background(RoundedRectangle(cornerRadius: 8).fill(PN.C.accent.opacity(0.08)))
            }
            progress
            Spacer(minLength: 0)
            HStack {
                Button(L("common.cancel")) { onClose() }.buttonStyle(.pnTertiary).keyboardShortcut(.cancelAction)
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
            Text(screen.project).font(PN.sys(15, .semibold))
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
        .padding(20).frame(width: 520, height: 260)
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
            s.append(Scene(name: "storage-migrate-delete-confirm", size: NSSize(width: 520, height: 260), make: {
                AnyView(StorageMigrationDeleteConfirm(screen: plain, offer: offer).background(Color(nsColor: .windowBackgroundColor)))
            }, still: true))
        }
        return s
    }
}
