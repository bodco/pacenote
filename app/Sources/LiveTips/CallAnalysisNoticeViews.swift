import SwiftUI
import LiveTipsCore

/// PB-15 A16 (spec docs/specs/PB-15-call-analysis-presets.md, 6.1 "Notice, for each person", 10.1): the person's
/// confirmations of the evidence notice (`<app root>/state/evidence-notice.json`, CallAnalysisNotice). Which
/// organizations the notice shows for is Core (`CallAnalysisNotice.pending`, CoreChecks callAnalysisNoticePB15); this
/// store reads the file once off the main thread and writes "Got it". The sync reads the same file on its own, so the
/// calls are synced again only after the write has landed: a call of a qualifying organization then sends its evidence.
@MainActor
final class CallAnalysisNoticeStore: ObservableObject {
    static let shared = CallAnalysisNoticeStore()
    /// Posted after "Got it" is on disk: CallSyncService syncs the recent calls again.
    static let confirmed = Notification.Name("PacenoteAnalysisNoticeConfirmed")

    @Published private(set) var data: Data?
    @Published private(set) var loaded = false
    private var loading = false
    /// A "Got it" write is on its way (a second click waits for it).
    private var writing = false

    static var path: String {
        ((PacenoteAccount.analysisCachePath as NSString).deletingLastPathComponent as NSString).appendingPathComponent(CallAnalysisNotice.file)
    }

    /// What the notice shows for, for the person signed in now (nothing until the file has been read, nothing in the
    /// offscreen picture modes, which keep a fixed page).
    func pending(_ acct: PacenoteAccount) -> [CallAnalysisNotice.Pending] {
        if SheetShots.active || ShotDemo.active { return [] }
        load()
        guard loaded else { return [] }
        return CallAnalysisNotice.pending(data, me: acct.analysisMe, userID: acct.session?.userID ?? "")
    }

    /// Whether the person confirmed the notice of `since` in `orgID` (the call page's 7.3 line).
    func isConfirmed(userID: String, orgID: String, since: Date?) -> Bool {
        load()
        return CallAnalysisNotice.confirmed(data, userID: userID, orgID: orgID, since: since)
    }

    private func load() {
        guard !loaded, !loading else { return }
        loading = true
        let path = Self.path
        BackgroundIO.saveQueue.async {
            let d = FileManager.default.contents(atPath: path)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    if !self.loaded { self.data = d; self.loaded = true }
                    self.loading = false
                }
            }
        }
    }

    /// "Got it": every organization the notice shows for is confirmed, written atomically, then the calls sync again.
    func confirm(_ acct: PacenoteAccount) {
        let uid = acct.session?.userID ?? ""
        let p = pending(acct)
        guard !p.isEmpty, !writing, let next = CallAnalysisNotice.confirmingAll(data, userID: uid, p) else { return }
        writing = true
        let path = Self.path
        BackgroundIO.saveQueue.async {
            try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
            let ok = (try? next.write(to: URL(fileURLWithPath: path), options: .atomic)) != nil
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.writing = false
                    AppLog.app("call analysis: evidence notice confirmed orgs=\(p.count) written=\(ok)")
                    // the page and the sync read the same file: the notice goes, and the line changes, only once it is on disk
                    guard ok else { return }
                    self.data = next
                    NotificationCenter.default.post(name: Self.confirmed, object: nil)
                }
            }
        }
    }
}

/// The notice on Home (6.1): once per new `evidence_since`, with "Got it" only (there is no refuse button).
struct EvidenceNoticeHomeLine: View {
    @ObservedObject private var acct = PacenoteAccount.shared
    @ObservedObject private var store = CallAnalysisNoticeStore.shared

    static func shows(_ acct: PacenoteAccount) -> Bool {
        acct.signedIn && !CallAnalysisNoticeStore.shared.pending(acct).isEmpty
    }

    var body: some View {
        if Self.shows(acct) {
            HomeBanner(icon: "◆", title: L("analysis.title"), sub: L("analysis.evidence_notice"),
                       edge: PN.C.text3, iconFill: PN.C.text, iconInk: PN.C.bg, go: L("analysis.evidence_notice.ok")) {
                store.confirm(acct)
            }
        }
    }
}

/// The notice on every call page until confirmed (6.1), over the tabs, so it shows whatever tab is open.
struct EvidenceNoticePageLine: View {
    @ObservedObject private var acct = PacenoteAccount.shared
    @ObservedObject private var store = CallAnalysisNoticeStore.shared
    @Environment(\.pnTheme) private var t

    var body: some View {
        if acct.signedIn && !store.pending(acct).isEmpty {
            HStack(alignment: .firstTextBaseline, spacing: 14) {
                Text(L("analysis.evidence_notice")).font(t.homeText(14)).foregroundStyle(PN.C.text2)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                Button(L("analysis.evidence_notice.ok")) { store.confirm(acct) }
                    .buttonStyle(.pnPrimary).fixedSize()
            }
            .pageTint()
            .padding(.top, 10)
        }
    }
}
