import AppKit
import LiveTipsCore
import SwiftUI

// PB-162 T16: Settings > Account > Apps for the gate's appshots (`--render-sheet-shots`, prefix `apps-`;
// `LT_SHEETSHOTS_ONLY=apps-` draws these too), EN and UK. Fixed demo data (Mike's phone, Emily's tablet); nothing is read
// from disk, nothing is saved, no server is called, and the token string is a plain sample, not a token.
extension SheetShots {
    func appsScenes() -> [Scene] {
        func pane(_ p: AppsSettingsSection.Preview?, height: CGFloat) -> AnyView {
            AnyView(Form { AppsSettingsSection(preview: p) }.formStyle(.grouped).toggleStyle(.pnSwitch)
                .frame(width: 560, height: height).background(Color(nsColor: .windowBackgroundColor)))
        }
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        func day(_ d: Int) -> Date { now.addingTimeInterval(Double(-d) * 86_400) }

        // everything off, as a person finds it the first time
        let off = AppsSettingsSection.Preview(state: AppsSettings.State())

        // switched on, one plan route on, a token with a ceiling, a limit on the Claude key, and some asks
        var on = AppsSettings.State()
        on.enabled = true; on.explanationSeen = true; on.appsMayUseKeys = true
        _ = on.setPlanRoute("code", on: true)
        on.setToken("tok_phone", routes: ["code", "api", "local"], appCeiling: 10)
        on.setToken("tok_tablet", routes: ["local"], appCeiling: 0)
        let busy = AppsSettingsSection.Preview(
            state: on,
            tokens: [AppsTokenItem(id: "tok_phone", name: "Mike's phone", executorID: "ex_demo", createdAt: day(12), lastUsedAt: day(0)),
                     AppsTokenItem(id: "tok_tablet", name: "Emily's tablet", executorID: "ex_demo", createdAt: day(3), lastUsedAt: nil)],
            asks: [
                AppsSettings.AskRow(askID: "a1", tokenID: "tok_phone", at: now.timeIntervalSince1970 - 600, route: "code", status: "answered",
                                    inputTokens: 420, outputTokens: 130, costUSD: 0, billed: false),
                AppsSettings.AskRow(askID: "a2", tokenID: "tok_phone", at: now.timeIntervalSince1970 - 7_200, route: "api", status: "answered",
                                    inputTokens: 1_200, outputTokens: 310, costUSD: 0.0123, billed: true, switched: true),
                AppsSettings.AskRow(askID: "a3", tokenID: "tok_tablet", at: now.timeIntervalSince1970 - 30_000, route: nil, status: "monthly_cap_reached",
                                    inputTokens: nil, outputTokens: nil, costUSD: nil, billed: false),
            ],
            keyLimits: ["claude": 50])

        // a release that does not offer the plan routes, and an organization that turned the feature off
        var blocked = busy
        blocked.planRelease = ["code": false, "codex": false]
        blocked.allowedByOrg = false

        return [
            Scene(name: "apps-settings-off", size: NSSize(width: 560, height: 760), make: { pane(off, height: 760) }, still: true),
            Scene(name: "apps-settings-on", size: NSSize(width: 560, height: 1_500), make: { pane(busy, height: 1_500) }, still: true),
            Scene(name: "apps-settings-blocked", size: NSSize(width: 560, height: 1_500), make: { pane(blocked, height: 1_500) }, still: true),
            Scene(name: "apps-usage-holds", size: NSSize(width: 560, height: 150), make: {
                AnyView(AppsReservationsCard(forceShown: true).padding(20).background(Color(nsColor: .windowBackgroundColor)))
            }, still: true),
            Scene(name: "apps-explain", size: NSSize(width: 460, height: 330), make: {
                AnyView(AppsExplainView(ok: {}).background(Color(nsColor: .windowBackgroundColor)))
            }, still: true),
            Scene(name: "apps-token-shown", size: NSSize(width: 480, height: 230), make: {
                AnyView(AppsTokenShownView(token: "pnat1.SAMPLE-NOT-A-TOKEN", copied: false, copy: {}, done: {})
                    .background(Color(nsColor: .windowBackgroundColor)))
            }, still: true),
        ]
    }
}
