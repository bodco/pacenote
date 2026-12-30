import Foundation

/// PB-263 (rules/asr.yaml): the speech model of calls on this Mac. The recorder measures it (first-run benchmark,
/// every call) and picks it (recorder/src/asr_choice.py); the app only shows the state of <app folder>/asr_model.json
/// in Settings > Components and writes the person's choice there. Pure, so CoreChecks can test it.
public enum SpeechModel {
    public struct Model: Equatable {
        public let repo: String
        public let label: String
        public let sizeBytes: Int64
        /// PB-271: a Mac downloaded and measured this repo (rules/asr.yaml verified); only these are listed in Settings
        public var verified = true
    }

    /// Most accurate first; the first is the default (mirror of rules/asr.yaml > models, a test keeps them in step).
    public static let models = [
        Model(repo: "mlx-community/whisper-large-v3-turbo", label: "Large v3 Turbo", sizeBytes: 1_620_000_000, verified: true),
        Model(repo: "mlx-community/whisper-large-v3-turbo-q4", label: "Large v3 Turbo q4", sizeBytes: 470_000_000, verified: true),
        Model(repo: "mlx-community/whisper-small-mlx", label: "Small", sizeBytes: 490_000_000, verified: true),
    ]
    /// The models Settings > Components lists (PB-271: an unverified repo is never offered nor listed).
    public static var listed: [Model] { models.filter(\.verified) }

    /// PB-271, PB-465: the call's real-time factor as a bucket (rules/analytics.yaml > bucket_rtf, the server's list;
    /// the usage log and call_ended send the same words). Until PB-465 the edges were the app's own and the server
    /// dropped every value.
    public static func rtfBucket(_ rtf: Double?) -> String? {
        guard let r = rtf, r >= 0, r.isFinite else { return nil }
        return r < 0.5 ? "0-0.5" : r < 1.0 ? "0.5-1" : r < 2.0 ? "1-2" : "2+"
    }

    /// PB-271, PB-465: the longest queue of waiting segments as a bucket (rules/analytics.yaml > bucket_queue).
    public static func queueBucket(_ n: Int?) -> String? {
        guard let n, n >= 0 else { return nil }
        return n == 0 ? "0" : n == 1 ? "1" : n <= 5 ? "2-5" : n <= 20 ? "6-20" : "21+"
    }

    /// PB-465: call_ended's speech_model, by the exact repo of the call's model (never the path itself).
    public static func telemetryName(repo: String?) -> String? {
        guard let r = repo, !r.isEmpty else { return nil }
        switch r {
        case "mlx-community/whisper-large-v3-turbo": return "turbo"
        case "mlx-community/whisper-large-v3-turbo-q4": return "turbo_q4"
        default: return "other"
        }
    }

    /// PB-271: why the recorder picked what it picked for one power state (asr_model.json > why).
    public struct Why: Equatable {
        /// not_measured, keeps_up, faster, no_offer, too_slow (asr_choice.why)
        public var reason: String
        public var rtf: Double?
        public var maxRtf: Double
        public var model: String
        public init(reason: String, rtf: Double?, maxRtf: Double, model: String) {
            self.reason = reason; self.rtf = rtf; self.maxRtf = maxRtf; self.model = model
        }
    }

    /// The sentence Settings > Components shows under the model in use, as an i18n key and its values; nil when
    /// nothing was measured.
    public static func whyText(_ w: Why?) -> (key: String, values: [String: String])? {
        guard let w, let rtf = w.rtf, w.reason != "not_measured" else { return nil }
        let v = ["default": label(defaultRepo), "rtf": String(format: "%.2f", rtf), "max": String(format: "%.1f", w.maxRtf),
                 "name": label(w.model)]
        switch w.reason {
        case "faster": return ("cmp.speech.why.faster", v)
        case "no_offer": return ("cmp.speech.why.noOffer", v)
        case "too_slow": return ("cmp.speech.why.tooSlow", v)     // PB-343: never "keeps up" for the PB-342 fallback
        default: return ("cmp.speech.why.keepsUp", v)
        }
    }

    /// PB-343: the plain notice in Settings > Components and before a call when this Mac's speech is over the bar.
    public struct SlowNotice: Equatable {
        public var key: String
        public var values: [String: String]
        /// the light model the button switches to (PB-342's rule), and the accurate one the other button keeps
        public var light: String
        public var keep: String
    }

    /// The light model of PB-342's rule: the fastest measured verified model that is not the default, else the lightest
    /// listed (the list is most accurate first). nil when there is none.
    public static func lightRepo(_ s: State, onBattery: Bool) -> String? {
        let cand = listed.map(\.repo).filter { $0 != defaultRepo }
        let measured = cand.compactMap { r in speed(s, repo: r, onBattery: onBattery).map { (r, $0) } }
        return measured.max { $0.1 < $1.1 }?.0 ?? cand.last
    }

    /// The notice for this power state, or nil: nothing was measured, the speed is within the bar, the person already
    /// chose a model (either button writes the choice, so the notice is remembered as answered), or no light model exists.
    public static func slowNotice(_ s: State, onBattery: Bool) -> SlowNotice? {
        guard s.choice == "auto", let w = onBattery ? s.whyBattery : s.whyPower, let rtf = w.rtf,
              w.reason == "too_slow" || w.reason == "no_offer" else { return nil }
        let light = (w.reason == "too_slow" && w.model != defaultRepo) ? w.model : lightRepo(s, onBattery: onBattery)
        guard let light else { return nil }
        let v = ["default": label(defaultRepo), "rtf": String(format: "%.2f", rtf), "max": String(format: "%.1f", w.maxRtf),
                 "light": label(light)]
        let key = w.reason == "too_slow" ? "cmp.speech.slow.body.using" : (rtf > 1.0 ? "cmp.speech.slow.body.behind" : "cmp.speech.slow.body.over")
        return SlowNotice(key: key, values: v, light: light, keep: defaultRepo)
    }

    /// The asr_model.json of an app folder read for the notice (the call banner reads it off the main thread).
    public static func slowNotice(data: Data?, onBattery: Bool) -> SlowNotice? { slowNotice(parse(data), onBattery: onBattery) }

    /// The notice the start banner shows for a readiness verdict: a call that starts (with tips or as a transcript only)
    /// shows it, a blocked call shows only what blocks it.
    public static func bannerNotice(_ n: SlowNotice?, verdict: CallReadiness.Verdict) -> SlowNotice? {
        if case .blocked = verdict { return nil }
        return n
    }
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
        /// PB-271: the reason of each pick (asr_model.json > why)
        public var whyPower: Why?
        public var whyBattery: Why?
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
        if let w = o["why"] as? [String: Any] {
            func one(_ x: Any?) -> Why? {
                guard let d = x as? [String: Any], let r = d["reason"] as? String,
                      let mx = (d["max_rtf"] as? NSNumber)?.doubleValue else { return nil }
                return Why(reason: r, rtf: (d["rtf"] as? NSNumber)?.doubleValue, maxRtf: mx,
                           model: (d["model"] as? String) ?? defaultRepo)
            }
            s.whyPower = one(w["power"])
            s.whyBattery = one(w["battery"])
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
