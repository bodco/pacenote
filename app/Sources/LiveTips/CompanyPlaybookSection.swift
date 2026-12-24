import AppKit
import LiveTipsCore
import SwiftUI

/// PB-118 (SX9) + PB-133: the Company playbook of each team organization comes from the Pacenote server (owners and
/// admins manage it in the console) and is kept as text on this Mac for HELP NOW and tips (CompanyPlaybook). The sync
/// runs in the background after the account is read, never during a call; Settings shows what is here and Sync now.
@MainActor
final class CompanyPlaybookSync: ObservableObject {
    static let shared = CompanyPlaybookSync()
    /// The organization new calls went to when the account was last read: the playbook of an offline start.
    nonisolated static let lastDefaultKey = "pb.lastDefaultOrg"
    @Published private(set) var running = false
    @Published private(set) var changed = 0
    private var task: Task<Void, Never>?

    nonisolated static var lastDefault: String { UserDefaults.standard.string(forKey: lastDefaultKey) ?? "" }

    /// Syncs every team organization of the account; removes the copies of organizations the person is no longer in.
    func syncAll() {
        let acct = PacenoteAccount.shared
        guard !running, acct.signedIn, let me = acct.me, !SheetShots.active else { return }
        guard !CallEngine.shared.isRunning else { return }      // never during a call; the next account read tries again
        let support = AppPaths.support.path
        let teams = me.orgs.filter { !$0.isPersonal }.map(\.id)
        UserDefaults.standard.set(me.defaultOrg?.id ?? "", forKey: Self.lastDefaultKey)
        running = true
        task = Task {
            // PB-361: the folder is read and cleaned off the main thread (an upload pass after a delete also gets here)
            await Task.detached { CompanyPlaybook.prune(support: support, keep: Set(teams)) }.value
            for org in teams {
                // off the main thread as well: it reads and writes the copies; `stop()` still ends the request in flight
                let work = Task.detached {
                    await CompanyPlaybook.sync(org: org, support: support, get: { path, etag in
                        let h = etag.map { ["If-None-Match": $0] } ?? [:]
                        let (d, c, hs) = try await acct.apiWithHeaders("GET", path, headers: h)
                        return (d, c, hs["etag"])
                    }, toText: { src, out in
                        await withCheckedContinuation { c in
                            SheetCLI.run("extract", args: ["--src", src, "--out", out]) { c.resume(returning: $0.code == 0 && ($0.json?["ok"] as? Bool) == true) }
                        }
                    }, inCall: { await MainActor.run { CallEngine.shared.isRunning } })
                }
                let r = await withTaskCancellationHandler { await work.value } onCancel: { work.cancel() }
                if r == .stoppedForCall { break }
            }
            // signed out while a download was in flight: nothing of it stays
            if !acct.signedIn { await Task.detached { CompanyPlaybook.prune(support: support, keep: []) }.value }
            task = nil
            running = false
            changed += 1
        }
    }

    /// A call starts: the sync in flight stops at once (its request is cancelled); the next account read goes on.
    func stop() { task?.cancel() }

    /// Signed out: no organization's playbook stays on this Mac.
    func signedOut() {
        stop()
        UserDefaults.standard.removeObject(forKey: Self.lastDefaultKey)
        // PB-164 (fix round 7): a sign-out can come from any server call (a timer's); the files go off the main thread
        let support = AppPaths.support.path
        BackgroundIO.saveQueue.async {
            CompanyPlaybook.prune(support: support, keep: [])
            DispatchQueue.main.async { MainActor.assumeIsolated { CompanyPlaybookSync.shared.changed += 1 } }
        }
    }
}

/// Settings > AI > Company playbook: per team organization, how many files are on this Mac and when they were synced;
/// owners and admins open the console to change it.
struct CompanyPlaybookSection: View {
    @ObservedObject var model: SettingsModel
    @ObservedObject private var account = PacenoteAccount.shared
    @ObservedObject private var sync = CompanyPlaybookSync.shared

    private var teams: [PacenoteServer.Org] { (account.me?.orgs ?? []).filter { !$0.isPersonal } }

    var body: some View {
        Section {
            DaySetFoot(L("pb.help"))
            if teams.isEmpty {
                Text(L("pb.noTeam")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
            ForEach(teams) { o in row(o) }
            if !teams.isEmpty {
                HStack {
                    Button(L("pb.syncNow")) { sync.syncAll() }.disabled(sync.running || CallEngine.shared.isRunning)
                    if sync.running { ProgressView().controlSize(.small) }
                }
                if CallEngine.shared.isRunning {
                    Text(L("pb.duringCall")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                }
            }
        } header: { DaySetHead(L("pb.title"), note: L("pb.help")) }
    }

    @ViewBuilder private func row(_ o: PacenoteServer.Org) -> some View {
        let _ = sync.changed
        let m = CompanyPlaybook.manifest(support: AppPaths.support.path, org: o.id)
        VStack(alignment: .leading, spacing: 2) {
            HStack {
                Text(o.name).font(PN.sys(12, .semibold))
                Spacer()
                if ["owner", "admin"].contains(o.role) {
                    Button(L("pb.manage")) { ConsoleLink.open(path: PacenoteServer.orgConsolePath(orgID: o.id) + "/playbook") }
                }
            }
            Text(status(m)).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        }
    }

    private func status(_ m: CompanyPlaybook.Manifest?) -> String {
        guard let m, let at = m.synced else { return L("pb.notSynced") }
        var s = m.items.isEmpty ? L("pb.empty") : L("pb.files", ["n": "\(m.files)"])
        if m.unreadable > 0 { s += " " + L("pb.unreadable", ["n": "\(m.unreadable)"]) }
        return s + " " + L("pb.synced", ["when": at.formatted(date: .abbreviated, time: .shortened)])
    }
}
