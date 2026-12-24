import IOKit.ps
import LiveTipsCore
import SwiftUI

/// PB-263 (rules/asr.yaml): Settings > Components > Speech model. Which model calls use on this Mac, how fast it was
/// measured, and the person's own choice (Automatic or a model). The recorder measures and picks; this pane reads and
/// writes <app folder>/asr_model.json. A model that is not on this Mac is downloaded only by the Download button.
struct SpeechModelSection: View {
    @ObservedObject var setup: SetupModel
    var duringCall: Bool
    @State private var state = SpeechModel.State()

    var path: String { (setup.appRoot as NSString).appendingPathComponent(SpeechModel.fileName) }

    static var onBattery: Bool {
        guard let blob = IOPSCopyPowerSourcesInfo()?.takeRetainedValue(),
              let type = IOPSGetProvidingPowerSourceType(blob)?.takeUnretainedValue() else { return false }
        return (type as String) == kIOPSBatteryPowerValue
    }

    static func installed(_ repo: String) -> Bool {
        SpeechModel.installed(repo, home: NSHomeDirectory()) { (try? FileManager.default.contentsOfDirectory(atPath: $0)) ?? [] }
    }

    var body: some View {
        let batt = Self.onBattery
        let use = SpeechModel.inUse(state, onBattery: batt, installed: Self.installed)
        Section {
            Picker(L("cmp.speech.choice"), selection: Binding(get: { state.choice }, set: { save($0) })) {
                Text(L("cmp.speech.auto")).tag("auto")
                ForEach(SpeechModel.listed, id: \.repo) { m in Text(m.label).tag(m.repo) }     // PB-271: verified only
            }
            .disabled(duringCall)
            VStack(alignment: .leading, spacing: 2) {
                Text(L("cmp.speech.inUse", ["name": SpeechModel.label(use.repo)]))
                if let x = SpeechModel.speed(state, repo: use.repo, onBattery: batt) {
                    Text(L(batt ? "cmp.speech.measured.battery" : "cmp.speech.measured.power", ["speed": String(format: "%.1f", x)]))
                        .font(PN.Font.caption).foregroundStyle(PN.C.text3)
                } else {
                    Text(L("cmp.speech.notMeasured")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                }
                // PB-271: why this model, from the measured real-time factor (only while Automatic decides)
                if state.choice == "auto", let w = SpeechModel.whyText(batt ? state.whyBattery : state.whyPower) {
                    Text(L(w.key, w.values)).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .accessibilityElement(children: .combine)
            if let want = use.missing {
                HStack {
                    Text(L("cmp.speech.missing", ["name": SpeechModel.label(want), "default": SpeechModel.label(SpeechModel.defaultRepo)]))
                        .font(PN.Font.caption).foregroundStyle(PN.C.onMe).fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    let size = SpeechModel.models.first { $0.repo == want }?.sizeBytes ?? 0
                    Button(duringCall ? L("comp.afterCall") : L("cmp.speech.download", ["size": ComponentCatalog.format(size)])) {
                        Task { await setup.installOne("whisper"); reload() }
                    }
                    .buttonStyle(.pnSecondary).disabled(duringCall || setup.busy)
                }
            }
        } header: { DaySetHead(L("cmp.speech.title"), note: L("cmp.speech.foot")).settingsAnchor("comp.speech") } footer: { DaySetFoot(L("cmp.speech.foot"), fixed: false) }
        .onAppear { reload() }
    }

    func reload() {
        state = SpeechModel.parse(FileManager.default.contents(atPath: path))
    }

    func save(_ choice: String) {
        let data = SpeechModel.writing(choice: choice, into: FileManager.default.contents(atPath: path))
        try? data.write(to: URL(fileURLWithPath: path), options: .atomic)
        AppLog.app("speech model choice: \(choice == "auto" ? "automatic" : SpeechModel.label(choice))")
        reload()
    }
}

/// PB-354 (rules/asr.yaml > load_mode): Settings > Components > Load mode, Automatic / Full / Light, kept in
/// <app folder>/asr_model.json > load_mode. The recorder applies it at the start of a call; a call keeps its mode.
struct LoadModeSection: View {
    @ObservedObject var setup: SetupModel
    var duringCall: Bool
    @State private var mode = "auto"
    @State private var missing: String?

    var path: String { (setup.appRoot as NSString).appendingPathComponent(SpeechModel.fileName) }

    var body: some View {
        Section {
            Picker(L("cmp.load.choice"), selection: Binding(get: { mode }, set: { save($0) })) {
                ForEach(LoadMode.modes, id: \.self) { m in Text(L("cmp.load." + m)).tag(m) }
            }
            .pickerStyle(.segmented)
            .disabled(duringCall)
            if let want = missing {
                HStack {
                    Text(L("cmp.load.missing", ["name": SpeechModel.label(want), "default": SpeechModel.label(SpeechModel.defaultRepo)]))
                        .font(PN.Font.caption).foregroundStyle(PN.C.onMe).fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    let size = SpeechModel.models.first { $0.repo == want }?.sizeBytes ?? 0
                    Button(duringCall ? L("comp.afterCall") : L("cmp.speech.download", ["size": ComponentCatalog.format(size)])) {
                        Task { await setup.installOne("whisper"); reload() }
                    }
                    .buttonStyle(.pnSecondary).disabled(duringCall || setup.busy)
                }
            }
        } header: { DaySetHead(L("cmp.load.title"), note: L("cmp.load.foot")).settingsAnchor("comp.load") } footer: { DaySetFoot(L("cmp.load.foot"), fixed: false) }
        .onAppear { reload() }
    }

    func reload() {
        let data = FileManager.default.contents(atPath: path)
        mode = LoadMode.read(data)
        missing = LoadMode.missingModel(mode: mode, choice: SpeechModel.parse(data).choice, installed: SpeechModelSection.installed)
    }

    func save(_ m: String) {
        let data = LoadMode.writing(mode: m, into: FileManager.default.contents(atPath: path))
        try? data.write(to: URL(fileURLWithPath: path), options: .atomic)
        AppLog.app("load mode: \(m)")
        reload()
    }
}
