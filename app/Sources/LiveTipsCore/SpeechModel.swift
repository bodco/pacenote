import Foundation

/// PB-263 (rules/asr.yaml): the speech model of calls on this Mac. The recorder measures it (first-run benchmark,
/// every call) and picks it (recorder/src/asr_choice.py); the app only shows the state of <app folder>/asr_model.json
/// in Settings > Components and writes the person's choice there. Pure, so CoreChecks can test it.
public enum SpeechModel {
    public struct Model: Equatable {
        public let repo: String
        public let label: String
        public let sizeBytes: Int64
    }

    /// Heaviest first; the first is the default (mirror of rules/asr.yaml > models, a test keeps them in step).
    public static let models = [
        Model(repo: "mlx-community/whisper-large-v3-turbo", label: "Large v3 Turbo", sizeBytes: 1_620_000_000),
        Model(repo: "mlx-community/whisper-small-mlx", label: "Small", sizeBytes: 490_000_000),
    ]
    public static var defaultRepo: String { models[0].repo }
    public static let fileName = "asr_model.json"
    /// setup.sh check:whisper ends its OK line with this when the benchmark is due (asr_choice.MEASURE_MARK): the
    /// refresh after an app update then runs install:whisper once (ComponentRefresh.action).
    public static let measureMark = "(speed to measure)"

    /// For the logs' headers (AppLog): the model of calls as the file says, short names, no paths.
    public static func summary(_ s: State) -> String {
        func short(_ r: String?) -> String { (r ?? defaultRepo).split(separator: "/").last.map(String.init) ?? "" }
        if s.choice != "auto" { return short(s.choice) + " (chosen)" }
        return "auto power=\(short(s.pickPower)) battery=\(short(s.pickBattery))"
    }

    public static func label(_ repo: String) -> String {
        models.first { $0.repo == repo }?.label ?? (repo.split(separator: "/").last.map(String.init) ?? repo)
    }

    public struct State: Equatable {
        /// "auto" or a repo of `models`
        public var choice: String = "auto"
        /// measured speed (seconds of speech per second of decoding) per repo, on power and on battery
        public var power: [String: Double] = [:]
        public var battery: [String: Double] = [:]
        /// the recorder's pick for calls on power and on battery (nil before anything is measured)
        public var pickPower: String?
        public var pickBattery: String?
        public init() {}
    }

    public static func parse(_ data: Data?) -> State {
        var s = State()
        guard let data, let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return s }
        if let c = o["choice"] as? String, c == "auto" || models.contains(where: { $0.repo == c }) { s.choice = c }
        for (repo, v) in (o["measured"] as? [String: Any]) ?? [:] {
            guard let m = v as? [String: Any] else { continue }
            if let x = (m["power"] as? NSNumber)?.doubleValue { s.power[repo] = x }
            if let x = (m["battery"] as? NSNumber)?.doubleValue { s.battery[repo] = x }
        }
        if let p = o["pick"] as? [String: Any] {
            s.pickPower = p["power"] as? String
            s.pickBattery = p["battery"] as? String
        }
        return s
    }

    /// The file with the person's choice set and every other key kept (the recorder's measures stay).
    public static func writing(choice: String, into data: Data?) -> Data {
        var o = (data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]) ?? [:]
        o["choice"] = choice == "auto" || models.contains(where: { $0.repo == choice }) ? choice : "auto"
        return (try? JSONSerialization.data(withJSONObject: o, options: [.prettyPrinted, .sortedKeys])) ?? Data()
    }

    /// The model calls use: the person's choice, else the recorder's pick for this power state, else the default.
    /// A model that is not on this Mac is not used (the call never downloads it): `missing` names it.
    public static func inUse(_ s: State, onBattery: Bool, installed: (String) -> Bool) -> (repo: String, missing: String?) {
        let want = s.choice != "auto" ? s.choice : ((onBattery ? s.pickBattery : s.pickPower) ?? defaultRepo)
        return installed(want) ? (want, nil) : (defaultRepo, want)
    }

    /// The measured speed shown next to the model ("0.9x"), from this power state's measure, else the other one.
    public static func speed(_ s: State, repo: String, onBattery: Bool) -> Double? {
        onBattery ? (s.battery[repo] ?? s.power[repo]) : (s.power[repo] ?? s.battery[repo])
    }

    /// A snapshot with weights in the Hugging Face cache (the same test as BaseFiles and setup.sh check:whisper).
    public static func installed(_ repo: String, home: String, list: (String) -> [String]) -> Bool {
        let hub = home + "/.cache/huggingface/hub/models--" + repo.replacingOccurrences(of: "/", with: "--") + "/snapshots"
        return list(hub).contains { snap in list(hub + "/" + snap).contains { $0.hasSuffix(".safetensors") || $0.hasSuffix(".npz") } }
    }

    /// `pmset -g batt`: true on battery, false on power, nil when it says neither (mirror of asr_choice.parse_pmset).
    public static func onBattery(pmset: String) -> Bool? {
        if pmset.contains("'Battery Power'") { return true }
        if pmset.contains("'AC Power'") || pmset.contains("'UPS Power'") { return false }
        return nil
    }
}
