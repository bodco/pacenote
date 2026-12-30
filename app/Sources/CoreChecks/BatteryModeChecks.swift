import Foundation
import LiveTipsCore

/// PB-274 (battery mode): one on-battery signal, UI timers that stop while their window is not seen and slow x5 on
/// battery, every periodic tick named on the trail (and as an os_signpost), and call_ended's load (PB-465: on_battery as a share, energy and the rest of the call's load).
func batteryModePB274() {
    // 1. the power source
    expect(PowerState.isBattery(providingType: "Battery Power") && !PowerState.isBattery(providingType: "AC Power")
           && !PowerState.isBattery(providingType: "UPS Power") && !PowerState.isBattery(providingType: nil),
           "PB-274: only Battery Power counts as battery, unknown counts as power")
    let was = PowerState.onBattery
    var posted = 0
    let tok = NotificationCenter.default.addObserver(forName: PowerState.changed, object: nil, queue: nil) { _ in posted += 1 }
    PowerState.set(onBattery: !was)
    let same = PowerState.set(onBattery: !was)
    expect(PowerState.onBattery == !was && posted == 1 && !same, "PB-274: a change is posted once, a repeat is not")
    PowerState.set(onBattery: was)
    NotificationCenter.default.removeObserver(tok)

    // 2. the timer rule
    typealias P = UITimerPolicy
    expect(P.pageInterval(base: 5, visible: true, onBattery: false) == 5, "PB-274: a seen page on power keeps its timer")
    expect(P.pageInterval(base: 5, visible: true, onBattery: true) == 25, "PB-274: a seen page on battery runs 5 times slower")
    expect(P.pageInterval(base: 2, visible: false, onBattery: false) == nil && P.pageInterval(base: 2, visible: false, onBattery: true) == nil,
           "PB-274: a page nobody sees does not tick")
    expect(P.menuBarInterval(base: 2, panelOpen: false, callActive: false, onBattery: true) == 10,
           "PB-274: the idle menu bar poll on battery every 10 s")
    expect(P.menuBarInterval(base: 2, panelOpen: false, callActive: true, onBattery: true) == 2
           && P.menuBarInterval(base: 2, panelOpen: true, callActive: false, onBattery: true) == 2
           && P.menuBarInterval(base: 2, panelOpen: false, callActive: false, onBattery: false) == 2,
           "PB-274: the menu bar poll stays 2 s during a call, with its panel open and on power")
    expect(P.tolerance(10) == 2, "PB-274: a timer may move by a fifth of its interval")
    expect(P.catchUp(lastRun: nil, now: 100, base: 5) && P.catchUp(lastRun: 90, now: 100, base: 5) && !P.catchUp(lastRun: 98, now: 100, base: 5),
           "PB-274: a page seen again ticks at once only after a missed tick")
    expect(P.tickName("home") == "tick.home" && P.tickName("a b") == "tick.a_b", "PB-274: a tick's trail name")

    // 3. the stall line names the tick that ran inside the wait
    let trail = ActionTrail()
    trail.record(P.tickName("meeting_sheet"), ended: 10.2, ms: 480)
    trail.record("menu_bar.refresh", ended: 10.1, ms: 30)
    let line = StallMeter.line(ms: 520, screen: "upcoming_page", action: trail.describe(posted: 9.8, ran: 10.3))
    expect(line == "stall: main thread busy 520 ms (screen upcoming_page, last action tick.meeting_sheet 480 ms)",
           "PB-274: the stall line names the periodic tick")
    let span = trail.span(P.tickName("home"))
    span.end()
    expect(trail.all.count == 2, "PB-274: a short tick (under 10 ms) stays off the trail, its signpost still ends")

    // 4. the call's energy
    var now: TimeInterval = 0
    var counters: [Int32: UInt64] = [1: 1_000_000_000, 2: 5_000_000_000]
    var battery = true
    let e = CallEnergy(reader: { counters[$0] }, clock: { now }, battery: { battery })
    expect(e.end() == nil, "PB-274: no call measured, no result")
    e.begin(pids: [1, 2])
    now = 300; counters[1] = 31_000_000_000; counters[2] = 95_000_000_000; e.sample()     // +30 J app, +90 J recorder
    counters[2] = nil; battery = false                                                       // the recorder is gone
    now = 600
    let r = e.end()
    // 120 J over 600 s = 200 mW; battery at 2 of 3 readings
    expect(r?.onBattery == true && r?.milliwatts == 200, "PB-274: app and recorder energy, the recorder's last reading counts")
    expect(r.map { abs(($0.batteryShare ?? 0) - 2.0 / 3.0) < 0.001 && !$0.allBattery && $0.memPressure == nil && $0.swapPeakMB == nil } == true,
           "PB-465: the share on battery; no machine reader, no pressure or swap")
    expect(e.end() == nil, "PB-274: one result per call")
    expect(CallEnergy.milliwatts(nanojoules: 0, seconds: 600) == nil && CallEnergy.milliwatts(nanojoules: 1_000_000_000, seconds: 10) == nil,
           "PB-274: no counter or a call under 30 s sends no energy")
    expect(CallEnergy.level(milliwatts: 299) == "low" && CallEnergy.level(milliwatts: 300) == "medium"
           && CallEnergy.level(milliwatts: 1000) == "medium" && CallEnergy.level(milliwatts: 1001) == "high",
           "PB-465: the energy levels")
    // fix round 1: the own energy counter (ri_energy_nj); ri_billed_energy stayed flat here through CPU work
    let before = CallEnergy.processEnergy(pid: getpid())
    var x: UInt64 = 1
    let until = Date().addingTimeInterval(0.3)                                  // CPU work by the clock, not a count
    while Date() < until { for i in 0..<100_000 { x = x &* 6364136223846793005 &+ UInt64(i) } }
    usleep(50_000)                                                              // a context switch books it
    let after = CallEnergy.processEnergy(pid: getpid())
    print("PB-274: ri_energy_nj of CoreChecks \(before.map(String.init) ?? "nil") -> \(after.map(String.init) ?? "nil") nJ (\(x % 2))")
    expect(before != nil && after != nil, "PB-274: this process's energy counter can be read")
    #if arch(arm64)
    expect((after ?? 0) > (before ?? 0), "PB-274: this process's energy counter grows with work")
    #else
    print("PB-274: energy counter growth not checked on an Intel Mac (it may report no energy, call_ended then sends none)")
    #endif
    // a process that joins later (the tips engine) counts from its first reading
    counters = [1: 1_000_000_000, 3: 2_000_000_000]; now = 0; battery = false
    e.begin(pids: [1])
    now = 100; e.add(pid: 3); counters[3] = 32_000_000_000; e.sample()                    // +30 J from the engine
    now = 300
    let tipsEngine = e.end()
    expect(tipsEngine?.onBattery == false && tipsEngine?.milliwatts == 100, "PB-274: the tips engine's energy is added")

    // PB-465: the machine and the battery level over the call (the worst pressure, the swap peak, the first and last level)
    var words = ["normal", "critical", "warn", "unknown"], swaps: [Int?] = [100, 3000, nil, 50], level = 90
    let m = CallEnergy(reader: { _ in nil }, clock: { now }, battery: { true },
                       machine: { (words.isEmpty ? "unknown" : words.removeFirst(), swaps.isEmpty ? nil : swaps.removeFirst()) })
    now = 0
    m.begin(pids: [1], percent: { level })
    level = 85; now = 60; m.sample()
    level = 80; now = 120; m.sample()
    level = 78; now = 600
    let lr = m.end()
    expect(lr?.memPressure == "critical" && lr?.swapPeakMB == 3000 && lr?.batteryStart == 90 && lr?.batteryEnd == 78
           && lr?.allBattery == true && lr?.batteryShare == 1, "PB-465: worst pressure, swap peak, the level at both ends")

    // 5. call_ended carries them, as the catalog types them
    let base = Analytics.callEnded(minutes: 10, tips: 3, rated: 0, asks: 1, recorded: true)
    let facts = Analytics.callLoadFacts(minutes: 10, power: lr, asrRtf: 0.7, queuePeak: 3, loadMode: "full", loadReason: nil,
                                        asrModel: "mlx-community/whisper-large-v3-turbo-q4", memBytes: 17_179_869_184)
    let p = Analytics.callEndedLoad(base, facts)
    expect(p["on_battery"] as? String == "75-100" && p["mem_pressure"] as? String == "critical" && p["swap_peak"] as? String == "1-4"
           && p["asr_rtf"] as? String == "0.5-1" && p["queue_peak"] as? String == "2-5" && p["load_mode"] as? String == "full"
           && p["load_reason"] as? String == "none" && p["speech_model"] as? String == "turbo_q4" && p["mem_class"] as? String == "16"
           && p["battery_per_hour"] as? String == "50+" && p["energy"] == nil && p["energy_mw"] == nil,
           "PB-465: call_ended's load from the facts")
    let c = Analytics.clean("call_ended", p, scr: nil)
    expect(c?.dropped == 0 && c?.p.count == p.count, "PB-465: the catalog keeps every load parameter")
    expect(!Analytics.valid("call_ended", "on_battery", "bucket_pct", true, scr: nil), "PB-465: on_battery is a share, never a bool")
    expect(Analytics.callEndedLoad(base, nil).count == base.count, "PB-274: no call measured, the event as before")

    // 6. source guards: the timers go through the rule, the poll samples the energy
    let dir = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func src(_ n: String) -> String { (try? String(contentsOf: dir.appendingPathComponent(n), encoding: .utf8)) ?? "" }
    for f in ["HomeWindow.swift", "HomeLayout.swift", "AIStatusView.swift", "CallReadyBanner.swift", "CallSetup.swift",
              "MeetingSheetView.swift", "UpcomingCallPage.swift", "UpdateService.swift"] {
        let s = src(f)
        let left = s.components(separatedBy: ".onReceive(Timer.publish(").count - 1
        // Home's 60 s tick adopts prepared events for Up next: not a UI timer, it keeps running hidden
        expect(s.contains(".periodicTick(\"") && left == (f == "HomeWindow.swift" ? 1 : 0), "PB-274: \(f) ticks through periodicTick")
    }
    expect(src("HomeWindow.swift").contains(".onReceive(Timer.publish(every: 60,"), "PB-274: Home's 60 s Up next tick is kept")
    let menu = src("MenuBar.swift")
    expect(menu.contains("PowerWatch.start()") && menu.contains("UITimerPolicy.menuBarInterval(")
           && !menu.contains("Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in self?.refresh() }"),
           "PB-274: the menu bar poll follows the rule")
    if let r = menu.range(of: "@objc func statusItemClicked(") {
        expect(String(menu[r.lowerBound...].prefix(400)).contains("panel?.toggle() }\n        armMenuTimer()"),
               "PB-274: opening the panel re-arms the poll at 2 s")
    } else { expect(false, "PB-274: statusItemClicked is there") }
    for (f, name) in [("AutoStart.swift", "auto_start"), ("MeetingEndWatch.swift", "meeting_end"), ("IndexService.swift", "index"),
                      ("NotionMirror.swift", "notion_mirror_watch"), ("MenuBar.swift", "menu_bar_clock"), ("MenuBar.swift", "menu_bar")] {
        expect(src(f).contains("ActionTrail.span(UITimerPolicy.tickName(\"\(name)\"))"), "PB-274: \(f) names its tick \(name)")
    }
    let watch = src("PowerWatch.swift")
    expect(watch.contains("IOPSNotificationCreateRunLoopSource") && watch.contains("ActionTrail.span(UITimerPolicy.tickName(name))")
           && watch.contains("occlusionState.contains(.visible)"), "PB-274: power by notification, ticks named, occlusion read")
    let engine = src("CallEngine.swift")
    expect(engine.contains("CallEnergy.shared.begin(pids: [getpid(), p.processIdentifier], percent: { PowerWatch.percent })") && engine.contains("CallEnergy.shared.sample()")
           && engine.contains("CallEnergy.shared.add(pid: p.processIdentifier)"),
           "PB-274: the call's energy is measured from the start, at every status poll, with the tips engine")
    // taken next to brief, before the hop to the main thread (an Up next switch may start the next call meanwhile)
    expect(engine.contains("let power = CallEnergy.shared.end()") && engine.contains("let load = Analytics.callLoadFacts(minutes: mins, power: power,")
           && engine.contains(", load: load) }"),
           "PB-465: recorderEnded takes the call's load before the hop")
    expect(src("AnalyticsTracker.swift").contains("Analytics.callEndedLoad(base, load)"), "PB-465: call_ended gets the call's load")
}

/// PB-354 (rules/asr.yaml > load_mode): the load mode Auto / Full / Light in asr_model.json, the power signals the
/// recorder reads, the transcript's lag over 10 s in the menu bar.
func loadModePB354() {
    // 1. the setting, kept next to the speech model choice
    expect(LoadMode.read(nil) == "auto" && LoadMode.read(Data("{}".utf8)) == "auto"
           && LoadMode.read(Data(#"{"load_mode":"turbo"}"#.utf8)) == "auto", "PB-354: no or a wrong value reads as Automatic")
    let old = Data(#"{"choice":"mlx-community/whisper-small-mlx","measured":{"x":{"power":2.5}}}"#.utf8)
    let w = LoadMode.writing(mode: "light", into: old)
    let o = (try? JSONSerialization.jsonObject(with: w)) as? [String: Any]
    expect(LoadMode.read(w) == "light" && o?["choice"] as? String == "mlx-community/whisper-small-mlx" && o?["measured"] != nil,
           "PB-354: Light is written, the speech model choice and the measures stay")
    expect(LoadMode.read(LoadMode.writing(mode: "full", into: w)) == "full" && LoadMode.read(LoadMode.writing(mode: "x", into: w)) == "auto",
           "PB-354: Full, and a wrong value as Automatic")
    let mode = SpeechModel.parse(w)
    expect(mode.choice == "mlx-community/whisper-small-mlx", "PB-354: the speech model pane still reads its choice")
    // Light by hand on a Mac with the default model only: Settings names the lighter one and offers its download
    let small = "mlx-community/whisper-small-mlx"
    expect(LoadMode.missingModel(mode: "light", choice: "auto") { $0 == SpeechModel.defaultRepo } == small
           && LoadMode.missingModel(mode: "light", choice: "auto") { $0 != small } == nil
           && LoadMode.missingModel(mode: "auto", choice: "auto") { _ in false } == nil
           && LoadMode.missingModel(mode: "light", choice: SpeechModel.defaultRepo) { _ in false } == nil,
           "PB-354: Light by hand offers the lighter model when none is on this Mac")
    // 2. the signals: numbers and fixed words only
    let s = (try? JSONSerialization.jsonObject(with: LoadMode.signals(onBattery: true, percent: 15, thermal: "serious", memory: "warn"))) as? [String: Any]
    expect(s?["on_battery"] as? Bool == true && s?["battery_percent"] as? Int == 15 && s?["thermal"] as? String == "serious"
           && s?["memory"] as? String == "warn" && s?.count == 4, "PB-354: state/power.json holds the four signals")
    let d = (try? JSONSerialization.jsonObject(with: LoadMode.signals(onBattery: false, percent: nil, thermal: "nominal", memory: "normal"))) as? [String: Any]
    expect(d?["battery_percent"] == nil && d?.count == 3, "PB-354: a Mac without a battery has no level")
    let now = (try? JSONSerialization.jsonObject(with: LoadMode.currentSignals(percent: nil))) as? [String: Any]
    expect(["nominal", "fair", "serious", "critical", "unknown"].contains(now?["thermal"] as? String ?? "")
           && ["normal", "warn", "critical", "unknown"].contains(now?["memory"] as? String ?? ""), "PB-354: this Mac's signals read")
    // 3. the lag shown over 10 s
    expect(LoadMode.lagShown(nil) == nil && LoadMode.lagShown(4) == nil && LoadMode.lagShown(10) == nil && LoadMode.lagShown(12.6) == 13,
           "PB-354: the lag shows only over 10 s, in whole seconds")
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent("pb354-\(getpid())")
    try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    let st = dir.appendingPathComponent("status.json")
    try? Data(#"{"state":"recording","asr_lag_s":14.2}"#.utf8).write(to: st)
    expect(EngineStatus.load(path: st.path).asrLagS == 14.2, "PB-354: status asr_lag_s is read")
    try? FileManager.default.setAttributes([.modificationDate: Date().addingTimeInterval(-60)], ofItemAtPath: st.path)
    expect(EngineStatus.load(path: st.path).asrLagS == nil, "PB-354: a status.json not written for 10 s shows no lag")
    try? FileManager.default.removeItem(at: dir)
    // 4. source guards: the Settings card, the signals, the menu bar line
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func code(_ n: String) -> String { (try? String(contentsOf: src.appendingPathComponent(n), encoding: .utf8)) ?? "" }
    expect(code("SettingsComponents.swift").contains("LoadModeSection(setup: setup, duringCall: oc.duringCall)")
           && code("SettingsSpeechModel.swift").contains("LoadMode.writing(mode:"), "PB-354: Settings > Components has the load mode")
    let watch = code("PowerWatch.swift")
    expect(watch.contains("thermalStateDidChangeNotification") && watch.contains("makeMemoryPressureSource")
           && watch.contains("LoadMode.currentSignals("), "PB-354: the signals are written on a change, no polling")
    expect(code("MenuBar.swift").contains("LoadMode.lagShown(st.asrLagS)") && code("MenuBarPanel.swift").contains("menu.asrBehind"),
           "PB-354: the menu bar panel shows the lag")
}
