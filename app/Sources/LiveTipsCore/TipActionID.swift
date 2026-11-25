import Foundation
import CryptoKit

/// PB-91 (CQ2): the card id written to <stem>.actions.jsonl on hide and pin. The tips window's ids are 'u:<uid>' for
/// engine cards, 'c:<prepared card id>' (an id the prep model chose, it can be a slug of the card's topic) and
/// 'g:<kind>|<t>|<gist>' (feed.js) for cards without either, which holds card text (a fact card's title). Only 'u:'
/// ids are kept as they are; every other id becomes 'h:' and the first 16 hex of its SHA-256, so the file never holds
/// card text and the same card always maps to the same id (a pin and its unpin still pair up).
public enum TipActionID {
    public static func stored(_ id: String) -> String {
        if id.hasPrefix("u:") { return String(id.prefix(80)) }
        return "h:" + SHA256.hash(data: Data(id.utf8)).prefix(8).map { String(format: "%02x", $0) }.joined()
    }
}
