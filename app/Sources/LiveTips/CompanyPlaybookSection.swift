import AppKit
import LiveTipsCore
import SwiftUI

/// PB-118 (SX9): Settings > AI > Company playbook. One folder per organization on this Mac (CompanyPlaybook): Set up
/// makes it (README, answers.md, cases, services, web), Open folder shows it in Finder, Read website reads the company's
/// site with Research this website (G6: robots.txt, the page budget, never while a call is being recorded) into its web
/// folder. Every call of the organization then searches it (livetips_m0/company.py).
struct CompanyPlaybookSection: View {
    @ObservedObject var model: SettingsModel
    @ObservedObject private var account = PacenoteAccount.shared
    @State private var org = ""
    @State private var url = ""
    @State private var session: SiteResearchSession?
    @State private var note = ""
    @State private var refresh = 0
    /// The last read did not finish, so the site's earlier pages were kept.
    @State private var kept = false

    private var orgs: [PacenoteServer.Org] { account.me?.orgs ?? [] }
    private var chosen: String? { org.isEmpty ? account.me?.defaultOrg?.id : org }
    private var folder: String { CompanyPlaybook.dir(support: AppPaths.support.path, org: chosen) }
    private var exists: Bool { _ = refresh; return StartCallModel.isDir(folder) }

    var body: some View {
        Section(L("pb.title")) {
            Text(L("pb.help")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            if orgs.count > 1 {
                Picker(L("pb.org"), selection: Binding(get: { chosen ?? "" }, set: { org = $0; note = "" })) {
                    ForEach(orgs) { o in Text(o.name).tag(o.id) }
                }
            }
            Text(exists ? L("pb.files", ["n": "\(CompanyPlaybook.fileCount(folder))"]) : L("pb.none"))
                .font(PN.sys(12, .semibold))
            HStack {
                Button(exists ? L("pb.open") : L("pb.setup")) {
                    if !exists { setUp() }
                    if StartCallModel.isDir(folder) { NSWorkspace.shared.open(URL(fileURLWithPath: folder)) }
                }
            }
            // the session's progress is published by the session itself: a child view observes it, so the row updates
            if let s = session { ObservedSiteSession(s: s) { siteRow($0) } } else { siteRow(nil) }
        }
    }

    @ViewBuilder private func siteRow(_ s: SiteResearchSession?) -> some View {
        let busy = [.planning, .reading].contains(s?.phase ?? .finished)
        HStack {
            TextField(L("pb.site"), text: $url).textFieldStyle(.roundedBorder)
            Button(L("pb.read")) { readSite() }
                .disabled(url.trimmingCharacters(in: .whitespaces).isEmpty || busy || CallEngine.shared.isRunning)
        }
        if CallEngine.shared.isRunning {
            Text(L("pb.duringCall")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
        } else if let s {
            Text(status(s)).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        } else if !note.isEmpty {
            Text(note).font(PN.Font.caption).foregroundStyle(PN.C.text3)
        }
    }

    private func status(_ s: SiteResearchSession) -> String {
        switch s.phase {
        case .planning: return L("pb.planning")
        case .ready: return L("pb.planning")
        case .reading: return L("pb.reading", ["d": "\(min(s.done + 1, max(s.total, 1)))", "n": "\(s.total)"])
        case .finished: return kept ? L("pb.read.kept") : L("pb.read.done", ["n": "\(s.report?.usable.count ?? 0)"])
        case .failed: return s.error.isEmpty ? L("pb.read.failed") : s.error
        }
    }

    /// Makes the folder through the engine (`livetips_m0.company init`: never overwrites a file), else the bare folders.
    private func setUp() {
        let c = model.config
        if !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
            p.arguments = ["-m", "livetips_m0.company", "init", "--dir", folder]
            p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
            p.environment = ["PYTHONDONTWRITEBYTECODE": "1"]
            p.standardOutput = FileHandle.nullDevice; p.standardError = FileHandle.nullDevice
            if (try? p.run()) != nil { p.waitUntilExit() }
        }
        for sub in ["cases", "services", "web"] {
            try? FileManager.default.createDirectory(atPath: (folder as NSString).appendingPathComponent(sub), withIntermediateDirectories: true)
        }
        refresh += 1
    }

    /// Plans the site (Research this website, G6) and reads the pages it ticks into the playbook's web/<host>.
    private func readSite() {
        let u = url.trimmingCharacters(in: .whitespaces)
        guard !u.isEmpty, !CallEngine.shared.isRunning else { return }
        if !exists { setUp() }
        let s = SiteResearchSession(sourceID: "company-playbook", url: u)
        session = s; kept = false
        let host = SiteResearch.host(u)
        let out = CompanyPlaybook.webDir(playbook: folder, host: host)
        let staged = CompanyPlaybook.stagingDir(support: AppPaths.support.path, org: chosen, host: host)
        s.loadPlan(request: SiteResearch.planRequest(url: u, goal: L("pb.goal"), callType: "", audience: "", route: model.config.ai.prep))
        waitForPlan(s, out: out, staged: staged)
    }

    private func waitForPlan(_ s: SiteResearchSession, out: String, staged: String) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
            guard session === s else { return }
            switch s.phase {
            case .planning: waitForPlan(s, out: out, staged: staged)
            case .ready:
                // the pages go to a staging folder outside the playbook; only a complete read replaces the site's earlier
                // copy (the reader never overwrites a file, so copies would double), a failed or stopped one keeps it
                try? FileManager.default.removeItem(atPath: staged)
                s.read(outDir: staged) { rep in
                    let complete = CompanyPlaybook.readComplete(usable: rep.usable.count, errors: rep.counts["error"] ?? 0,
                                                                earlier: CompanyPlaybook.fileCount(out), stopped: s.cancelling,
                                                                cutShort: s.partialFailed)
                    let replaced = CompanyPlaybook.finishRead(staged: staged, out: out, complete: complete)
                    if !replaced && StartCallModel.isDir(out) { kept = true }
                    refresh += 1
                }
            default: break
            }
        }
    }
}

/// Re-renders its content whenever the site research session publishes a change (phase, progress, report).
private struct ObservedSiteSession<Content: View>: View {
    @ObservedObject var s: SiteResearchSession
    let content: (SiteResearchSession) -> Content
    var body: some View { content(s) }
}
