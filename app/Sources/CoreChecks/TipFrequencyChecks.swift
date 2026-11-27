import Foundation
import LiveTipsCore

/// PB-121 (SX12): Settings > Tips > Tip frequency (Fewer / Normal / More / Off).
func tipFrequencyPB121() {
    let old = try? JSONDecoder().decode(AppConfig.self, from: Data("{\"uiLanguage\":\"uk\"}".utf8))
    expect(old?.tipFrequency == "normal" && AppConfig().tipFrequency == "normal", "PB-121: a config without the key is Normal")
    for level in ["fewer", "normal", "more", "off"] {
        var c = AppConfig(); c.tipFrequency = level
        let back = (try? JSONEncoder().encode(c)).flatMap { try? JSONDecoder().decode(AppConfig.self, from: $0) }
        expect(back?.tipFrequency == level, "PB-121: \(level) is saved and read back")
    }
    let odd = try? JSONDecoder().decode(AppConfig.self, from: Data("{\"tipFrequency\":\"loud\"}".utf8))
    expect(odd?.tipFrequency == "normal", "PB-121: an unknown level reads as Normal")
    expect(TipFrequency.clean("MORE") == "more" && TipFrequency.clean("") == "normal", "PB-121: the sidecar value is clean")
}
