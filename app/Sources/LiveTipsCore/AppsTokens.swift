import CryptoKit
import Foundation
import LocalAuthentication
import Security

/// PB-162 T14 (spec docs/specs/PB-162-ai-routes-v1.md, 8.1 and 8.3): app tokens on the executor (this Mac). Create: the
/// person confirms, a random secret is made, split by HKDF (`AppsCrypto.split`), the SHA-256 of the server bearer is
/// registered over the signed-in connection, the request key goes to the Keychain only, and the token string is returned
/// once. Revoke: the person confirms, the request key is deleted first, then the server is told.
///
/// The three things that touch the world are injected (`AppsTokenConfirm`, `AppsTokenServer`, `AppsTokenVault`), so
/// CoreChecks runs the whole flow on fakes and never reaches the real Keychain or Touch ID. Nothing here writes the secret,
/// the bearer, the request key or the string to a file or a log, and no error carries one.
public enum AppsTokens {
    public static let scopes = ["ai:ask", "ai:read"]
    public static let nameLimit = 80
    public static let stringPrefix = "pnat1."     // the prefix the phone's parser reads (server phone/askcrypto.js)

    public enum Purpose { case create, revoke }

    public enum Failure: Error, Equatable {
        case notConfirmed                              // the person said no (or Touch ID was not available): nothing was done
        case badName, badScopes
        case vault                                     // the Keychain could not give the keys or keep the request key
        case server(status: Int, type: String?)        // the server refused: its status and problem type only
        case unreachable                               // no answer from the server
    }

    /// What the server needs and returns, without any secret: the bearer travels as its hash.
    public struct Registered: Equatable { public let id: String; public init(id: String) { self.id = id } }

    /// The five fields of the token string (8.1).
    public struct Fields: Equatable, CustomStringConvertible, CustomDebugStringConvertible {
        public var description: String { "AppsTokens.Fields(token_id: \(tokenID))" }       // never the secret
        public var debugDescription: String { description }
        public let tokenID, executorID: String
        public let secret, encPublicKey, signingPublicKey: Data
        public init(tokenID: String, executorID: String, secret: Data, encPublicKey: Data, signingPublicKey: Data) {
            self.tokenID = tokenID; self.executorID = executorID; self.secret = secret
            self.encPublicKey = encPublicKey; self.signingPublicKey = signingPublicKey
        }
    }

    // MARK: the string

    /// `pnat1.` + base64url (no padding) of a JSON object with exactly five members. Pinned in spec 8.1.
    public static func encode(_ f: Fields) -> String {
        let o: [String: String] = ["token_id": f.tokenID, "executor_id": f.executorID, "secret": b64(f.secret),
                                   "enc_pk": b64(f.encPublicKey), "sign_pk": b64(f.signingPublicKey)]
        let json = (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])) ?? Data()
        return stringPrefix + b64(json)
    }

    /// nil unless the string holds exactly the five fields and the keys have their lengths.
    public static func decode(_ s: String) -> Fields? {
        guard s.hasPrefix(stringPrefix), let json = unb64(String(s.dropFirst(stringPrefix.count))),
              let o = (try? JSONSerialization.jsonObject(with: json)) as? [String: String],
              Set(o.keys) == ["token_id", "executor_id", "secret", "enc_pk", "sign_pk"],
              let id = o["token_id"], let ex = o["executor_id"], !id.isEmpty, !ex.isEmpty,
              let secret = unb64(o["secret"] ?? ""), secret.count == AppsCrypto.secretLength,
              let enc = unb64(o["enc_pk"] ?? ""), enc.count == 32, let sig = unb64(o["sign_pk"] ?? ""), sig.count == 32
        else { return nil }
        return Fields(tokenID: id, executorID: ex, secret: secret, encPublicKey: enc, signingPublicKey: sig)
    }

    public static func b64(_ d: Data) -> String {
        d.base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }
    public static func unb64(_ s: String) -> Data? {
        var t = s.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        while t.count % 4 != 0 { t += "=" }
        return Data(base64Encoded: t)
    }

    // MARK: the bearer text and its hash

    /// The server bearer as the text a client app sends in `Authorization: Bearer`: lowercase hex of the 32 HKDF bytes
    /// (64 characters: no dot, never starts with `pna_`, as the server requires). Pinned in spec 8.1.
    public static func bearerText(_ serverBearer: Data) -> String { serverBearer.map { String(format: "%02x", $0) }.joined() }

    /// What is registered: lowercase hex SHA-256 of the bearer text (the server hashes the text it receives).
    public static func bearerHash(_ serverBearer: Data) -> String {
        SHA256.hash(data: Data(bearerText(serverBearer).utf8)).map { String(format: "%02x", $0) }.joined()
    }

    // MARK: injected parts

    public protocol AppsTokenConfirm { func confirm(_ purpose: Purpose) async -> Bool }

    public protocol AppsTokenServer {
        /// POST /v1/ai/tokens with name, scopes, executor_id, bearer_hash, expires_at only. Throws `Failure`.
        func register(name: String, scopes: [String], executorID: String, bearerHash: String, expiresAt: String?) async throws -> Registered
        /// DELETE /v1/ai/tokens/{id}; a 404 (gone already) is a success. Throws `Failure`.
        func revoke(tokenID: String) async throws
    }

    /// The executor's public identity: what goes into every token string.
    public struct Identity: Equatable {
        public let executorID: String
        public let encPublicKey, signingPublicKey: Data
        public init(executorID: String, encPublicKey: Data, signingPublicKey: Data) {
            self.executorID = executorID; self.encPublicKey = encPublicKey; self.signingPublicKey = signingPublicKey
        }
    }

    /// The Keychain side. There is no call that returns a request key: it is used inside `withRequestKey` only.
    public protocol AppsTokenVault {
        /// The executor's identity, made once on first use and then the same.
        func identity() -> Identity?
        func storeRequestKey(_ key: Data, tokenID: String) -> Bool
        /// true when the key is gone afterwards (also when there was none).
        func deleteRequestKey(tokenID: String) -> Bool
        /// Runs `body` with the key of a token this executor made; nil, without running it, when there is none (revoked).
        func withRequestKey<T>(tokenID: String, _ body: (Data) -> T) -> T?
        /// The executor's private keys (encryption key, signing seed) for the seal and the signed routes answer (T15).
        func withExecutorSecrets<T>(_ body: (_ encPrivateKey: Data, _ signingSeed: Data) -> T) -> T?
    }

    // MARK: create and revoke

    /// The token string, shown once by the caller (copy or QR, T16). `Created` never prints the string.
    public struct Created: CustomStringConvertible, CustomDebugStringConvertible {
        public var description: String { "AppsTokens.Created(token_id: \(tokenID))" }       // never the string
        public var debugDescription: String { description }
        public let tokenID: String
        public let tokenString: String
    }

    public static func create(name: String, scopes want: [String], expiresAt: String? = nil, confirm: AppsTokenConfirm,
                              server: AppsTokenServer, vault: AppsTokenVault,
                              randomSecret: () -> Data = { SymmetricKey(size: .bits256).withUnsafeBytes { Data($0) } }) async throws -> Created {
        let clean = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty, clean.count <= nameLimit else { throw Failure.badName }
        guard !want.isEmpty, want.count <= scopes.count, Set(want).count == want.count, want.allSatisfy(scopes.contains) else { throw Failure.badScopes }
        guard await confirm.confirm(.create) else { throw Failure.notConfirmed }
        guard let me = vault.identity() else { throw Failure.vault }
        let secret = randomSecret()
        guard let keys = AppsCrypto.split(tokenSecret: secret) else { throw Failure.vault }
        let reg = try await server.register(name: clean, scopes: want, executorID: me.executorID, bearerHash: bearerHash(keys.serverBearer),
                                            expiresAt: expiresAt)
        // The server sets the id, so the key can only be kept now. Without it the token could never be used: take it back.
        guard vault.storeRequestKey(keys.requestKey, tokenID: reg.id) else {
            try? await server.revoke(tokenID: reg.id)
            throw Failure.vault
        }
        let s = encode(Fields(tokenID: reg.id, executorID: me.executorID, secret: secret, encPublicKey: me.encPublicKey,
                              signingPublicKey: me.signingPublicKey))
        return Created(tokenID: reg.id, tokenString: s)
    }

    /// Revoke: confirm, delete the request key (from then on every request of the token is refused here, even when the
    /// server keeps relaying it), then tell the server. A failed server call leaves the token dead on this Mac and is
    /// thrown so the caller can say so and retry (a retry works with the key already gone).
    public static func revoke(tokenID: String, confirm: AppsTokenConfirm, server: AppsTokenServer, vault: AppsTokenVault) async throws {
        guard await confirm.confirm(.revoke) else { throw Failure.notConfirmed }
        let gone = vault.deleteRequestKey(tokenID: tokenID)
        try await server.revoke(tokenID: tokenID)
        if !gone { throw Failure.vault }
    }

    /// The proof check of a request (8.3) with the key taken from the vault inside the call. false for a token this
    /// executor did not make or has revoked.
    public static func proofIsValid(_ given: Data, _ f: AppsCrypto.ProofFields, vault: AppsTokenVault) -> Bool {
        vault.withRequestKey(tokenID: f.tokenID) { AppsCrypto.proofIsValid(given, requestKey: $0, f) } ?? false
    }
}

// MARK: the Keychain item

/// Where the vault's one record lives: the Keychain in the app, memory in CoreChecks.
public protocol AppsItemIO {
    func read() -> Data?
    func write(_ data: Data) -> Bool
}

/// PB-162 T14: the executor's keys and the request keys of its tokens in ONE dedicated Keychain item (not the combined
/// secrets item, whose cache hands values to any `get`), one item per Pacenote account (PB-189 scope). Not cached: each
/// use reads the item, so a deleted key is gone at once.
public final class AppsKeyVault: AppsTokens.AppsTokenVault {
    struct Record: Codable, Equatable {
        var executorID = "", encKey = "", signSeed = ""
        var requestKeys: [String: String] = [:]
    }

    private let io: AppsItemIO
    private static let sharedLock = NSLock()        // one lock for every vault object: a create and a revoke never write over each other
    private var lock: NSLock { Self.sharedLock }
    private let makeID: () -> String

    public init(io: AppsItemIO, makeID: @escaping () -> String = { "ex_" + (0..<8).map { _ in String(format: "%02x", UInt8.random(in: 0...255)) }.joined() }) {
        self.io = io; self.makeID = makeID
    }

    /// The Keychain item of this install's active Pacenote account.
    public static func keychain(service: String) -> AppsKeyVault { AppsKeyVault(io: KeychainItem(service: service)) }

    /// PB-385: the same item for the link's supervisor. `interactive` false never shows a Keychain prompt (a read that
    /// would need one fails and reads as unreadable): the supervisor uses it during a call.
    public static func keychain(service: String, interactive: Bool) -> AppsKeyVault {
        AppsKeyVault(io: KeychainItem(service: service, interactive: interactive))
    }

    private func load() -> Record? {
        guard let d = io.read() else { return Record() }
        return try? JSONDecoder().decode(Record.self, from: d)       // an unreadable item is not overwritten: nil
    }
    private func save(_ r: Record) -> Bool {
        guard let d = try? JSONEncoder().encode(r) else { return false }
        return io.write(d)
    }

    /// The record with an executor in it, made and saved on first use.
    private func withExecutor() -> Record? {
        guard var r = load() else { return nil }
        if !r.executorID.isEmpty, !r.encKey.isEmpty, !r.signSeed.isEmpty { return r }
        r.executorID = makeID()
        r.encKey = Curve25519.KeyAgreement.PrivateKey().rawRepresentation.base64EncodedString()
        r.signSeed = Curve25519.Signing.PrivateKey().rawRepresentation.base64EncodedString()
        return save(r) ? r : nil
    }

    public func identity() -> AppsTokens.Identity? {
        lock.lock(); defer { lock.unlock() }
        guard let r = withExecutor(), let enc = Data(base64Encoded: r.encKey), let seed = Data(base64Encoded: r.signSeed),
              let ep = try? Curve25519.KeyAgreement.PrivateKey(rawRepresentation: enc).publicKey.rawRepresentation,
              let sp = try? AppsCrypto.signingPublicKey(seed: seed) else { return nil }
        return AppsTokens.Identity(executorID: r.executorID, encPublicKey: ep, signingPublicKey: sp)
    }

    /// The executor's id when it exists. Unlike `identity()` it never makes one: a screen that only looks must not write the Keychain.
    public func existingExecutorID() -> String? {
        lock.lock(); defer { lock.unlock() }
        guard let d = io.read(), let r = try? JSONDecoder().decode(Record.self, from: d), !r.executorID.isEmpty else { return nil }
        return r.executorID
    }

    public func storeRequestKey(_ key: Data, tokenID: String) -> Bool {
        lock.lock(); defer { lock.unlock() }
        guard key.count == 32, !tokenID.isEmpty, var r = load() else { return false }
        r.requestKeys[tokenID] = key.base64EncodedString()
        return save(r)
    }

    public func deleteRequestKey(tokenID: String) -> Bool {
        lock.lock(); defer { lock.unlock() }
        guard var r = load() else { return false }
        guard r.requestKeys[tokenID] != nil else { return true }
        r.requestKeys[tokenID] = nil
        return save(r)
    }

    public func withRequestKey<T>(tokenID: String, _ body: (Data) -> T) -> T? {
        lock.lock()
        let key = load()?.requestKeys[tokenID].flatMap { Data(base64Encoded: $0) }
        lock.unlock()
        guard let key else { return nil }
        return body(key)
    }

    public func withExecutorSecrets<T>(_ body: (Data, Data) -> T) -> T? {
        lock.lock()
        let r = withExecutor()
        lock.unlock()
        guard let r, let enc = Data(base64Encoded: r.encKey), let seed = Data(base64Encoded: r.signSeed) else { return nil }
        return body(enc, seed)
    }

    // MARK: PB-385: what the link's supervisor reads (it never makes an executor and tells "none" from "unreadable")

    /// The executor's id: `.absent` when none was made yet, `.unreadable` when the item could not be read.
    public func executorIDLookup() -> AppsLink.Lookup<String> {
        lock.lock(); defer { lock.unlock() }
        guard let r = load() else { return .unreadable }
        return r.executorID.isEmpty ? .absent : .found(r.executorID)
    }

    /// Runs `body` with the request key of a token: `.absent` when this executor has no key for it (never made here, or
    /// revoked), `.unreadable` when the item could not be read (then nothing may be said about the token).
    public func requestKeyLookup<T>(tokenID: String, _ body: (Data) -> T) -> AppsLink.Lookup<T> {
        lock.lock()
        let r = load()
        lock.unlock()
        guard let r else { return .unreadable }
        guard let s = r.requestKeys[tokenID] else { return .absent }
        guard let key = Data(base64Encoded: s) else { return .unreadable }
        return .found(body(key))
    }

    /// The executor's private keys, only when an executor exists: unlike `withExecutorSecrets` it never makes one.
    public func existingExecutorSecrets<T>(_ body: (_ encPrivateKey: Data, _ signingSeed: Data) -> T) -> AppsLink.Lookup<T> {
        lock.lock()
        let r = load()
        lock.unlock()
        guard let r else { return .unreadable }
        guard !r.executorID.isEmpty, !r.encKey.isEmpty, !r.signSeed.isEmpty else { return .absent }
        guard let enc = Data(base64Encoded: r.encKey), let seed = Data(base64Encoded: r.signSeed) else { return .unreadable }
        return .found(body(enc, seed))
    }

    /// One generic password, account `pacenote_apps_<item of the active Pacenote account>`. Values are never logged.
    struct KeychainItem: AppsItemIO {
        let service: String
        /// PB-385: false = never a Keychain prompt (the supervisor during a call).
        var interactive = true
        private var query: [String: Any] {
            [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
             kSecAttrAccount as String: "pacenote_apps_" + SecretStore.currentItem]
        }
        func read() -> Data? {
            var q = query
            q[kSecReturnData as String] = true
            q[kSecMatchLimit as String] = kSecMatchLimitOne
            if !interactive {
                let ctx = LAContext()
                ctx.interactionNotAllowed = true
                q[kSecUseAuthenticationContext as String] = ctx
            }
            var out: AnyObject?
            let st = SecItemCopyMatching(q as CFDictionary, &out)
            if st == errSecItemNotFound { return nil }
            return st == errSecSuccess ? out as? Data : Data("x".utf8)      // unreadable (denied): a value that does not parse, so nothing is overwritten
        }
        func write(_ data: Data) -> Bool {
            var q = query
            if !interactive {
                let ctx = LAContext()
                ctx.interactionNotAllowed = true
                q[kSecUseAuthenticationContext as String] = ctx
            }
            let st = SecItemUpdate(q as CFDictionary, [kSecValueData as String: data] as CFDictionary)
            if st == errSecSuccess { return true }
            guard st == errSecItemNotFound else { return false }
            var add = query
            add[kSecValueData as String] = data
            add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
            add[kSecAttrLabel as String] = "Pacenote app tokens"
            return SecItemAdd(add as CFDictionary, nil) == errSecSuccess
        }
    }
}
