import AppKit
import Foundation
import Network
import LiveTipsCore
import PacenoteCallsCore

// 0.9.1 (owner, 2026-11-04): Google in Pacenote (rules/google.yaml). Several Google accounts, like Notion workspaces.
// Sign-in: the system browser and a one-shot server on 127.0.0.1 (OAuth for installed apps, PKCE). The refresh tokens
// are in the Keychain; access tokens only in memory. Read only, except the export of notes to Google Docs.

/// The app's OAuth client: Resources/google_oauth.json in the bundle (bundle.sh writes it from the build machine's
/// environment), or the same file in the app's support folder for a development build.
enum GoogleClientConfig {
    static func load() -> GoogleClient? {
        let candidates = [Bundle.main.url(forResource: "google_oauth", withExtension: "json"),
                          AppPaths.support.appendingPathComponent("google_oauth.json")]
        for u in candidates.compactMap({ $0 }) { if let d = try? Data(contentsOf: u), let c = GoogleClient.parse(d) { return c } }
        return nil
    }
}

/// One request on 127.0.0.1: the browser comes back with ?code=..&state=..; the page says to close the tab.
final class LoopbackReceiver {
    private var listener: NWListener?
    private(set) var port: UInt16 = 0
    private var done: ((String?) -> Void)?
    /// B7: the page after signing in to Pacenote says so (the Google accounts keep the old line).
    var okTitle = "Pacenote is connected to Google"
    /// INT S2: what an answer that worked carries (Google: `code=`; the Notion handoff from the server: `handoff=`).
    var okMarker = "code="
    var failTitle = "Google did not connect"

    func start(_ ready: @escaping (UInt16?) -> Void, received: @escaping (String?) -> Void) {
        done = received
        let p = NWParameters.tcp
        p.requiredLocalEndpoint = NWEndpoint.hostPort(host: "127.0.0.1", port: .any)
        guard let l = try? NWListener(using: p) else { ready(nil); return }
        listener = l
        l.stateUpdateHandler = { [weak self] st in
            switch st {
            case .ready: self?.port = l.port?.rawValue ?? 0; ready(l.port?.rawValue)
            case .failed: ready(nil)
            default: break
            }
        }
        l.newConnectionHandler = { [weak self] c in self?.handle(c) }
        l.start(queue: .main)
    }

    private func handle(_ c: NWConnection) {
        c.start(queue: .main)
        c.receive(minimumIncompleteLength: 1, maximumLength: 16384) { [weak self] data, _, _, _ in
            let req = data.flatMap { String(data: $0, encoding: .utf8) } ?? ""
            let first = req.split(separator: "\r\n").first ?? ""
            let target = first.split(separator: " ").dropFirst().first.map(String.init) ?? ""
            if target.hasPrefix("/favicon") { c.cancel(); return }
            let ok = target.contains(self?.okMarker ?? "code=")
            let okTitle = self?.okTitle ?? "Pacenote is connected to Google"
            let failTitle = self?.failTitle ?? "Google did not connect"
            let html = """
            <!doctype html><meta charset="utf-8"><title>Pacenote</title>
            <body style="font:16px -apple-system,sans-serif;margin:15vh auto;max-width:460px;text-align:center;color:#1d1d1f">
            <h2>\(ok ? okTitle : failTitle)</h2>
            <p>\(ok ? "You can close this tab and go back to Pacenote." : "Go back to Pacenote and try again.")</p></body>
            """
            let resp = "HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: \(html.utf8.count)\r\nConnection: close\r\n\r\n" + html
            c.send(content: Data(resp.utf8), completion: .contentProcessed { _ in c.cancel() })
            self?.finish(target)
        }
    }

    private func finish(_ target: String?) {
        let d = done; done = nil
        listener?.cancel(); listener = nil
        d?(target)
    }

    func cancel() { finish(nil) }
}

struct GoogleCalendarInfo: Identifiable, Hashable {
    var id: String { account + "|" + calendarID }
    var account: String
    var calendarID: String
    var title: String
    var color: String
    var primary: Bool
}

enum GoogleError: LocalizedError {
    case noClient, noAccount, http(Int, String), noAccess(String)
    var errorDescription: String? {
        switch self {
        case .noClient: return L("google.err.noClient")
        case .noAccount: return L("google.err.noAccount")
        case .http(let c, let m): return "Google \(c): \(m)"
        case .noAccess(let what): return L("google.err.noAccess", ["what": what])
        }
    }
    /// A log-safe label: the HTTP code only, never the response body (it can name the file).
    static func logCode(_ error: Error) -> String {
        if case .http(let c, _) = error as? GoogleError { return "HTTP \(c)" }
        return "\(type(of: error))"
    }
}

@MainActor
final class GoogleService: ObservableObject {
    static let shared = GoogleService()

    enum SignIn: Equatable { case idle, waiting, failed(String) }
    @Published private(set) var accounts: [GoogleAccount] = []
    @Published private(set) var signIn: SignIn = .idle
    @Published private(set) var calendars: [GoogleCalendarInfo] = []
    @Published private(set) var events: [CalendarService.CalEvent] = []
    @Published private(set) var lastError: [String: String] = [:]      // email -> the last problem, shown on its row
    /// Calendars the PM switched off (account|calendarID). The primary calendar of each account is on by default.
    @Published var off: Set<String> = Set(UserDefaults.standard.stringArray(forKey: "gcalOff") ?? []) {
        didSet { UserDefaults.standard.set(Array(off), forKey: "gcalOff"); Task { await refreshEvents() } }
    }
    /// Calendars switched on that are not primary (the rest of the list stays off until ticked).
    @Published var on: Set<String> = Set(UserDefaults.standard.stringArray(forKey: "gcalOn") ?? []) {
        didSet { UserDefaults.standard.set(Array(on), forKey: "gcalOn"); Task { await refreshEvents() } }
    }

    private var tokens: [String: (String, Date)] = [:]      // email -> access token, expiry (memory only)
    private var receiver: LoopbackReceiver?
    private var timer: Timer?
    var store: SecretStore { SecretStore(service: BuildVariant.appBundleID) }
    var configured: Bool { GoogleClientConfig.load() != nil }
    var connected: Bool { !accounts.isEmpty }
    /// PB-161 round 1: Google accounts are saved but their first load after app start (accounts, calendars, events)
    /// is not done yet, so a pacenote://start?meeting= link waits for it instead of saying the meeting is not there.
    private(set) var firstLoadPending = false

    private init() {
        // presence first (no Keychain prompt on the main thread); the list is read once the cache is warm
        // 0.8.7.1 lesson: a Keychain read on the main thread can wait on macOS's "allow access" prompt and freeze Home
        if store.has(.googleAccounts) {
            firstLoadPending = true
            let st = store
            DispatchQueue.global(qos: .userInitiated).async {
                let list = GoogleAccount.decode(st.get(.googleAccounts))
                DispatchQueue.main.async { MainActor.assumeIsolated { GoogleService.shared.loaded(list) } }
            }
        }
        timer = Timer.scheduledTimer(withTimeInterval: 300, repeats: true) { [weak self] _ in let span = ActionTrail.span(UITimerPolicy.tickName("google_events")); defer { span.end() }
            MainActor.assumeIsolated { guard let s = self else { return }; Task { await s.refreshEvents() } }
        }
    }

    // round 3 (PB-116): the accounts are known only now, so the sweep of temporary .xls copies runs here at app start
    private func loaded(_ list: [GoogleAccount]) {
        accounts = list
        Task {
            await refreshAll()
            // PB-161 round 1: the first load is done (events or not, offline too): a start link waiting for it goes on
            firstLoadPending = false
            (NSApp.delegate as? AppDelegate)?.takePendingCallLink()
            await sweepTempCopies()
        }
    }

    func reload() { accounts = GoogleAccount.decode(store.get(.googleAccounts)); Task { await refreshAll() } }

    private func save() { _ = store.set(.googleAccounts, GoogleAccount.encode(accounts)) }

    // MARK: sign-in

    func addAccount(hint: String? = nil, scopes: [String] = GoogleScopes.all) {
        guard let client = GoogleClientConfig.load() else { signIn = .failed(L("google.err.noClient")); return }
        receiver?.cancel()
        let r = LoopbackReceiver(); receiver = r
        let state = GoogleOAuth.randomString(16), verifier = GoogleOAuth.randomString(48)
        signIn = .waiting
        r.start({ [weak self] port in
            guard let self else { return }
            guard let port else { self.signIn = .failed(L("google.err.loopback")); return }
            let redirect = "http://127.0.0.1:\(port)"
            let url = GoogleOAuth.authURL(client: client.clientID, redirect: redirect, scopes: scopes, state: state,
                                          challenge: GoogleOAuth.challenge(verifier), hint: hint)
            NSWorkspace.shared.open(url)
            self.pendingRedirect = redirect
        }, received: { [weak self] target in
            guard let self else { return }
            guard let target else { if self.signIn == .waiting { self.signIn = .idle }; return }
            switch GoogleOAuth.callback(target, state: state) {
            case .code(let code):
                Task { await self.exchange(code: code, verifier: verifier, redirect: self.pendingRedirect, client: client) }
            case .denied(let e): self.signIn = .failed(e == "access_denied" ? L("google.err.denied") : e)
            case .bad: self.signIn = .failed(L("google.err.state"))
            }
            NSApp.activate(ignoringOtherApps: true)
        })
    }

    private var pendingRedirect = ""

    func cancelSignIn() { receiver?.cancel(); signIn = .idle }

    private func exchange(code: String, verifier: String, redirect: String, client: GoogleClient) async {
        do {
            let o = try await tokenCall(["grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                                         "redirect_uri": redirect, "client_id": client.clientID, "client_secret": client.clientSecret])
            guard let refresh = o["refresh_token"] as? String, let access = o["access_token"] as? String else { throw GoogleError.http(0, "no refresh token") }
            var email = (o["id_token"] as? String).flatMap(GoogleOAuth.email(idToken:))
            if email == nil, let u = try? await get("https://openidconnect.googleapis.com/v1/userinfo", token: access) { email = u["email"] as? String }
            guard let mail = email else { throw GoogleError.http(0, "no email") }
            let scopes = ((o["scope"] as? String) ?? "").split(separator: " ").map(String.init)
            accounts = GoogleAccount.upsert(accounts, GoogleAccount(email: mail, refreshToken: refresh, scopes: scopes))
            tokens[mail] = (access, Date().addingTimeInterval(Double((o["expires_in"] as? Int) ?? 3600) - 60))
            lastError[mail] = nil
            save()
            signIn = .idle
            UsageLog.log("google_connect")
            await refreshAll()
        } catch {
            signIn = .failed(error.localizedDescription)
            let code = Analytics.errorCode(error)                                      // 0.19.0 (S4)
            AnalyticsTracker.onMain { AnalyticsTracker.shared.error("google", code, provider: "google") }
        }
    }

    /// Forgets the account here and revokes its token at Google (the PM can also do it in his Google account).
    func remove(_ email: String) {
        guard let a = accounts.first(where: { $0.email == email }) else { return }
        accounts.removeAll { $0.email == email }
        tokens[email] = nil
        calendars.removeAll { $0.account == email }
        events.removeAll { $0.account == email }
        save()
        var r = URLRequest(url: URL(string: "https://oauth2.googleapis.com/revoke")!)
        r.httpMethod = "POST"; r.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        r.httpBody = GoogleOAuth.form(["token": a.refreshToken])
        URLSession.shared.dataTask(with: r).resume()
        CalendarService.shared.refresh()
    }

    // MARK: tokens and calls

    /// Also used by PacenoteAccount (B7) for the one-off code exchange of signing in.
    func tokenCall(_ form: [String: String]) async throws -> [String: Any] {
        var r = URLRequest(url: URL(string: GoogleOAuth.tokenEndpoint)!)
        r.httpMethod = "POST"; r.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        r.httpBody = GoogleOAuth.form(form)
        let (d, resp) = try await URLSession.shared.data(for: r)
        let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] ?? [:]
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard code == 200 else { throw GoogleError.http(code, (o["error_description"] as? String) ?? (o["error"] as? String) ?? "") }
        return o
    }

    func accessToken(_ email: String) async throws -> String {
        if let (t, exp) = tokens[email], exp > Date() { return t }
        guard let a = accounts.first(where: { $0.email == email }) else { throw GoogleError.noAccount }
        // PB-164: the client file is read off the main thread (the Day screen and the timers renew the sign-in here)
        guard let client = await Task.detached(operation: { GoogleClientConfig.load() }).value else { throw GoogleError.noClient }
        do {
            let o = try await tokenCall(["grant_type": "refresh_token", "refresh_token": a.refreshToken,
                                         "client_id": client.clientID, "client_secret": client.clientSecret])
            guard let t = o["access_token"] as? String else { throw GoogleError.http(0, "no token") }
            tokens[email] = (t, Date().addingTimeInterval(Double((o["expires_in"] as? Int) ?? 3600) - 60))
            lastError[email] = nil
            return t
        } catch GoogleError.http(400, let m) {
            lastError[email] = L("google.err.signInAgain")      // invalid_grant: revoked or expired
            throw GoogleError.http(400, m)
        }
    }

    nonisolated func get(_ url: String, token: String) async throws -> [String: Any] {
        var r = URLRequest(url: URL(string: url)!)
        r.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        r.timeoutInterval = 30
        let (d, resp) = try await URLSession.shared.data(for: r)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] ?? [:]
        guard code == 200 else { throw GoogleError.http(code, ((o["error"] as? [String: Any])?["message"] as? String) ?? "") }
        return o
    }

    private func call(_ email: String, _ url: String) async throws -> [String: Any] {
        try await get(url, token: try await accessToken(email))
    }

    private static func q(_ s: String) -> String { s.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed.subtracting(CharacterSet(charactersIn: "&=+?#@"))) ?? s }

    // MARK: calendars

    func isOn(_ c: GoogleCalendarInfo) -> Bool { c.primary ? !off.contains(c.id) : on.contains(c.id) }
    func setOn(_ c: GoogleCalendarInfo, _ v: Bool) {
        if c.primary { if v { off.remove(c.id) } else { off.insert(c.id) } } else { if v { on.insert(c.id) } else { on.remove(c.id) } }
    }

    func refreshAll() async {
        await refreshCalendars()
        await refreshEvents()
    }

    func refreshCalendars() async {
        var all: [GoogleCalendarInfo] = []
        for a in accounts where a.has(GoogleScopes.calendar) {
            do {
                let o = try await call(a.email, "https://www.googleapis.com/calendar/v3/users/me/calendarList?minAccessRole=reader&maxResults=250")
                for c in (o["items"] as? [[String: Any]]) ?? [] {
                    guard let id = c["id"] as? String else { continue }
                    all.append(GoogleCalendarInfo(account: a.email, calendarID: id, title: (c["summaryOverride"] as? String) ?? (c["summary"] as? String) ?? id,
                                                  color: (c["backgroundColor"] as? String) ?? "#4285F4", primary: (c["primary"] as? Bool) == true))
                }
            } catch { lastError[a.email] = error.localizedDescription }
        }
        calendars = all.sorted { ($0.account, $0.primary ? 0 : 1, $0.title) < ($1.account, $1.primary ? 0 : 1, $1.title) }
    }

    /// From 3 h ago to 36 h ahead, the same window as EventKit. CalendarService merges and drops the doubles.
    func refreshEvents() async {
        let now = Date()
        events = await fetch(from: now.addingTimeInterval(-3 * 3600), to: now.addingTimeInterval(36 * 3600))
        CalendarService.shared.refresh()
    }

    func fetch(from: Date, to: Date) async -> [CalendarService.CalEvent] { await fetchChecked(from: from, to: to).events }

    /// PB-384: the accounts that read calendars (each has at least its primary calendar once its list is read).
    var calendarAccounts: [String] { accounts.filter { $0.has(GoogleScopes.calendar) }.map(\.email) }

    /// The same, and whether every calendar answered: the Day screen keeps the week it has when one did not (offline).
    /// PB-384: a busy calendar over the phone's 7 days can hold more than one page of 250; the next pages are read too
    /// (at most 4 in all, ordered by start, so what is cut is the farthest).
    func fetchChecked(from: Date, to: Date) async -> (events: [CalendarService.CalEvent], complete: Bool) {
        let f = ISO8601DateFormatter()
        var out: [CalendarService.CalEvent] = [], complete = true
        for c in calendars where isOn(c) {
            let url = "https://www.googleapis.com/calendar/v3/calendars/\(Self.q(c.calendarID))/events?singleEvents=true&orderBy=startTime&maxResults=250"
                + "&timeMin=\(Self.q(f.string(from: from)))&timeMax=\(Self.q(f.string(from: to)))"
            var page: String?, pages = 0
            repeat {
                guard let o = try? await call(c.account, url + (page.map { "&pageToken=" + Self.q($0) } ?? "")) else { complete = false; break }
                for item in (o["items"] as? [[String: Any]]) ?? [] {
                    guard let e = GoogleEvent.parse(item), !e.allDay, !e.cancelled, !e.declined else { continue }
                    out.append(Self.calEvent(e, calendar: c))
                }
                page = o["nextPageToken"] as? String
                pages += 1
            } while page != nil && pages < 4
        }
        return (out.sorted { $0.start < $1.start }, complete)
    }

    static func calEvent(_ e: GoogleEvent, calendar c: GoogleCalendarInfo) -> CalendarService.CalEvent {
        let names = e.attendees.compactMap { a -> String? in
            if !a.name.isEmpty { return a.name }
            let local = a.email.components(separatedBy: "@").first ?? ""
            let parts = local.split(whereSeparator: { ".-_".contains($0) }).map { $0.prefix(1).uppercased() + $0.dropFirst() }
            return parts.isEmpty ? nil : parts.joined(separator: " ")
        }
        var ev = CalendarService.CalEvent(
            id: CallCalendarEventID.google(eventID: e.id, start: e.start),     // PB-145: the id a host app uses too
            seriesKey: e.recurring ? "cal:" + e.uid : "title:" + StartCallModel.slugify(e.title),
            title: e.title.isEmpty ? L("cal.untitled") : e.title, start: e.start, end: e.end,
            calendar: c.title, account: c.account, color: NSColor(hex: c.color) ?? .systemBlue, attendees: names,
            link: e.link ?? CalendarService.meetingLink(in: [e.location, e.description].joined(separator: " ")),
            recurring: e.recurring, emails: e.attendees.map { $0.email }.filter { $0.contains("@") })
        ev.uid = e.uid
        ev.attachments = e.attachments.map { $0.url }
        ev.meetCode = e.meetCode
        ev.calKeys = [TeamCalendar.googleKey(c.id)]      // PB-115: which calendar, for Show to my team lead
        return ev
    }

    // MARK: links in the call context

    /// Reads the Google links of a text through the connected accounts (the first one that can open each) and writes
    /// each as Markdown into `folder`. Returns the files and a line per link that could not be read.
    /// PB-116: `notNative` holds the ids of Docs, Sheets and Slides links that the APIs refused as not native (an uploaded
    /// Word, Excel, PowerPoint or PDF file opened in Drive); such a link is read from its Picker download when there is one.
    func readLinks(in text: String, extra: [String] = [], folder: String) async -> (files: [(GoogleLink, String)], problems: [String], notNative: Set<String>) {
        let links = GoogleLink.find(in: ([text] + extra).joined(separator: "\n"))
        guard !links.isEmpty, !accounts.isEmpty else { return ([], [], []) }
        try? FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)
        var files: [(GoogleLink, String)] = [], problems: [String] = [], notNative: Set<String> = []
        for l in links {
            // 0.10.0 (Meeting Sheet, Google Picker): a Drive file the PM confirmed in Google Picker is already on this Mac
            if l.kind == .file, let p = GoogleDriveCopy.existing(in: folder, id: l.id) { files.append((l, p)); continue }
            var got: String?, last = ""
            for a in accounts where a.has(GoogleScopes.files) {
                // the token first: its invalid_grant is a 400 too, and an expired account is not "not native"
                do { _ = try await accessToken(a.email) } catch { last = error.localizedDescription; continue }
                do { got = try await read(l, account: a.email); break } catch {
                    last = error.localizedDescription
                    if case GoogleError.http(let c, _) = error, GoogleDriveCopy.notNative(status: c) { notNative.insert(l.id) }
                }
            }
            if got == nil, let p = GoogleDriveCopy.existing(in: folder, id: l.id) { files.append((l, p)); continue }   // PB-116
            guard let body = got else { problems.append(l.url + ": " + (last.isEmpty ? L("google.err.noAccount") : last)); continue }
            let path = (folder as NSString).appendingPathComponent("google-\(l.kind.rawValue)-\(l.id.prefix(16)).md")
            let head = "<!-- Read from Google (\(l.url)) at \(ISO8601DateFormatter().string(from: Date())). Pacenote keeps this copy on this Mac. -->\n"
            // PB-116 (review 10): every link ends in files or problems, so none stays "pending"
            if (try? (head + body).write(toFile: path, atomically: true, encoding: .utf8)) != nil { files.append((l, path)) }
            else { problems.append(l.url + ": " + L("google.err.copyWrite")) }
        }
        return (files, problems, notNative)
    }

    /// `title`: the name to show instead of the file's own (a temporary converted copy shows its original's name).
    func read(_ l: GoogleLink, account: String, title: String? = nil) async throws -> String {
        switch l.kind {
        case .doc:
            return GoogleText.doc(try await call(account, "https://docs.googleapis.com/v1/documents/\(l.id)?includeTabsContent=true"))
        case .slides:
            return GoogleText.slides(try await call(account, "https://slides.googleapis.com/v1/presentations/\(l.id)"))
        case .sheet:
            // round 3 (owner 26.11): a hidden sheet is skipped, never read, and counted
            let meta = try await call(account, "https://sheets.googleapis.com/v4/spreadsheets/\(l.id)?fields="
                                      + Self.q("properties.title,sheets.properties(title,hidden)"))
            let (titles, hidden) = GoogleText.visibleTitles(meta)
            var ranges: [[String: Any]] = []
            if !titles.isEmpty {
                let q = titles.prefix(20).map { "ranges=" + Self.q("'" + $0.replacingOccurrences(of: "'", with: "''") + "'") }.joined(separator: "&")
                ranges = (try await call(account, "https://sheets.googleapis.com/v4/spreadsheets/\(l.id)/values:batchGet?" + q)["valueRanges"] as? [[String: Any]]) ?? []
            }
            return GoogleText.sheet(title: title ?? ((meta["properties"] as? [String: Any])?["title"] as? String) ?? "Google Sheet",
                                    ranges: ranges, totalSheets: titles.count, hiddenSkipped: hidden)
        case .file:
            throw GoogleError.noAccess(L("google.err.fileKind"))
        }
    }

    // MARK: a Drive file confirmed in Google Picker

    /// 0.10.0 (Meeting Sheet, Google Picker): downloads one Drive file the PM confirmed in Google Picker (drive.file
    /// covers exactly that file) and keeps its text in `folder` as google-file-<id16>.md. Returns the local path.
    /// PB-116: an uploaded file (Word, Excel, PowerPoint, PDF, CSV) is downloaded as it is (files.get alt=media) to a
    /// temporary folder, parsed on this Mac (sheet/readers.py) and deleted; a native Google file is read through its API
    /// (every tab, every sheet) and kept as Markdown. Round 3 (owner 26.11): an old Excel .xls is the one exception,
    /// read through a temporary Google Sheets copy deleted at once (readConverted); nothing else is copied or
    /// converted in the PM's Drive.
    func downloadDriveFile(id: String, account: String, folder: String, mimeType: String = "", name: String = "") async throws -> String {
        let token = try await accessToken(account)
        var mime = mimeType, title = name
        if mime.isEmpty || title.isEmpty {
            let m = try await get("https://www.googleapis.com/drive/v3/files/\(id)?fields=id,name,mimeType&supportsAllDrives=true", token: token)
            if mime.isEmpty { mime = (m["mimeType"] as? String) ?? "" }
            if title.isEmpty { title = (m["name"] as? String) ?? "" }
        }
        if let kind = GoogleDriveCopy.native(mime) {
            let body = try await read(GoogleLink(kind: kind, id: id, url: ""), account: account)
            try FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)
            let path = (folder as NSString).appendingPathComponent(GoogleDriveCopy.fileName(id: id, mimeType: mime, name: title))
            try body.write(toFile: path, atomically: true, encoding: .utf8)
            UsageLog.log("google_picker_copy")
            return path
        }
        if GoogleDriveCopy.needsConversion(mimeType: mime, name: title) {
            let body = try await readConverted(id: id, account: account, token: token, name: title)
            try FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)
            let path = (folder as NSString).appendingPathComponent(GoogleDriveCopy.textName(id: id))
            try body.write(toFile: path, atomically: true, encoding: .utf8)
            UsageLog.log("google_picker_copy")
            return path
        }
        var r = URLRequest(url: URL(string: GoogleDriveCopy.downloadURL(id: id, mimeType: mime))!)
        r.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        r.timeoutInterval = 120
        // PB-116: an ephemeral session, so the original is never kept in the shared URL cache on disk
        let session = URLSession(configuration: .ephemeral)
        defer { session.finishTasksAndInvalidate() }
        let (d, resp) = try await session.data(for: r)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard code == 200 else {
            let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] ?? [:]
            throw GoogleError.http(code, ((o["error"] as? [String: Any])?["message"] as? String) ?? "")
        }
        // PB-116 (owner, 26.11): the original goes only to a temporary owner-only folder, is parsed there and deleted
        // (also on an error or a cancel); only its text copy stays in `folder`. A quit in the middle: sweepDownloads.
        let tmp = try GoogleDriveCopy.makeTempFolder(root: Self.downloadRoot)
        defer { try? FileManager.default.removeItem(atPath: tmp) }
        let src = (tmp as NSString).appendingPathComponent(GoogleDriveCopy.fileName(id: id, mimeType: mime, name: title))
        try d.write(to: URL(fileURLWithPath: src), options: .atomic)
        try FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)
        let path = (folder as NSString).appendingPathComponent(GoogleDriveCopy.textName(id: id))
        let res = try await Self.extract(src: src, out: path)
        guard (res.json?["ok"] as? Bool) == true, FileManager.default.fileExists(atPath: path) else {
            throw GoogleError.noAccess((res.json?["error"] as? String) ?? (res.text.isEmpty ? L("py.failed") : res.text))
        }
        UsageLog.log("google_picker_copy")
        return path
    }

    /// Round 3 (owner 26.11): an old .xls through a temporary Google Sheets copy (GoogleDriveTemp): copied, read through
    /// the Sheets API (hidden sheets skipped) and deleted on every path. The original is only read by files.copy.
    /// Google refusing the copy or its read (no drive.file on the account, a file Google cannot open): "save as .xlsx".
    private func readConverted(id: String, account: String, token: String, name: String) async throws -> String {
        do {
            return try await GoogleDriveTemp.withCopy(create: {
                let o = try await self.send("POST", GoogleDriveTemp.copyURL(id: id), token: token,
                                            json: GoogleDriveTemp.copyBody(name: name, now: Date()))
                guard let copy = o["id"] as? String else { throw GoogleError.http(0, "no copy id") }
                return copy
            }, delete: { copy in
                do { _ = try await self.send("DELETE", GoogleDriveTemp.deleteURL(id: copy), token: token) }
                catch { NSLog("PB-116 temp copy delete failed, the sweep retries: \(GoogleError.logCode(error))") }
            }, body: { copy in
                try await self.read(GoogleLink(kind: .sheet, id: copy, url: ""), account: account, title: name.isEmpty ? nil : name)
            })
        } catch GoogleError.http(let code, _) where [400, 403, 404].contains(code) {   // a refusal; 429 and 5xx stay as they are
            NSLog("PB-116 xls conversion failed: HTTP \(code)")   // the code only: Google's message can name the file
            throw GoogleError.noAccess(L("google.err.xlsConvert"))
        }
    }

    /// Round 3: deletes this app's tagged temporary copies older than 15 minutes (a quit or a crash in the middle of a
    /// conversion), for every account with drive.file. App start (once the accounts are loaded) and each preparation.
    func sweepTempCopies() async {
        for a in accounts where a.has(GoogleScopes.export) {
            guard let token = try? await accessToken(a.email),
                  let o = try? await get(GoogleDriveTemp.listURL(now: Date()), token: token) else { continue }
            for copy in GoogleDriveTemp.stale((o["files"] as? [[String: Any]]) ?? [], now: Date()) {
                do { _ = try await send("DELETE", GoogleDriveTemp.deleteURL(id: copy), token: token) }
                catch { NSLog("PB-116 temp copy sweep delete failed: \(GoogleError.logCode(error))") }
            }
        }
    }

    /// A Drive call with a method and an optional JSON body; any 2xx is fine (files.delete answers 204, no body).
    nonisolated func send(_ method: String, _ url: String, token: String, json: [String: Any]? = nil) async throws -> [String: Any] {
        var r = URLRequest(url: URL(string: url)!)
        r.httpMethod = method
        r.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        r.timeoutInterval = 60
        if let j = json {
            r.httpBody = try JSONSerialization.data(withJSONObject: j)
            r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let (d, resp) = try await URLSession.shared.data(for: r)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] ?? [:]
        guard (200..<300).contains(code) else { throw GoogleError.http(code, ((o["error"] as? [String: Any])?["message"] as? String) ?? "") }
        return o
    }

    /// PB-116: where a Drive download waits for its parse, <app support>/drive-downloads/<uuid> (0700, never synced).
    static var downloadRoot: String { AppPaths.support.appendingPathComponent("drive-downloads").path }

    /// PB-116: removes leftover downloads (the app quit or crashed in the middle). App start and quit.
    static func sweepDownloads() { GoogleDriveCopy.sweep(root: downloadRoot) }

    /// The sidecar's `sheet extract`: the download's text into `out`, the download deleted in any case.
    private static func extract(src: String, out: String) async throws -> SheetCLI.Result {
        if SheetShots.active { throw GoogleError.noAccess(L("py.failed")) }
        return await withCheckedContinuation { c in
            SheetCLI.run("extract", args: ["--src", src, "--out", out]) { c.resume(returning: $0) }
        }
    }

    // MARK: export

    /// Uploads Word data as a new Google Doc in the account's Drive (My Drive root). Returns the doc's link.
    func exportDoc(_ docx: Data, title: String, account: String) async throws -> String {
        let token = try await accessToken(account)
        let boundary = "pacenote-" + GoogleOAuth.randomString(8)
        var r = URLRequest(url: URL(string: "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,webViewLink")!)
        r.httpMethod = "POST"
        r.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        r.setValue("multipart/related; boundary=" + boundary, forHTTPHeaderField: "Content-Type")
        r.httpBody = DriveUpload.body(name: title, convertTo: "application/vnd.google-apps.document", media: docx,
                                      mediaType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document", boundary: boundary)
        let (d, resp) = try await URLSession.shared.data(for: r)
        let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] ?? [:]
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard code == 200, let link = o["webViewLink"] as? String else {
            let ec = Analytics.errorCode(status: code == 200 ? nil : code)      // S5: error export, the HTTP status as a code
            AnalyticsTracker.onMain { AnalyticsTracker.shared.error("export", ec, provider: "google") }
            throw GoogleError.http(code, ((o["error"] as? [String: Any])?["message"] as? String) ?? "")
        }
        UsageLog.log("google_export")
        return link
    }

    // MARK: Meet

    struct MeetResult { var participants: [String]; var transcript: String; var account: String; var started: Date
        var spoken: [MeetSpeakers.Spoken] = []   // 0.9.4: who spoke when (Meet transcript entries), to name the voices
    }

    enum MeetFound { case none, one(MeetResult), ask([MeetPick.Conference]) }

    /// The Google Meet record of a call: by its meeting code when it is known, otherwise only a conference that can be
    /// no other meeting (MeetPick); `ask` when it is not clear. Participants always; the transcript only when someone
    /// turned it on in Meet.
    func meet(code: String?, start: Date, end: Date) async throws -> MeetFound {
        let f = ISO8601DateFormatter()
        let known = !(code ?? "").isEmpty
        var found: [MeetPick.Conference] = [], lastErr: Error?
        for a in accounts where a.has(GoogleScopes.meet) {
            do {
                var filter = "start_time>=\"\(f.string(from: start.addingTimeInterval(-3600)))\" AND start_time<=\"\(f.string(from: end))\""
                if known, let c = code { filter = "space.meeting_code=\"\(c)\" AND " + filter }
                let o = try await call(a.email, "https://meet.googleapis.com/v2/conferenceRecords?pageSize=100&filter=" + Self.q(filter))
                found += MeetPick.conferences((o["conferenceRecords"] as? [[String: Any]]) ?? [], account: a.email)
            } catch { lastErr = error }
        }
        switch MeetPick.choose(found, byCode: known, start: start, end: end, complete: lastErr == nil) {
        case .none: if let e = lastErr { throw e }; return .none
        case .one(let c): return .one(try await meet(c))
        case .ask(let list): return .ask(list)
        }
    }

    /// The record of one conference, through the first account that can read it.
    func meet(_ c: MeetPick.Conference) async throws -> MeetResult {
        var lastErr: Error = GoogleError.http(0, "")
        for email in c.accounts {
            do {
                let names = try await meetNames(c, email)
                var text = "", spoken: [MeetSpeakers.Spoken] = []
                let ts = try await call(email, "https://meet.googleapis.com/v2/\(c.name)/transcripts")
                if let tr = ((ts["transcripts"] as? [[String: Any]]) ?? []).first?["name"] as? String {
                    var entries: [[String: Any]] = [], page = ""
                    for _ in 0..<40 {
                        let e = try await call(email, "https://meet.googleapis.com/v2/\(tr)/entries?pageSize=100" + (page.isEmpty ? "" : "&pageToken=" + Self.q(page)))
                        entries += (e["transcriptEntries"] as? [[String: Any]]) ?? []
                        page = (e["nextPageToken"] as? String) ?? ""
                        if page.isEmpty { break }
                    }
                    text = GoogleMeetText.transcript(entries: entries, names: names, start: c.start)
                    spoken = MeetSpeakers.spoken(entries: entries, names: names)
                }
                return MeetResult(participants: Self.people(names), transcript: text, account: email, started: c.start, spoken: spoken)
            } catch { lastErr = error }
        }
        throw lastErr
    }

    /// Who was there, for the question which meeting it was; empty when it cannot be read.
    func meetPeople(_ c: MeetPick.Conference) async -> [String] {
        for email in c.accounts { if let n = try? await meetNames(c, email) { return Self.people(n) } }
        return []
    }

    private func meetNames(_ c: MeetPick.Conference, _ email: String) async throws -> [String: String] {
        let ps = try await call(email, "https://meet.googleapis.com/v2/\(c.name)/participants?pageSize=100")
        var names: [String: String] = [:]
        for p in (ps["participants"] as? [[String: Any]]) ?? [] { if let n = p["name"] as? String { names[n] = GoogleMeetText.name(p) } }
        return names
    }

    private static func people(_ names: [String: String]) -> [String] { Array(Set(names.values)).filter { $0 != "?" }.sorted() }
}

extension NSColor {
    convenience init?(hex: String) {
        var s = hex.trimmingCharacters(in: .whitespaces)
        if s.hasPrefix("#") { s.removeFirst() }
        guard s.count == 6, let v = Int(s, radix: 16) else { return nil }
        self.init(srgbRed: CGFloat((v >> 16) & 0xFF) / 255, green: CGFloat((v >> 8) & 0xFF) / 255, blue: CGFloat(v & 0xFF) / 255, alpha: 1)
    }
}
