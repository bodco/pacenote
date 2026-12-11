import Foundation

/// PB-189: which Keychain item holds the keys (Notion, HubSpot, Claude and the rest) of which Pacenote account.
/// Before this, one item served the whole Mac, so a second account silently used the first one's keys. Pure rules only
/// (CoreChecks); the Keychain work is in SecretStore.
///
/// The old item `pacenote_secrets` is never moved, so a single-account person keeps their keys with no prompt and no new
/// Keychain "allow access" question: the first account that signs in (or the one whose session is already in that item)
/// owns it. Every later account gets its own item `pacenote_secrets.<account id>`.
public enum KeyScope {
    public static let legacyItem = "pacenote_secrets"

    public struct State: Codable, Equatable {
        /// The account that owns the old, unscoped item. Nil until the first account is known.
        public var legacyOwner: String?
        /// The account whose item is in use now (kept after a sign-out: the keys stay with that account).
        public var active: String?
        /// Accounts that have their own scoped item, most recent last.
        public var scoped: [String] = []
        public init(legacyOwner: String? = nil, active: String? = nil, scoped: [String] = []) {
            self.legacyOwner = legacyOwner; self.active = active; self.scoped = scoped
        }
    }

    /// An account id as part of an item name: lowercase letters, digits and dashes only.
    public static func clean(_ id: String) -> String {
        String(id.lowercased().filter { $0.isLetter || $0.isNumber || $0 == "-" }.prefix(64))
    }

    /// The Keychain account name of the item for an account (nil: no account known yet, the old item).
    public static func item(for account: String?, _ s: State) -> String {
        guard let a = account, !a.isEmpty, s.legacyOwner != nil, s.legacyOwner != a else { return legacyItem }
        return legacyItem + "." + clean(a)
    }

    /// The item in use now.
    public static func activeItem(_ s: State) -> String { item(for: s.active, s) }

    /// The keys that "Use them" copies to the new account. The session, the sign-in lock, the series salt and the Google
    /// accounts belong to the person or the Mac sign-in, not to a service key, and are never copied.
    public static let copyable: [String] = ["claude_api_key", "openai_api_key", "gemini_api_key", "claude_workspace_id",
                                            "notion_token", "notion_oauth", "hubspot_service_key"]

    /// The values "Use them" takes from the other account's item.
    public static func copy(_ values: [String: String]) -> [String: String] {
        values.filter { copyable.contains($0.key) && !$0.value.isEmpty }
    }

    /// The key names (never values) of a list, only those that hold a service key, in a fixed order.
    public static func keyNames(_ names: Set<String>) -> [String] { copyable.filter { names.contains($0) } }

    public struct Decision: Equatable {
        public var state: State
        /// Another account's keys were found and the new account has none: ask "Use them / Start clean".
        public var foreign: String?
    }

    /// An account signs in. `holders` are the accounts whose item holds service keys now (the old item counts for its
    /// owner), most recent first. The old item's first owner is claimed without a question (the single-account case).
    public static func signIn(account: String, state: State, holders: [String]) -> Decision {
        var s = state
        var foreign: String?
        if s.legacyOwner == nil {
            s.legacyOwner = account            // first account on this Mac, or an upgrade: the old item is theirs
        } else if !holders.contains(account) {
            foreign = holders.first { $0 != account }
        }
        s.active = account
        if item(for: account, s) != legacyItem { s.scoped.removeAll { $0 == account }; s.scoped.append(account) }
        return Decision(state: s, foreign: foreign)
    }

    /// Which accounts to look at for keys, most recent first: the account used last, then the rest.
    public static func candidates(_ s: State) -> [String] {
        var out: [String] = []
        for a in [s.active] + s.scoped.reversed().map({ Optional($0) }) + [s.legacyOwner] {
            if let a, !out.contains(a) { out.append(a) }
        }
        return out
    }

    /// Every Keychain account name Pacenote may have used on this Mac, for the full reset.
    public static func allItems(_ s: State) -> [String] {
        [legacyItem] + s.scoped.map { legacyItem + "." + clean($0) }
    }

    /// The reset message: which keys were removed, by name.
    public static func resetNames(_ names: Set<String>) -> [String] { keyNames(names) + (names.contains("google_accounts") ? ["google_accounts"] : []) }
}
