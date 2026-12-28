import Foundation
import LiveTipsCore

/// PB-444: Help > Demo call without the components was an empty white window.
/// Part 1 (runs): with the components absent (an empty sidecar folder, `ComponentsGate.installedOnDisk` false) every file
/// the demo page loads (index.html's scripts and styles, the styles' fonts) is in the app's own Resources and copied into
/// the bundle by bundle.sh, never in the components' folder: by its files the demo reads nothing that the components
/// bring (where the files are, not that the window draws; that needs a run).
/// Part 2 (source, like PB-439: the window code is in the app target, which a check cannot call): a demo page that does
/// not load, start or draw is logged once by domain and number and replaced by a sentence, never left empty, and the
/// demo window never offers to install the components.
func demoWithoutComponentsPB444() {
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: app.appendingPathComponent(f), encoding: .utf8)) ?? "" }

    // Part 1: the components are absent
    let root = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb444-\(UUID().uuidString)")
    let sidecar = root.appendingPathComponent("sidecar")
    try? FileManager.default.createDirectory(at: sidecar, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: root) }
    expect(!ComponentsGate.installedOnDisk(python: sidecar.appendingPathComponent(".venv/bin/python").path, dir: sidecar.path),
           "PB-444: an empty sidecar folder counts as components not installed")

    let res = app.appendingPathComponent("Resources")
    let tips = res.appendingPathComponent("tips")
    let html = src("Resources/tips/index.html"), bundle = src("buildtools/bundle.sh")
    func refs(_ text: String, _ pattern: String) -> [String] {
        let re = try! NSRegularExpression(pattern: pattern)
        return re.matches(in: text, range: NSRange(text.startIndex..., in: text)).compactMap { Range($0.range(at: 1), in: text).map { String(text[$0]) } }
    }
    let pageFiles = refs(html, #"(?:src|href)="([^"]+)""#)
    expect(pageFiles.contains("tips.js") && pageFiles.contains("feed.js") && pageFiles.contains("tips.css"), "PB-444: the demo page's own files are read")
    var loaded = pageFiles.map { tips.appendingPathComponent($0).standardizedFileURL }
    for css in pageFiles where css.hasSuffix(".css") {
        loaded += refs(src("Resources/tips/" + css), #"url\('([^']+)'\)"#).map { tips.appendingPathComponent($0).standardizedFileURL }
    }
    expect(loaded.count > pageFiles.count, "PB-444: the page's fonts are read too")
    for u in loaded {
        let inRes = u.path.hasPrefix(res.standardizedFileURL.path + "/")
        expect(inRes && !u.path.hasPrefix(sidecar.path), "PB-444: the demo page loads \(u.lastPathComponent) from the app's Resources")
        // a font face without its file falls back to a system font (PB-74's Volya faces are still to add); the page's
        // own scripts and styles must be there
        if u.pathExtension == "ttf" {
            expect(bundle.contains("Resources/Fonts/\"*.ttf"), "PB-444: bundle.sh copies the fonts into the app")
        } else {
            expect(FileManager.default.fileExists(atPath: u.path) && bundle.contains(u.lastPathComponent),
                   "PB-444: \(u.lastPathComponent) is in Resources and bundle.sh copies it into the app")
        }
    }
    let main = src("Sources/LiveTips/main.swift")
    expect(main.contains("a.tips = tmp + \"livetips-app-demo.tips.jsonl\"") && main.contains("a.inbox = tmp + \"livetips-app-demo.inbox.jsonl\""),
           "PB-444: the demo's sample lines are written to the temp folder, not to the components")

    // Part 2: the window never stays empty and never blames the components
    let prompter = src("Sources/LiveTips/Prompter.swift"), menu = src("Sources/LiveTips/MenuBar.swift"), gate = src("Sources/LiveTips/ComponentsMissing.swift")
    expect(prompter.contains("didFailProvisionalNavigation") && prompter.contains("didFail navigation") && prompter.contains("webViewWebContentProcessDidTerminate"),
           "PB-444: a page that fails to load, or whose web process ends, is seen by the tips window")
    expect(prompter.contains("tips window: page did not load (") && prompter.contains("ns.domain") && prompter.contains("ns.code")
           && prompter.contains("guard !windowClosed, !pageFailureLogged"), "PB-444: the failure goes to app.log once, by domain and number only")
    expect(prompter.contains("typeof window.addItems === 'function'") && prompter.contains("typeof window.setStatus === 'function'"),
           "PB-444: the demo checks that the page's script started")
    // fix round 2: a hidden feed tab is not a failure (textContent, not innerText); the shell must have a height
    expect(prompter.contains("e.textContent.trim().length > 0") && !prompter.contains("e.innerText.trim()") && prompter.contains("getElementById('shell')")
           && prompter.contains("done(3, s)") && prompter.contains("guard !demoShowedFailure, !windowClosed else { return }"),
           "PB-444: a page that started but drew nothing is caught while the window is open")
    // fix round 2: the cause is not proved yet, so the log line carries the page's own numbers (errors, file, line)
    expect(prompter.contains("if args.demo { uc.addUserScript(WKUserScript(source: Self.demoErrorsJS, injectionTime: .atDocumentStart")
           && prompter.contains("window.addEventListener('error'") && prompter.contains("x.n, x.f, x.l].join(' ')")
           && prompter.contains("$0.isNumber || $0 == \" \" || $0 == \"-\""),
           "PB-444: the demo page counts its errors from the start and app.log gets them as numbers only")
    // fix round 4: only a page with no visible text, on two looks, replaces the window; a feed without sample lines or a
    // shell of no height is written to the probe line only, so a working demo is never called broken
    expect(prompter.contains("document.body.innerText.trim().length") && prompter.contains("if late && n[2] <= 0 { done(3, s); return }")
           && !prompter.contains("n[1] != 1 ||") && !prompter.contains("|| n[3] <= 0"),
           "PB-444: only a page with no visible text counts as drawn nothing, never a missing sample line or a shell of no height")
    let late = prompter.components(separatedBy: "func demoLateProbe(retry: Bool)").dropFirst().first?.components(separatedBy: "\n    }\n").first ?? ""
    expect(late.contains("if code != nil && code != 4 && retry {") && late.contains("self?.demoLateProbe(retry: false)")
           && prompter.contains("self?.demoLateProbe(retry: true)"),
           "PB-444: an empty demo page gets a second look before the window says it could not open")
    expect(prompter.contains("if args.demo {\n                demoPartErrors += 1") && prompter.contains("\\(self.demoPartErrors) \\(self.demoFirstPart)"),
           "PB-444: render parts that failed (guard in tips.js, window.log) are counted in the demo's probe")
    expect(prompter.contains("AppLog.app(\"tips window: demo page probe \\(Self.probeNumbers(s))\")"),
           "PB-444: every demo open writes its probe numbers once, a working one too, so a harness run names the cause")
    expect(prompter.contains("asyncAfter(deadline: .now() + PrompterController.demoLoadLimit)") && prompter.contains("args.demo && (ShotDemo.frozen == nil || Self.probeInShots)"),
           "PB-444: a page that never answers is caught by a time limit (not in the shot modes)")
    // fix round 3: a refused link (WebKitErrorDomain 102), a cancelled load (-999) or a navigation after the page loaded
    // never replaces a working demo; a call's tips window reloads a page whose web process ended (WebKit stops doing it
    // once the delegate has the method)
    expect(prompter.contains("if pageReady { return false }") && prompter.contains("ns.code == NSURLErrorCancelled { return false }")
           && prompter.contains("ns.domain == \"WebKitErrorDomain\" && ns.code == 102 { return false }")
           && prompter.components(separatedBy: "if Self.navigationFailureCounts(error, pageReady: pageReady) { pageFailed(error) }").count == 3,
           "PB-444: only a failed first load of the page fails the window, never a refused link or a cancelled load")
    let term = prompter.components(separatedBy: "func webViewWebContentProcessDidTerminate").dropFirst().first?.components(separatedBy: "\n    }\n").first ?? ""
    // fix round 4: the page is loaded again with its file access (reload() may not get it back), and the third crash says no reload
    expect(term.contains("if args.demo { pageFailed(") && term.contains("guard webReloads <= 2, let url = pageURL else {")
           && term.contains("webView.loadFileURL(url, allowingReadAccessTo:") && !term.contains("webView.reload()")
           && term.contains("WKErrorDomain 2), no reload"),
           "PB-444: a call's tips window loads its page again after its web process ended, at most twice, only the demo shows its explaining view")
    expect(prompter.contains("DemoUnavailableView()"), "PB-444: a demo page that failed is replaced by the explaining view")
    let view = gate.components(separatedBy: "struct DemoUnavailableView").dropFirst().first?.components(separatedBy: "\n}\n").first ?? ""
    expect(view.contains("L(\"demo.unavailable\")") && view.contains("CopyDiagnosticsButton()") && !view.contains("EngineGate") && !view.contains("InstallComponentsButton"),
           "PB-444: the demo window says it could not open, offers Copy diagnostics and never asks to install the components, which its files do not read")
    expect(menu.contains("PrompterController(args: prompterArgs([\"LiveTips\", flag]))") && menu.contains("openDemo(\"--prompter-demo\")")
           && menu.contains("openDemo(\"--prompter-demo-presentation\")"), "PB-444: both demos (call, presentation) open through the one entry")
    // PB-446: the named shot check opens both demos through the menu's entry, components absent and present, with the probe
    // allowed; it runs alone with LT_SHOTS_ONLY=pb446 (harness step shots-pb446) and ends --shots with exit code 2 on a failure
    let check = src("Sources/LiveTips/DemoWindowCheck.swift"), shots = src("Sources/LiveTips/ShotMode.swift")
    expect(check.contains("delegate.openDemo(c.flag)") && check.contains("\"--prompter-demo\"") && check.contains("\"--prompter-demo-presentation\"")
           && check.contains("PrompterController.probeInShots = true") && check.contains("EngineGate.installed(model.config.engine)")
           && check.contains("[false, true]") && check.contains("view \\(view)"),
           "PB-446: DemoWindowCheck opens both demos through openDemo, components absent then present, with the probe allowed")
    expect(shots.contains("env[\"LT_SHOTS_ONLY\"] == \"pb446\"") && check.contains("DemoWindowCheck.run(") && check.contains("exit(2)"),
           "PB-446: ShotMode runs the demo window check alone with pb446 and exits 2 on a failure")
    // PB-446 fix round 2: a page that loaded and then never answers again had no time limit (the load limit ends at
    // didFinish, the probe waited for evaluateJavaScript forever): the probe has a reply limit, code 4, never asked again
    let probe = prompter.components(separatedBy: "func demoProbe(late: Bool").dropFirst().first?.components(separatedBy: "\n    }\n").first ?? ""
    expect(prompter.contains("static let demoReplyLimit: TimeInterval = 8") && probe.contains("asyncAfter(deadline: .now() + PrompterController.demoReplyLimit)")
           && probe.contains("done(4, \"-1\" + tail)") && probe.contains("guard let self, !answered else { return }")
           && probe.contains("if ShotDemo.frozen == nil || Self.probeInShots {"),
           "PB-446: a demo page that stops answering after it loaded gets the fallback view (code 4), not a white window")
    expect(check.contains("(\"--prompter-demo\", \"call\", true, \"blank\")") && check.contains("(\"--prompter-demo\", \"call\", true, \"stall\")")
           && check.contains("for (;;) {}") && check.contains("document.body.innerHTML = ''") && check.contains("check(fallback,")
           && check.contains("check(paint != 1,"),
           "PB-446: the shot check has two control windows (an emptied page, a page that never answers) that must end in the fallback view")
    // every entry of the two demos goes through showDemo / showDemoPresentation, and those through openDemo
    let features = src("Sources/LiveTips/Features.swift"), panel = src("Sources/LiveTips/MenuBarPanel.swift"), onboarding = src("Sources/LiveTips/Onboarding.swift")
    expect(menu.contains("@objc func showDemo() { UsageLog.log(\"demo_opened\", [\"kind\": \"call\"]); openDemo(\"--prompter-demo\") }")
           && menu.contains("@objc func showDemoPresentation() { UsageLog.log(\"demo_opened\", [\"kind\": \"presentation\"]); openDemo(\"--prompter-demo-presentation\") }")
           && menu.contains("action: #selector(showDemo)") && menu.contains("action: #selector(showDemoPresentation)")
           && features.contains("app?.showDemo()") && features.contains("app?.showDemoPresentation()")
           && panel.contains("model.run { $0.showDemo() }") && panel.contains("model.run { $0.showDemoPresentation() }")
           && onboarding.contains("(NSApp.delegate as? AppDelegate)?.showDemo()"),
           "PB-446: Help menu, Features, the menu bar panel and onboarding open the demos through the one entry the shot check runs")
    for l in ["en", "uk"] {
        let o = (try? Data(contentsOf: res.appendingPathComponent("i18n/\(l).json"))).flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: String] } ?? [:]
        expect(!(o["demo.unavailable"] ?? "").isEmpty, "PB-444: \(l) has the demo sentence")
        expect(!(o["demo.unavailable"] ?? "").contains("\u{2014}"), "PB-444: \(l) text has no long dash")
        expect(!(o["demo.unavailable"] ?? "").lowercased().contains(l == "en" ? "open it again" : "відкрийте знову"),
               "PB-444: \(l) text does not promise that opening it again helps (the cause is not proved)")
    }
}
