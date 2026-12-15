import Foundation

/// PB-250 (owner 15.12): the call type a call starts with. The type picked in the tips window (client call, client
/// stand-up, internal daily, PM stand-up, 1:1, rehearsal) is kept for the whole meeting series (the project and the
/// title key, as CommitmentRegister.seriesKey); the window's reset forgets it, and the call type comes from the calendar
/// again. The engine works out a type from the calendar (livetips_m0/call_mode.py) when the request says "auto".
public enum CallModeDefaults {
    public static let kinds = ["client_call", "client_standup", "internal_daily", "pm_standup", "one_on_one", "rehearsal"]

    /// UserDefaults key of the type kept for one series: the start request's slug and the call's title.
    public static func storageKey(slug: String, title: String) -> String {
        "callKind." + CommitmentRegister.seriesKey(project: slug, title: title)
    }

    /// A type as the engine takes it, else nil.
    public static func clean(_ value: String?) -> String? {
        let v = (value ?? "").trimmingCharacters(in: .whitespaces).lowercased()
        return kinds.contains(v) ? v : nil
    }

    /// Remembers a type picked in the tips window for this series; "auto" (the reset) or an unknown value forgets it.
    /// A call with no project or no title keeps nothing.
    public static func remember(_ value: String, slug: String, title: String, in defaults: UserDefaults) {
        guard !slug.isEmpty, !CallSeriesBook.titleKey(title).isEmpty else { return }
        if let v = clean(value) { defaults.set(v, forKey: storageKey(slug: slug, title: title)) }
        else { defaults.removeObject(forKey: storageKey(slug: slug, title: title)) }
    }

    /// The type kept for this series, nil when none.
    public static func remembered(slug: String, title: String, in defaults: UserDefaults) -> String? {
        guard !slug.isEmpty, !CallSeriesBook.titleKey(title).isEmpty else { return nil }
        return clean(defaults.string(forKey: storageKey(slug: slug, title: title)))
    }

    /// What the start request sends as `call_kind`: the series' type, else "auto" (from the calendar).
    public static func request(slug: String, title: String, in defaults: UserDefaults) -> String {
        remembered(slug: slug, title: title, in: defaults) ?? "auto"
    }
}
