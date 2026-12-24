import AppKit
import LiveTipsCore
import SwiftUI
import UserNotifications

/// 0.10.0 (AI chain, owner 12.11): the limit status icon on Home (top bar) and in the tips window header. Red octagon:
/// an AI the current jobs chose or use is at a limit or out; orange triangle: >= 95% of an account used or <= $1 left
/// of an API's monthly spending limit; a neutral chip otherwise. The popover lists every connected AI with the jobs it
/// does now, its status and its usage (LiveTipsCore/AIChain.swift, AIStatus). Usage: the accounts' own reports
/// (state/ai-accounts.json from Claude Code's rate_limit_event and the rate_limits of each Codex run's own session log,
/// with the reset time of the last limit error; the newest rate_limits line of Codex's session logs of the last 6 hours
/// as a seed), the APIs from Settings > AI > Spending limits and the spend ledger. 0.10.0 (status fix): the healthy
/// state reads "OK", never "working" (the PM read it as a job in progress); the state is recomputed at launch and
/// every 3 minutes, so a reached limit shows from the start and clears itself at its reset time.
@MainActor
final class AIStatusModel: ObservableObject {
    static let shared = AIStatusModel()

    struct RowText: Identifiable, Equatable {
        var id: String
        var name: String
        var jobs: String
        var status: String
        var usage: String
        var state: String
    }

    @Published private(set) var level: AIStatus.Level = .ok
    @Published private(set) var rows: [RowText] = []
    @Published private(set) var recent: [String] = []          // switches of the last hour, newest first
    /// PB-97: the API keys that were rejected (401 or 403) and the status (0: unknown). Home, Settings > AI and the
    /// menu bar icon show them; a change moves the jobs off a rejected key (AIRoute.autoAssign).
    @Published private(set) var rejected: [String: Int] = [:]
    /// PB-132: the AIs out for no credit or quota (in the order of Settings > AI) and the warnings for the notes and
    /// the tips (Get ready, the menu bar panel and its dot, Settings > AI).
    @Published private(set) var noCredit: [String] = []
    @Published private(set) var creditWarnings: [AICredit.Warning] = []
    private var lastRefresh = Date.distantPast
    private var refreshInFlight = false
    private let ioQueue = DispatchQueue(label: "pacenote.aistatus.io", qos: .utility)
    private nonisolated(unsafe) static var codexCache: (at: Date, usage: AIAccountUsage.Usage?)?
    static var shot: (level: AIStatus.Level, rows: [RowText], recent: [String])?   // offscreen pictures only

    private var timer: Timer?

    /// At launch: the status from the saved limit reports and out states, then every 3 minutes.
    func start() {
        refresh(force: true)
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 180, repeats: true) { _ in let span = ActionTrail.span(UITimerPolicy.tickName("ai_status_force")); defer { span.end() }
            MainActor.assumeIsolated { AIStatusModel.shared.refresh(force: true) }
        }
    }

    var title: String { L(level == .out ? "ai.status.title.out" : level == .warn ? "ai.status.title.warn" : "ai.status.title.ok") }

    /// A line with its variables localized: a value that is an i18n key ("ai.reason.limit") or a comma list of keys.
    nonisolated static func text(_ l: AIStatus.Line) -> String {
        var vars: [String: String] = [:]
        for (k, v) in l.vars {
            vars[k] = v.hasPrefix("ai.") ? v.split(separator: ",").map { L(String($0)) }.joined(separator: ", ") : v
        }
        return L(l.key, vars)
    }

    func refresh(force: Bool = false) {
        if let s = Self.shot { level = s.level; rows = s.rows; recent = s.recent; rejected = [:]; return }
        guard !refreshInFlight else { return }
        guard force || Date().timeIntervalSince(lastRefresh) >= 4 else { return }
        refreshInFlight = true
        lastRefresh = Date()

        // Snapshot MainActor-only state before leaving the main thread.
        let prep = PrepRunner.shared
        let claudeLoggedIn = prep.loggedIn
        let codexSignedIn = CodexAccount.shared.signedIn
        let hasAPIKey = prep.hasAPIKey
        let hasOpenAIKey = prep.hasOpenAIKey
        let hasGeminiKey = prep.hasGeminiKey
        let seenKey = "aiSwitchSeen"
        let seen = UserDefaults.standard.double(forKey: seenKey)

        ioQueue.async {
            let rawCfg = AppConfig.load(from: AppPaths.config)
            let appRoot = rawCfg.effectiveAppRoot(appSupport: AppPaths.support.path)
            let stateDir = (appRoot as NSString).appendingPathComponent("state")
            let routesPath = (stateDir as NSString).appendingPathComponent("ai-routes.json")
            let accountsPath = (stateDir as NSString).appendingPathComponent("ai-accounts.json")
            let switchesPath = (stateDir as NSString).appendingPathComponent("ai-switches.jsonl")
            let ledgerPath = (stateDir as NSString).appendingPathComponent("spend-ledger.jsonl")

            let routesRaw = AIRoute.readFromDisk(statePath: routesPath)
            let econ = Economy.isOn(stateDir: stateDir)
            let localModels = LocalLLM.downloaded()
            let claudePath = PrepRunner.findClaudePath()
            let codexPath = CodexAccount.findCLIPath()
            AIRouteCache.shared.updateRoutes(routesRaw)
            AIRouteCache.shared.updateEconomy(econ)
            AIRouteCache.shared.updateLocalModels(localModels)
            AIRouteCache.shared.updateCLI(claude: claudePath, codex: codexPath)

            let rej = AIKeyRejected.parse(routesRaw)
            let outs = AIOut.parse(routesRaw)
            let c = AIRoute.effective(rawCfg)

            var connectedSet = Set<String>()
            if claudePath != nil && claudeLoggedIn != false { connectedSet.insert(AIRoute.code) }
            if codexPath != nil && codexSignedIn != false { connectedSet.insert(AIRoute.codex) }
            if hasAPIKey { connectedSet.insert(AIRoute.api) }
            if hasOpenAIKey { connectedSet.insert(AIRoute.openai) }
            if hasGeminiKey { connectedSet.insert(AIRoute.gemini) }
            if !localModels.isEmpty { connectedSet.insert(AIRoute.local) }

            var confirmedRaw = Set<String>()
            if claudePath != nil && claudeLoggedIn == true { confirmedRaw.insert(AIRoute.code) }
            if codexPath != nil && codexSignedIn == true { confirmedRaw.insert(AIRoute.codex) }
            if hasAPIKey { confirmedRaw.insert(AIRoute.api) }
            if hasOpenAIKey { confirmedRaw.insert(AIRoute.openai) }
            if hasGeminiKey { confirmedRaw.insert(AIRoute.gemini) }
            if !localModels.isEmpty { confirmedRaw.insert(AIRoute.local) }
            let confirmedSet = AIKeyRejected.usable(confirmedRaw, rejected: rej)

            let connected = AIChain.normalized(c.ai.chain).map { $0.route }.filter { connectedSet.contains($0) }

            var accounts: [String: AIAccountUsage.Usage] = [:]
            if let d = FileManager.default.contents(atPath: accountsPath),
               let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any] { accounts = AIAccountUsage.parseFile(o) }
            if let cx = Self.codexSessionUsage(), (accounts["codex"]?.at ?? 0) < cx.at {
                accounts["codex"] = cx
                AIRoute.noteAccountUsage(AIRoute.codex, cx)
            }

            // PB-341: the current file from the last offset plus the month's archives, not the whole ledger every 4 s
            let spend = AIUsageLedger.monthSpend(path: ledgerPath, month: ProviderLimits.month())
            var limits: [String: Double] = [:]
            for p in AIUsage.providers { limits[p] = c.providerBudgets[p].monthlyUSD }

            let now = Date().timeIntervalSince1970
            let input = AIStatus.Input(connected: connected, chosen: ["tips": c.ai.tips, "prep": c.ai.prep, "after": c.ai.after],
                                       chain: c.ai.chain, auto: c.ai.autoSwitch, out: outs, accounts: accounts,
                                       spend: spend, limits: limits, now: now)
            let rs = AIStatus.rows(input)
            let newLevel = AIStatus.level(rs)
            let nc = AICredit.outRoutes(outs, order: AIChain.defaultOrder, now: now).filter { connectedSet.contains($0) }
            let cw = AICredit.warnings(chosen: ["tips": c.ai.tips, "after": c.ai.after], chain: c.ai.chain, connected: confirmedSet,
                                       auto: c.ai.autoSwitch, out: outs, rejected: Set(rej.keys),
                                       capped: AIStatus.cappedRoutes(input), now: now)
            let rowTexts = rs.map { r in
                let updated = r.updatedAt.map { L("ai.status.updated", ["time": AIStatus.when($0, now: now)]) }
                return RowText(id: r.route, name: AIRoute.name(r.route), jobs: AIStatus.jobsLines(r).map(Self.text).joined(separator: "; "),
                               status: Self.text(r.status), usage: ([r.usage] + r.usageMore).map(Self.text).joined(separator: "; ") + (updated.map { " · " + $0 } ?? ""),
                               state: "\(r.state)")
            }
            let (recentList, newSeen, toNotify) = Self.readRecentSwitches(path: switchesPath, seen: seen, now: now)

            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    let span = ActionTrail.span("ai_status.apply")      // PB-264
                    defer { span.end() }
                    self.refreshInFlight = false
                    SpendWatch.updateMonthSpend(spend)
                    if rej != self.rejected {
                        self.rejected = rej
                        AIRoute.autoAssign()        // PB-97: the jobs leave a rejected key
                    }
                    self.level = newLevel
                    if nc != self.noCredit { self.noCredit = nc }
                    if cw != self.creditWarnings { self.creditWarnings = cw }
                    self.rows = rowTexts
                    self.recent = recentList
                    if let ns = newSeen { UserDefaults.standard.set(ns, forKey: seenKey) }
                    for msg in toNotify { self.notify(msg) }
                }
            }
        }
    }

    /// The switches of the last hour from state/ai-switches.jsonl, read off the main thread.
    private nonisolated static func readRecentSwitches(path: String, seen: Double, now: Double) -> ([String], Double?, [String]) {
        guard let t = try? String(contentsOfFile: path, encoding: .utf8) else { return ([], nil, []) }
        var out: [String] = [], newest = seen, toNotify: [String] = []
        for line in t.split(separator: "\n").suffix(30).reversed() {
            guard let o = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any],
                  let at = (o["at"] as? NSNumber)?.doubleValue, now - at < 3600 else { continue }
            let job = (o["job"] as? String) ?? ""
            let jobKey = job.hasPrefix("prep") ? "prep" : (job == "tips" || job == "live" || job == "agent") ? "tips" : "after"
            let text = L("ai.status.switched", ["job": L("ai.status.job." + jobKey), "from": AIRoute.name((o["from"] as? String) ?? ""),
                                                "to": AIRoute.name((o["to"] as? String) ?? ""), "reason": L("ai.reason." + ((o["reason"] as? String) ?? "error")),
                                                "time": AIStatus.hhmm(at)])
            out.append(text)
            if at > seen {
                newest = max(newest, at)
                if jobKey == "after" && seen > 0 { toNotify.append(text) }
            }
        }
        let updatedSeen: Double? = (newest > seen || seen == 0) ? max(newest, now) : nil
        return (Array(out.prefix(5)), updatedSeen, toNotify)
    }

    private func notify(_ text: String) {
        let n = UNMutableNotificationContent()
        n.title = L("ai.status.switchedTitle")
        n.body = text
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "pn-ai-switch-" + UUID().uuidString, content: n, trigger: nil))
    }

    /// Codex's own session logs (~/.codex/sessions) carry `rate_limits` in their token_count events.
    private nonisolated static func codexSessionUsage() -> AIAccountUsage.Usage? {
        if let c = codexCache, Date().timeIntervalSince(c.at) < 60 { return c.usage }
        var result: AIAccountUsage.Usage?
        let root = NSHomeDirectory() + "/.codex/sessions"
        let fm = FileManager.default
        var newest: (path: String, at: Date)?
        if let e = fm.enumerator(atPath: root) {
            for case let rel as String in e where rel.hasSuffix(".jsonl") {
                let p = root + "/" + rel
                if let m = (try? fm.attributesOfItem(atPath: p))?[.modificationDate] as? Date, Date().timeIntervalSince(m) < 6 * 3600,
                   newest == nil || m > newest!.at { newest = (p, m) }
            }
        }
        if let n = newest, let h = FileHandle(forReadingAtPath: n.path) {
            let size = (try? h.seekToEnd()) ?? 0
            try? h.seek(toOffset: size > 262_144 ? size - 262_144 : 0)
            let data = (try? h.readToEnd()) ?? Data()
            try? h.close()
            let text = String(decoding: data, as: UTF8.self)
            for line in text.split(separator: "\n").reversed() where line.contains("\"rate_limits\"") {
                guard let o = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any],
                      let rl = ((o["payload"] as? [String: Any])?["rate_limits"] ?? o["rate_limits"]) as? [String: Any],
                      let u = AIAccountUsage.fromCodex(rl, now: n.at.timeIntervalSince1970) else { continue }
                result = u
                break
            }
        }
        codexCache = (Date(), result)
        return result
    }

    /// For the tips window (LiveTips.setState({ai: ...})).
    func windowState() -> [String: Any] {
        refresh()
        return ["level": level.rawValue, "title": title, "head": L("ai.status.head"),
                "rows": rows.map { ["name": $0.name, "jobs": $0.jobs, "status": $0.status, "usage": $0.usage, "state": $0.state] },
                "recent": recent]
    }
}

/// The icon and its popover (Home's top bar). Hover or click shows the list.
struct AIStatusIcon: View {
    @ObservedObject var m = AIStatusModel.shared
    @State var open = false
    @State private var hoverTask: DispatchWorkItem?
    @Environment(\.pnTheme) private var t

    static func color(_ l: AIStatus.Level) -> Color {
        l == .out ? PN.C.rec : l == .warn ? PN.C.pendingFill : PN.C.text2
    }

    var body: some View {
        Group {
            if t.style == .volya { volyaTrigger }      // PB-77: Volya/VolyaNotices.swift; hover, popover and refresh stay here
            else {
                Button { open.toggle() } label: {
                    Image(systemName: AIStatus.symbol(m.level))
                        .font(PN.sys(14, .semibold))
                        .foregroundStyle(Self.color(m.level))
                        .frame(width: 26, height: 26).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
        .help(m.title)
        .accessibilityLabel(m.title)
        .onHover { inside in
            hoverTask?.cancel()
            if inside {
                let t = DispatchWorkItem { open = true }
                hoverTask = t
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.35, execute: t)
            }
        }
        .popover(isPresented: $open, arrowEdge: .bottom) { AIStatusList(m: m).frame(width: 380) }
        .onChange(of: open) { if open { AIUsageProbe.shared.popoverOpened() } }      // 0.10.0: numbers older than 10 min
        .onAppear { m.refresh(force: true) }
        .periodicTick("ai_status", every: 5) { m.refresh() }
    }
}

struct AIStatusList: View {
    @ObservedObject var m: AIStatusModel
    @Environment(\.pnTheme) private var t
    var body: some View {
        if t.style == .volya { volyaBody } else { standardBody }      // PB-77: Volya/VolyaNotices.swift
    }

    private var standardBody: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 6) {
                Image(systemName: AIStatus.symbol(m.level)).foregroundStyle(AIStatusIcon.color(m.level))
                Text(m.title).pnSection().foregroundStyle(PN.C.text)
            }
            if m.rows.isEmpty {
                Text(L("ai.status.none")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
            ForEach(m.rows) { r in
                VStack(alignment: .leading, spacing: 2) {
                    HStack(alignment: .firstTextBaseline) {
                        Text(r.name).font(PN.Font.body.weight(.semibold)).foregroundStyle(PN.C.text)
                        Spacer(minLength: 8)
                        Text(r.status).font(PN.Font.caption.weight(.medium))
                            .foregroundStyle(["limit", "out", "capped"].contains(r.state) ? PN.C.rec : r.state == "near" ? PN.C.pending : PN.C.text3)
                            .multilineTextAlignment(.trailing)
                    }
                    Text(r.jobs).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                    Text(r.usage).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    if m.noCredit.contains(r.id) { NoCreditBillingLink(route: r.id) }     // PB-132
                }
                .fixedSize(horizontal: false, vertical: true)
            }
            if !m.recent.isEmpty {
                Divider()
                ForEach(m.recent, id: \.self) { Text($0).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true) }
            }
            Divider()
            Button(L("ai.status.settings")) { SettingsWindow.show(tab: "ai") }.buttonStyle(.link).font(PN.Font.caption)
        }
        .padding(14)
    }
}
