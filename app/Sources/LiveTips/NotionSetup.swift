import AppKit
import LiveTipsCore
import SwiftUI

/// Where meeting pages go in Notion (2026-10-26, owner: "people do not know where the key comes from and
/// what happens next"). Works without Control Tower: the PM shares a page with the integration, then picks
/// a database (missing properties are added) or lets Live Tips create a "Meetings" database on a page.
/// A project with a Control Tower config keeps writing to the config's meetings_db.
enum NotionAPI {
    static let version = "2025-09-03"

    struct Item: Identifiable, Hashable {
        let id: String
        let kind: String          // "data_source" | "page"
        let title: String
    }

    static func call(_ token: String, _ method: String, _ path: String, _ body: [String: Any]? = nil) async throws -> [String: Any] {
        do { return try await once(token, method, path, body) } catch let e as NSError where e.domain == "Notion" && e.code == 401 {
            // INT S2: the OAuth token gets one refresh through the server and one retry; a pasted key just fails
            guard let fresh = await NotionAuth.shared.refreshAfter401(token) else {
                // PB-13: no renewal rescued it. Expired only for a pasted key or when the server asked for Reconnect.
                let (oauth, reconnect) = await MainActor.run { (NotionAuth.shared.record != nil, NotionAuth.shared.needsReconnect) }
                if IntegrationProblem.notionExpiredAfterRenewal(viaOAuth: oauth, needsReconnect: reconnect) {
                    IntegrationIssues.shared.record(.notion, status: 401)
                }
                throw e
            }
            do { return try await once(fresh, method, path, body) } catch let e2 as NSError where e2.domain == "Notion" && e2.code == 401 {
                IntegrationIssues.shared.record(.notion, status: 401)     // PB-13: the renewed token is refused too
                throw e2
            }
        }
    }

    private static func once(_ token: String, _ method: String, _ path: String, _ body: [String: Any]?) async throws -> [String: Any] {
        var req = URLRequest(url: URL(string: "https://api.notion.com/v1" + path)!)
        req.httpMethod = method
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.setValue(version, forHTTPHeaderField: "Notion-Version")
        req.timeoutInterval = 30
        if let body = body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, resp) = try await URLSession.shared.data(for: req)
        let obj = (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        // PB-13: the integrations status icon. A 401 is recorded by call() only when the renewal did not help, so a
        // routine renewal never flashes "expired".
        if code != 401 { IntegrationIssues.shared.record(.notion, status: code) }
        if code >= 300 {
            throw NSError(domain: "Notion", code: code, userInfo: [NSLocalizedDescriptionKey: (obj["message"] as? String) ?? "HTTP \(code)"])
        }
        return obj
    }

    static func plain(_ rich: Any?) -> String {
        ((rich as? [[String: Any]]) ?? []).compactMap { $0["plain_text"] as? String }.joined()
    }

    /// Databases and pages the integration can see (shared with it through ••• > Connections).
    static func search(_ token: String) async throws -> [Item] {
        var out: [Item] = []
        var cursor: String?
        repeat {
            var body: [String: Any] = ["page_size": 100]
            if let c = cursor { body["start_cursor"] = c }
            let r = try await call(token, "POST", "/search", body)
            for o in (r["results"] as? [[String: Any]]) ?? [] {
                guard let id = o["id"] as? String, let kind = o["object"] as? String else { continue }
                if kind == "data_source" || kind == "database" {
                    let t = plain(o["title"])
                    out.append(Item(id: id, kind: "data_source", title: t.isEmpty ? L("nset.untitledDb") : t))
                } else if kind == "page" {
                    // only pages at the top of what was shared, not every row of every database
                    let parent = (o["parent"] as? [String: Any])?["type"] as? String ?? ""
                    if parent == "data_source_id" || parent == "database_id" { continue }
                    let props = (o["properties"] as? [String: [String: Any]]) ?? [:]
                    let t = props.values.first { ($0["type"] as? String) == "title" }.map { plain($0["title"]) } ?? ""
                    out.append(Item(id: id, kind: "page", title: t.isEmpty ? L("nset.untitledPage") : t))
                }
            }
            cursor = (r["has_more"] as? Bool) == true ? r["next_cursor"] as? String : nil
        } while cursor != nil && out.count < 300
        return out.sorted { ($0.kind, $0.title.lowercased()) < ($1.kind, $1.title.lowercased()) }
    }

    /// What a database lacks for meeting pages: a date and a text property for the summary.
    static func missing(_ token: String, _ ds: String) async throws -> [String] {
        let r = try await call(token, "GET", "/data_sources/\(ds)")
        let props = (r["properties"] as? [String: [String: Any]]) ?? [:]
        var m: [String] = []
        if !props.values.contains(where: { ($0["type"] as? String) == "date" }) { m.append("Date") }
        if (props["Summary"]?["type"] as? String) != "rich_text" { m.append("Summary") }
        if props["Project"] == nil { m.append("Project") }
        return m
    }

    static func addProperties(_ token: String, _ ds: String, _ names: [String]) async throws {
        var p: [String: Any] = [:]
        for n in names {
            switch n {
            case "Date": p["Date"] = ["date": [String: Any]()]
            case "Summary": p["Summary"] = ["rich_text": [String: Any]()]
            case "Project": p["Project"] = ["select": [String: Any]()]
            default: break
            }
        }
        if !p.isEmpty { _ = try await call(token, "PATCH", "/data_sources/\(ds)", ["properties": p]) }
    }

    /// Creates a "Meetings" database on a page; returns its data source id.
    static func createMeetings(_ token: String, page: String) async throws -> String {
        let props: [String: Any] = ["Meeting Name": ["title": [String: Any]()], "Date": ["date": [String: Any]()],
                                    "Summary": ["rich_text": [String: Any]()], "Project": ["select": [String: Any]()]]
        let r = try await call(token, "POST", "/databases", [
            "parent": ["type": "page_id", "page_id": page],
            "title": [["type": "text", "text": ["content": "Meetings"]]],
            "initial_data_source": ["properties": props]])
        if let ds = ((r["data_sources"] as? [[String: Any]])?.first?["id"] as? String) { return ds }
        throw NSError(domain: "Notion", code: 0, userInfo: [NSLocalizedDescriptionKey: L("nset.noId")])
    }
}

@MainActor
final class NotionDestinationModel: ObservableObject {
    static let shared = NotionDestinationModel()
    @Published var items: [NotionAPI.Item] = []
    @Published var busy = false
    @Published var note = ""
    @Published var searched = false
    @Published var loadedAt: Date?
    let settings = SettingsWindow.model

    var token: String? { NotionAuth.token() }

    func find() {
        guard let t = token else { note = L("nset.saveToken"); return }
        busy = true; note = L("nset.looking")
        Task {
            do {
                items = try await NotionAPI.search(t)
                note = items.isEmpty ? L("nset.seesNothing") : ""
                loadedAt = Date()
            } catch { note = "Notion: " + error.localizedDescription }
            searched = true; busy = false
        }
    }

    /// PB-219: a picker or the Notion settings opened. The list is loaded again every time (it was loaded once and kept,
    /// so a page shared in Notion later appeared only after a reconnect), unless a load runs or one just finished.
    func reloadIfStale() {
        if NotionDestinationOffer.shouldReload(connected: token != nil, busy: busy, loadedAt: loadedAt) { find() }
    }

    var offerItems: [NotionOfferItem] { items.map { NotionOfferItem(id: $0.id, kind: $0.kind, title: $0.title) } }

    /// PB-218: a page that is not a database was picked as the place for a table of `kind`. Makes the table inside it with
    /// the Connect schema (NotionBlueprint), reuses one of that name already there, stores it as the destination and says so.
    func createTable(kind: String, on page: NotionAPI.Item) async {
        guard let t = token, let title = NotionDestinationOffer.tableTitle(kind: kind),
              let body = NotionDestinationOffer.createBody(kind: kind, parentPage: page.id) else { return }
        busy = true; note = L("ntset.creating", ["table": title, "page": page.title])
        defer { busy = false }
        do {
            // a failed read of the page stops here, so a passing network error never makes a second table of the same name
            let under = NotionBlueprint.childDatabases(try await NotionAPI.call(t, "GET", "/blocks/\(page.id)/children?page_size=100"))
            var reused = false
            var ds: String?
            if let existing = under[title], let d = NotionBlueprint.dataSourceID(try await NotionAPI.call(t, "GET", "/databases/\(existing)")) { ds = d; reused = true }
            if ds == nil { ds = NotionBlueprint.dataSourceID(try await NotionAPI.call(t, "POST", "/databases", body)) }
            guard let id = ds else { throw NSError(domain: "Notion", code: 0, userInfo: [NSLocalizedDescriptionKey: L("nset.noId")]) }
            NotionWorkspaceSetup.apply(kind, id, name: title, settings)
            if let found = try? await NotionAPI.search(t) { items = found; loadedAt = Date() }
            note = L(reused ? "ntset.table.reused" : "ntset.table.made", ["table": title, "page": page.title])
        } catch { note = "Notion: " + error.localizedDescription }
    }

    func use(_ it: NotionAPI.Item) {
        guard let t = token else { return }
        busy = true; note = L("nset.checking", ["name": it.title])
        Task {
            do {
                let miss = try await NotionAPI.missing(t, it.id)
                if !miss.isEmpty { try await NotionAPI.addProperties(t, it.id, miss) }
                choose(id: it.id, name: it.title)
                note = miss.isEmpty ? L("nset.goesTo", ["name": it.title]) : L("nset.goesToAdded", ["name": it.title]) + miss.joined(separator: ", ") + "."
            } catch { note = "Notion: " + error.localizedDescription }
            busy = false
        }
    }

    func create(on page: NotionAPI.Item) {
        guard let t = token else { return }
        busy = true; note = L("nset.creating", ["name": page.title])
        Task {
            do {
                let ds = try await NotionAPI.createMeetings(t, page: page.id)
                choose(id: ds, name: "Meetings (\(page.title))")
                note = L("nset.created", ["name": page.title])
                items = (try? await NotionAPI.search(t)) ?? items
            } catch { note = "Notion: " + error.localizedDescription }
            busy = false
        }
    }

    private func choose(id: String, name: String) {
        settings.config.notionMeetingsDB = id
        settings.config.notionMeetingsName = name
        settings.config.notionWriteSummary = true
    }

    func clear() {
        settings.config.notionMeetingsDB = ""
        settings.config.notionMeetingsName = ""
        note = ""
    }
}

/// The steps and the picker, shared by the welcome tour and Settings > General.
struct NotionDestinationView: View {
    @ObservedObject var m = NotionDestinationModel.shared
    @ObservedObject var settings = SettingsWindow.model
    var compact = false

    func destRow(icon: String, title: String, action: String, run: @escaping () -> Void) -> some View {
        DestRow(icon: icon, title: title, action: action, disabled: m.busy, run: run)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !settings.config.notionMeetingsDB.isEmpty {
                HStack {
                    Image(systemName: "checkmark.circle.fill").foregroundStyle(PN.C.turn)
                    Text(L("nset.meetingPagesGoTo")) + Text(settings.config.notionMeetingsName.isEmpty ? "the chosen database" : settings.config.notionMeetingsName).bold()
                    Spacer()
                    Button(L("nset.change")) { m.clear(); m.find() }.controlSize(.small)
                }
            } else {
                HStack {
                    Text(L("nset.whereMeetingPagesGo")).font(.callout.weight(.medium))
                    Spacer()
                    if m.busy { PNSpinner(size: 16) }
                    Button(m.searched ? L("nset.findAgain") : L("nset.find")) { m.find() }.controlSize(.small)
                        .disabled(m.busy || !settings.notionConnected)
                }
                let dbs = m.items.filter { $0.kind == "data_source" }
                let pages = m.items.filter { $0.kind == "page" }
                if !m.items.isEmpty {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 4) {
                            if !dbs.isEmpty { Text(L("nset.databasesClickOneTo")).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
                            else if !pages.isEmpty { Text(L("ntset.noTable")).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true) }   // PB-218
                            ForEach(dbs) { it in
                                destRow(icon: "tablecells", title: it.title, action: "Use") { m.use(it) }
                            }
                            if !pages.isEmpty { Text(L("nset.orCreateANew")).font(PN.Font.caption).foregroundStyle(PN.C.text3).padding(.top, 6) }
                            ForEach(pages) { it in
                                destRow(icon: "doc.badge.plus", title: it.title, action: L("nset.createHere")) { m.create(on: it) }
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .frame(maxHeight: compact ? 120 : 220)
                }
            }
            if !m.note.isEmpty { Text(m.note).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true) }
        }
    }
}

/// One clickable row (2026-10-27, owner: a whole row is the button, no separate "Use" to line up).
struct DestRow: View {
    let icon: String, title: String, action: String
    let disabled: Bool
    let run: () -> Void
    @State private var hover = false
    var body: some View {
        Button(action: run) {
            HStack(spacing: 8) {
                Image(systemName: icon).foregroundStyle(Color.accentColor).frame(width: 18)
                Text(title).lineLimit(1)
                Spacer()
                if hover { Text(action).font(PN.Font.caption).foregroundStyle(Color.accentColor) }
            }
            .padding(.horizontal, 8).padding(.vertical, 5)
            .contentShape(Rectangle())
            .background(RoundedRectangle(cornerRadius: PN.r(6)).fill(hover ? Color.accentColor.opacity(0.12) : .clear))
        }
        .buttonStyle(.plain).disabled(disabled)
        .onHover { hover = $0 }
    }
}

/// Real app icons for the welcome tour (the installed Claude or Notion app), else a plain symbol.
enum AppLogo {
    static func image(bundleIDs: [String], appNames: [String]) -> NSImage? {
        for id in bundleIDs {
            if let u = NSWorkspace.shared.urlForApplication(withBundleIdentifier: id) { return NSWorkspace.shared.icon(forFile: u.path) }
        }
        for n in appNames {
            for dir in ["/Applications", NSHomeDirectory() + "/Applications"] {
                let p = dir + "/" + n + ".app"
                if FileManager.default.fileExists(atPath: p) { return NSWorkspace.shared.icon(forFile: p) }
            }
        }
        return nil
    }
    static var claude: NSImage? { image(bundleIDs: ["com.anthropic.claudefordesktop"], appNames: ["Claude"]) }
    static var notion: NSImage? { image(bundleIDs: ["notion.id"], appNames: ["Notion"]) }
}

/// System audio recording permission (macOS 14.4+ audio taps). There is no public API to read it, so
/// this asks TCC the way Apple's own sample apps do; nil when that is not available.
enum SystemAudioPermission {
    private typealias Preflight = @convention(c) (CFString, CFDictionary?) -> Int
    private typealias Request = @convention(c) (CFString, CFDictionary?, @escaping @convention(block) (Bool) -> Void) -> Void
    private static let tcc = dlopen("/System/Library/PrivateFrameworks/TCC.framework/Versions/A/TCC", RTLD_NOW)

    /// true granted, false denied, nil not decided yet or unknown.
    static func granted() -> Bool? {
        guard let h = tcc, let sym = dlsym(h, "TCCAccessPreflight") else { return nil }
        let r = unsafeBitCast(sym, to: Preflight.self)("kTCCServiceAudioCapture" as CFString, nil)
        return r == 0 ? true : (r == 1 ? false : nil)
    }

    static func request(_ done: @escaping (Bool) -> Void) -> Bool {
        guard let h = tcc, let sym = dlsym(h, "TCCAccessRequest") else { return false }
        unsafeBitCast(sym, to: Request.self)("kTCCServiceAudioCapture" as CFString, nil) { ok in
            DispatchQueue.main.async { done(ok) }
        }
        return true
    }
}
