import Foundation
import CryptoKit

/// PB-91 (CQ2): the card id written to <stem>.actions.jsonl on hide and pin. The tips window's ids are 'u:<uid>' for
/// engine cards, 'c:<prepared card id>' (an id the prep model chose) and 'g:<kind>|<t>|<gist>' (feed.js) for cards
/// without either. Any of them can hold card text: a sales tip's uid is 'sales-<kind>-<what or name>' (sales.py), a
/// fact card's 'g:' id carries its title. So every id is stored as 'h:' and the first 16 hex of the SHA-256 of the
/// whole id as the window sends it (UTF-8, prefix included): the file never holds card text, the same card always maps
/// to the same id (a pin and its unpin still pair up), and a later join can hash 'u:' + a tips.jsonl uid the same way.
public enum TipActionID {
    public static func stored(_ id: String) -> String {
        "h:" + SHA256.hash(data: Data(id.utf8)).prefix(8).map { String(format: "%02x", $0) }.joined()
    }
}
