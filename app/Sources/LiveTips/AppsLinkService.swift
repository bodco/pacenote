import AppKit
import Combine
import Foundation
import LiveTipsCore

/// PB-385 (PB-162 T15): the app's holder of `AppsLinkSupervisor` (LiveTipsCore, CoreChecks appsLinkSupervisorPB385). It
/// only forwards what it hears: the session (signed in, which account), the switch "Let apps use my AI routes"
/// (`AppsSettingsStore`), sleep and wake, a call starting and ending. The supervisor decides on its own queue, starts and
/// stops the one link process, and reads the Keychain there, never on the main thread. Off by default: with the switch
/// off nothing is started, asked or read.
///
/// The process gets the engine's Python and folder (as project memory and the SX3 worker resolve them), the support folder
/// and the state folder; every key and token reaches it over its stdin only.
@MainActor
final class AppsLinkService: ObservableObject {
    static let shared = AppsLinkService()

    /// One line for Settings > Apps.
    @Published private(set) var status: AppsLink.Status = .off

    private var supervisor: AppsLinkSupervisor?
    private var bag = Set<AnyCancellable>()
    private var observers: [(NotificationCenter, NSObjectProtocol)] = []
    private let paths = AppsLinkPaths()
    private var account: String?
    private var switchOn = false
    private var awake = true
    private var inCall = false

    private init() {}

    /// At launch, once.
    func start() {
        guard supervisor == nil else { return }
        let service = BuildVariant.appBundleID
        let paths = self.paths
        paths.settingsPath = (AppsSettingsStore.stateDir as NSString).appendingPathComponent(AppsSettings.fileName)
        let ports = AppsLinkSupervisor.Ports(
            vault: { AppsKeyVault.keychain(service: service, interactive: $0) },
            settings: paths.readSettings,                         // on the supervisor's queue
            secret: { key, interactive in
                let s = SecretStore(service: service)
                guard s.has(key) else { return .absent }          // presence only: never a prompt
                // during a call only what the launch already read: a Keychain read could prompt
                return (interactive ? s.get(key) : s.cached(key)).map { .found($0) } ?? .unreadable
            },
            access: { stale, done in
                Task { @MainActor in done(try? await PacenoteAccount.shared.appsLinkAccess(stale: stale)) }
            },
            ai: { done in Task { @MainActor in done(AppsLinkService.aiAnswer()) } },
            launch: paths.launch,
            onStatus: { s in Task { @MainActor in AppsLinkService.shared.status = s } },
            log: { AppLog.app($0) })
        supervisor = AppsLinkSupervisor(ports: ports)

        // @Published sends before the value is set: the sinks keep the value they are given
        account = Self.accountKey(PacenoteAccount.shared.session)
        switchOn = AppsSettingsStore.shared.state.enabled
        inCall = Self.callRuns()                               // a call that began before this start
        PacenoteAccount.shared.$session.map { Self.accountKey($0) }.removeDuplicates().dropFirst()
            .sink { [weak self] a in MainActor.assumeIsolated { self?.account = a; self?.push() } }
            .store(in: &bag)
        AppsSettingsStore.shared.$state.dropFirst()
            .sink { [weak self] s in
                MainActor.assumeIsolated {
                    self?.switchOn = s.enabled
                    self?.push()
                    self?.supervisor?.refresh()      // a new token may have made the executor
                }
            }
            .store(in: &bag)
        let ws = NSWorkspace.shared.notificationCenter
        observers.append((ws, ws.addObserver(forName: NSWorkspace.willSleepNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.awake = false; self?.push() }
        }))
        observers.append((ws, ws.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.awake = true; self?.push() }
        }))
        let nc = NotificationCenter.default
        observers.append((nc, nc.addObserver(forName: CallEngine.callStarting, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated {
                self?.inCall = true
                self?.push()
                // callStarting comes before the recorder runs; a start that failed posts no callEnded
                DispatchQueue.main.asyncAfter(deadline: .now() + 10) { [weak self] in
                    MainActor.assumeIsolated { self?.inCall = Self.callRuns(); self?.push() }
                }
            }
        }))
        observers.append((nc, nc.addObserver(forName: CallEngine.callEnded, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.inCall = Self.callRuns(); self?.push() }      // a next call may have begun
        }))
        push()
    }

    /// At quit: the stop line and a closed stdin (the app's exit closes the pipe anyway, and the process stops on it).
    func shutdown() { supervisor?.shutdown() }

    /// A call runs, or its tail is still being transcribed.
    private static func callRuns() -> Bool { CallEngine.shared.isRunning || CallEngine.shared.isFinalizing }

    private static func accountKey(_ s: PacenoteServer.Session?) -> String? {
        s.map { ($0.userID ?? "") + "|" + $0.email }
    }

    private func push() {
        guard let supervisor else { return }
        let config = AppConfigStore.shared.config
        let support = AppPaths.support.path
        paths.set(.init(engine: config.engine, appRoot: config.effectiveAppRoot(appSupport: support),
                        bundleEngine: ((Bundle.main.resourcePath ?? "") as NSString).appendingPathComponent("engine/spikes/m0"),
                        support: support, server: PacenoteAccount.shared.base.absoluteString, stateDir: AppsSettingsStore.stateDir,
                        version: PacenoteAccount.appVersion))
        supervisor.update(AppsLinkMachine.Conditions(signedIn: account != nil, switchOn: switchOn, awake: awake,
                                                     account: account ?? "", inCall: inCall))
    }

    /// The `ai` need: the AI settings as Settings > AI has them now (the `prep` route, models, chain, limits), the same
    /// block the tips engine gets. Never a key: the Claude key is a separate `secret` need, given only when the person
    /// allowed apps to use keys.
    static func aiAnswer() -> [String: Any] {
        let c0 = AppConfigStore.shared.config
        let c = AIRoute.effective(c0)
        return AppsLink.aiAnswer(sidecarAI: AIRoute.sidecarBlock(config: c0), providerCaps: ProviderLimits.caps(c0.providerBudgets),
                                 model: ThreadModel.claudePrep(UserDefaults.standard.string(forKey: "prepModel")),
                                 chain: AIRoute.chainForEngine(c), chosenAsk: c.ai.prep, connected: AIRoute.connected(),
                                 localModel: UserDefaults.standard.string(forKey: "prepLocalModel"), budgets: c0.providerBudgets)
    }
}

/// The paths of the link process, set on the main thread from the app's config and read on the supervisor's queue,
/// where the engine's files are checked.
final class AppsLinkPaths: @unchecked Sendable {
    struct Snap {
        var engine: AppConfig.Engine
        var appRoot, bundleEngine, support, server, stateDir, version: String
    }

    private let lock = NSLock()
    private var snap: Snap?
    private var path = ""

    /// `state/apps-settings.json`, set once at the start.
    var settingsPath: String {
        get { lock.lock(); defer { lock.unlock() }; return path }
        set { lock.lock(); path = newValue; lock.unlock() }
    }

    func set(_ s: Snap) { lock.lock(); snap = s; lock.unlock() }

    /// The Apps settings as the file holds them now (missing or damaged: everything off).
    func readSettings() -> AppsSettings.State { AppsSettings.decode(FileManager.default.contents(atPath: settingsPath)) }

    func launch(_ executorID: String) -> (spawn: SX3Engine.Spawn, start: [String: Any])? {
        lock.lock(); let s = snap; lock.unlock()
        guard let s else { return nil }
        let fm = FileManager.default
        let plan = EvidenceEngine.plan(saved: s.engine, appRoot: s.appRoot, bundleEngine: s.bundleEngine,
                                       exists: { fm.fileExists(atPath: $0) }, isExecutable: { fm.isExecutableFile(atPath: $0) })
        guard case let .ready(engine, _) = plan else { return nil }
        return (AppsLink.spawn(python: engine.sidecarPython, coreDir: engine.sidecarDir, support: s.support,
                               base: ProcessInfo.processInfo.environment),
                AppsLink.startLine(serverURL: s.server, executorID: executorID, stateDir: s.stateDir, appVersion: s.version,
                                   timeZone: TimeZone.current.identifier))
    }
}
