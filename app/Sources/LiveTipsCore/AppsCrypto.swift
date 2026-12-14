import CryptoKit
import Foundation

/// PB-162 T1 (spec docs/specs/PB-162-ai-routes-v1.md, 8.1 and 8.3): the crypto of the AI routes for other apps, the
/// executor's half. The Python reference client (spikes/m0/livetips_m0/apps_crypto.py) is the other half; both read the
/// same vectors (Fixtures/pb162_crypto_vectors.json).
///
/// - Seal: HPKE (RFC 9180) base mode, DHKEM(X25519, HKDF-SHA256), HKDF-SHA256, ChaCha20-Poly1305, single shot, a fresh
///   ephemeral key per message. Wire: enc (32 bytes) || ciphertext. `token_id` and `executor_id` are bound through the
///   HPKE info (label || lp(token_id) || lp(executor_id)); the AEAD associated data is empty, as in the Python client.
/// - Token split: HKDF-SHA256 of the 32-byte token secret, empty salt, two labels: server bearer and request key.
/// - Proof: HMAC-SHA256 with the request key over the length-prefixed fields and SHA-256 of the rest of the body.
/// - Ed25519 signing of the routes answer (6.1). CryptoKit's signatures are randomized, so only verification is compared.
public enum AppsCrypto {
    public struct OpenFailed: Error, Equatable { public init() {} }

    public enum Purpose: String, CaseIterable {
        case ask, result
        public var label: String { self == .ask ? AppsCrypto.labels["ask_info"]! : AppsCrypto.labels["result_info"]! }
    }

    public static let suite = HPKE.Ciphersuite(kem: .Curve25519_HKDF_SHA256, kdf: .HKDF_SHA256, aead: .chaChaPoly)
    public static let kemID = 0x0020, kdfID = 0x0001, aeadID = 0x0003
    public static let encLength = 32
    public static let secretLength = 32
    public static let labels: [String: String] = [
        "ask_info": "pacenote/v1/ai/ask",
        "result_info": "pacenote/v1/ai/result",
        "server_bearer": "pacenote/v1/ai/token/server-bearer",
        "request_key": "pacenote/v1/ai/token/request-key",
        "proof": "pacenote/v1/ai/proof",
    ]

    /// 4-byte big-endian length, then the bytes: no field can slide into the next.
    public static func lp(_ d: Data) -> Data {
        let n = UInt32(d.count)
        return Data([UInt8(n >> 24 & 0xFF), UInt8(n >> 16 & 0xFF), UInt8(n >> 8 & 0xFF), UInt8(n & 0xFF)]) + d
    }

    public static func info(_ purpose: Purpose, tokenID: String, executorID: String) -> Data {
        Data(purpose.label.utf8) + lp(Data(tokenID.utf8)) + lp(Data(executorID.utf8))
    }

    /// enc || ciphertext for an X25519 public key (32 raw bytes).
    public static func seal(_ plaintext: Data, to publicKey: Data, purpose: Purpose, tokenID: String, executorID: String) throws -> Data {
        let pk = try Curve25519.KeyAgreement.PublicKey(rawRepresentation: publicKey)
        var sender = try HPKE.Sender(recipientKey: pk, ciphersuite: suite, info: info(purpose, tokenID: tokenID, executorID: executorID))
        let ciphertext = try sender.seal(plaintext)
        return sender.encapsulatedKey + ciphertext
    }

    /// The plaintext, or `OpenFailed` (wrong key, a changed byte, another token, executor or purpose; no detail on purpose).
    public static func open(_ sealed: Data, privateKey: Data, purpose: Purpose, tokenID: String, executorID: String) throws -> Data {
        guard sealed.count >= encLength + 16 else { throw OpenFailed() }
        do {
            let sk = try Curve25519.KeyAgreement.PrivateKey(rawRepresentation: privateKey)
            var recipient = try HPKE.Recipient(privateKey: sk, ciphersuite: suite,
                                               info: info(purpose, tokenID: tokenID, executorID: executorID),
                                               encapsulatedKey: Data(sealed.prefix(encLength)))
            return try recipient.open(Data(sealed.dropFirst(encLength)))
        } catch {
            throw OpenFailed()
        }
    }

    public struct TokenKeys: Equatable {
        /// Sent to the server once, which keeps only its hash.
        public let serverBearer: Data
        /// Never leaves the executor (Keychain, T14) and the client app.
        public let requestKey: Data
    }

    /// nil when the secret is not 32 bytes.
    public static func split(tokenSecret: Data) -> TokenKeys? {
        guard tokenSecret.count == secretLength else { return nil }
        func derive(_ label: String) -> Data {
            HKDF<SHA256>.deriveKey(inputKeyMaterial: SymmetricKey(data: tokenSecret), info: Data(label.utf8), outputByteCount: 32)
                .withUnsafeBytes { Data($0) }
        }
        return TokenKeys(serverBearer: derive(labels["server_bearer"]!), requestKey: derive(labels["request_key"]!))
    }

    public struct ProofFields: Equatable {
        public var tokenID, executorID, clientRequestID, issuedAt, replyKey: String
        /// The rest of the body as bytes; its canonical encoding is set in T13.
        public var bodyRest: Data
        public init(tokenID: String, executorID: String, clientRequestID: String, issuedAt: String, replyKey: String, bodyRest: Data) {
            self.tokenID = tokenID; self.executorID = executorID; self.clientRequestID = clientRequestID
            self.issuedAt = issuedAt; self.replyKey = replyKey; self.bodyRest = bodyRest
        }
    }

    public static func proofInput(_ f: ProofFields) -> Data {
        var out = Data(labels["proof"]!.utf8)
        for s in [f.tokenID, f.executorID, f.clientRequestID, f.issuedAt, f.replyKey] { out += lp(Data(s.utf8)) }
        return out + lp(Data(SHA256.hash(data: f.bodyRest)))
    }

    public static func proof(requestKey: Data, _ f: ProofFields) -> Data {
        Data(HMAC<SHA256>.authenticationCode(for: proofInput(f), using: SymmetricKey(data: requestKey)))
    }

    /// Constant-time comparison.
    public static func proofIsValid(_ given: Data, requestKey: Data, _ f: ProofFields) -> Bool {
        HMAC<SHA256>.isValidAuthenticationCode(given, authenticating: proofInput(f), using: SymmetricKey(data: requestKey))
    }

    public static func signingPublicKey(seed: Data) throws -> Data {
        try Curve25519.Signing.PrivateKey(rawRepresentation: seed).publicKey.rawRepresentation
    }

    public static func sign(_ message: Data, seed: Data) throws -> Data {
        try Curve25519.Signing.PrivateKey(rawRepresentation: seed).signature(for: message)
    }

    public static func verify(_ signature: Data, of message: Data, publicKey: Data) -> Bool {
        guard let pk = try? Curve25519.Signing.PublicKey(rawRepresentation: publicKey) else { return false }
        return pk.isValidSignature(signature, for: message)
    }
}
