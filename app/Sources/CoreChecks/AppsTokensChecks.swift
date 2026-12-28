import CryptoKit
import Foundation
import LiveTipsCore

/// PB-162 T14: app tokens on the executor, on fakes only (no real Keychain, no Touch ID, no network). The token secret and
/// keys here are made in the check from the shared vectors' labels; no key material is added to Fixtures/.
private final class MemoryItem: AppsItemIO {
    var data: Data?
    var writes = 0
    var failWrites = false
    func read() -> Data? { data }
    func write(_ d: Data) -> Bool { if failWrites { return false }; data = d; writes += 1; return true }
}

private final class FakeConfirm: AppsTokens.AppsTokenConfirm {
    var answer = true
    var asked: [AppsTokens.Purpose] = []
    func confirm(_ purpose: AppsTokens.Purpose) async -> Bool { asked.append(purpose); return answer }
}

private final class FakeServer: AppsTokens.AppsTokenServer {
    var registered: [[String: Any]] = []
    var revoked: [String] = []
    var order: [String] = []
    var registerError: AppsTokens.Failure?
    var revokeError: AppsTokens.Failure?
    var onRevoke: (() -> Void)?
    func register(name: String, scopes: [String], executorID: String, bearerHash: String, expiresAt: String?) async throws -> AppsTokens.Registered {
        if let e = registerError { throw e }
        registered.append(["name": name, "scopes": scopes, "executor_id": executorID, "bearer_hash": bearerHash, "expires_at": expiresAt as Any])
        return AppsTokens.Registered(id: "tok_\(registered.count)")
    }
    func revoke(tokenID: String) async throws {
        order.append("server")
        onRevoke?()
        revoked.append(tokenID)
        if let e = revokeError { throw e }
    }
}

private func hexOf(_ d: Data) -> String { d.map { String(format: "%02x", $0) }.joined() }

func appsTokensPB162() async {
    typealias T = AppsTokens
    let secret = Data((0..<32).map { UInt8($0 &* 7 &+ 3) })
    let keys = AppsCrypto.split(tokenSecret: secret)!

    func fresh() -> (MemoryItem, AppsKeyVault, FakeServer, FakeConfirm) {
        let io = MemoryItem()
        return (io, AppsKeyVault(io: io, makeID: { "ex_mike" }), FakeServer(), FakeConfirm())
    }
    /// Everything a token run could leak: the secret, bearer, request key and string, as hex, base64 and base64url.
    func forms(_ d: Data) -> [String] { [hexOf(d), d.base64EncodedString(), T.b64(d)] }
    func leaks(_ text: String, _ extra: [Data] = []) -> Bool {
        ([secret, keys.serverBearer, keys.requestKey] + extra).flatMap(forms).contains { text.contains($0) }
    }

    // the string: five fields and nothing else, round trip, a damaged one is refused
    let id = T.Identity(executorID: "ex_mike", encPublicKey: Data(repeating: 1, count: 32), signingPublicKey: Data(repeating: 2, count: 32))
    let f = T.Fields(tokenID: "tok_9", executorID: id.executorID, secret: secret, encPublicKey: id.encPublicKey, signingPublicKey: id.signingPublicKey)
    let s = T.encode(f)
    expect(s.hasPrefix("pnat1.") && !s.contains("=") && !s.contains(" "), "PB-162 T14: the string is one token with the prefix the phone reads")
    expect(T.decode(s) == f, "PB-162 T14: the string round-trips its five fields")
    expect(!leaks(String(describing: f)) && !leaks(String(reflecting: f)) && !leaks("\(f)") && !String(reflecting: f).contains(s),
           "PB-162 T14: printing the fields shows no secret")
    let json = T.unb64(String(s.dropFirst(T.stringPrefix.count))).flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] } ?? [:]
    expect(Set(json.keys) == ["token_id", "executor_id", "secret", "enc_pk", "sign_pk"], "PB-162 T14: the string holds exactly the five fields")
    expect(!s.contains(hexOf(keys.requestKey)) && !forms(keys.requestKey).contains { s.contains($0) }
           && !forms(keys.serverBearer).contains { s.contains($0) }, "PB-162 T14: the string holds neither the bearer nor the request key")
    expect(T.decode("pnat1.") == nil && T.decode("x" + s) == nil && T.decode(String(s.dropLast(4))) == nil, "PB-162 T14: a damaged string is refused")
    let extra = T.b64(Data("{\"token_id\":\"t\",\"executor_id\":\"e\",\"secret\":\"\(T.b64(secret))\",\"enc_pk\":\"\(T.b64(id.encPublicKey))\",\"sign_pk\":\"\(T.b64(id.signingPublicKey))\",\"x\":\"y\"}".utf8))
    expect(T.decode("pnat1." + extra) == nil, "PB-162 T14: a sixth field is refused")

    // the bearer text and its hash: lowercase hex, no dot, not pna_, the server's hash of the text
    let bt = T.bearerText(keys.serverBearer)
    expect(bt.count == 64 && !bt.contains(".") && !bt.hasPrefix("pna_") && bt == bt.lowercased(), "PB-162 T14: bearer text is 64 hex characters")
    expect(T.bearerHash(keys.serverBearer) == hexOf(Data(SHA256.hash(data: Data(bt.utf8)))) && T.bearerHash(keys.serverBearer).count == 64,
           "PB-162 T14: the registered hash is SHA-256 of the bearer text")

    // create: confirm, register the hash only, keep the request key in the vault, show the string once
    do {
        let (io, vault, server, confirm) = fresh()
        let made = try? await T.create(name: "  Mike's notes app ", scopes: ["ai:ask"], confirm: confirm, server: server, vault: vault, randomSecret: { secret })
        expect(confirm.asked == [.create], "PB-162 T14: creating asks the person to confirm")
        expect(made?.tokenID == "tok_1", "PB-162 T14: the token id is the server's")
        let sent = server.registered.first ?? [:]
        expect(Set(sent.keys) == ["name", "scopes", "executor_id", "bearer_hash", "expires_at"], "PB-162 T14: the server gets only the AiTokenIn fields")
        expect(sent["bearer_hash"] as? String == T.bearerHash(keys.serverBearer) && sent["name"] as? String == "Mike's notes app"
               && sent["executor_id"] as? String == "ex_mike", "PB-162 T14: the hash of the bearer, the trimmed name, the executor id are sent")
        let sentText = String(describing: sent)
        expect(!leaks(sentText), "PB-162 T14: no secret, bearer or request key in what the server gets")
        let fields = made.flatMap { T.decode($0.tokenString) }
        expect(fields?.tokenID == "tok_1" && fields?.executorID == "ex_mike" && fields?.secret == secret, "PB-162 T14: the string holds the five fields")
        expect(fields.flatMap { AppsCrypto.split(tokenSecret: $0.secret) }.map { T.bearerHash($0.serverBearer) } == sent["bearer_hash"] as? String,
               "PB-162 T14: the string's secret splits to the hash the server was given")
        expect(fields?.encPublicKey == (vault.identity()?.encPublicKey) && fields?.signingPublicKey == (vault.identity()?.signingPublicKey),
               "PB-162 T14: the string holds the executor's public keys")
        // the key is in the vault and works for a proof; the item holds no secret, bearer or string in the clear except the request key it must keep
        let pf = AppsCrypto.ProofFields(tokenID: "tok_1", executorID: "ex_mike", clientRequestID: "c1", issuedAt: "2026-12-24T10:00:00Z", replyKey: "AAAA", bodyRest: Data("body".utf8))
        let proof = AppsCrypto.proof(requestKey: keys.requestKey, pf)
        expect(T.proofIsValid(proof, pf, vault: vault), "PB-162 T14: a request proved with the token's request key is accepted")
        let item = String(decoding: io.data ?? Data(), as: UTF8.self)
        expect(!forms(secret).contains { item.contains($0) } && !forms(keys.serverBearer).contains { item.contains($0) }
               && !(made.map { item.contains($0.tokenString) } ?? true), "PB-162 T14: the Keychain item holds no secret, bearer or string")
        // the same executor identity every time; two tokens, two ids
        let again = try? await T.create(name: "Second", scopes: ["ai:ask", "ai:read"], confirm: confirm, server: server, vault: vault)
        expect(again?.tokenID == "tok_2" && vault.identity() == vault.identity() && (again.flatMap { T.decode($0.tokenString) })?.executorID == "ex_mike",
               "PB-162 T14: the executor identity is made once and kept")
        expect(vault.withExecutorSecrets { enc, seed in enc.count == 32 && seed.count == 32 } == true, "PB-162 T14: the executor's keys come from the vault")
        expect(!leaks(String(describing: made as Any)) && !leaks(String(reflecting: made as Any)) && !(made.map { String(reflecting: $0).contains($0.tokenString) } ?? true),
               "PB-162 T14: printing the created token shows no string")
        // end to end: a client seals to the string's enc_pk and the vault's key opens it; the vault's seed signs for the string's sign_pk
        if let fl = fields {
            let msg = Data("What should I ask Emily?".utf8)
            let sealed = try? AppsCrypto.seal(msg, to: fl.encPublicKey, purpose: .ask, tokenID: fl.tokenID, executorID: fl.executorID)
            let opened = vault.withExecutorSecrets { enc, _ in sealed.flatMap { try? AppsCrypto.open($0, privateKey: enc, purpose: .ask, tokenID: fl.tokenID, executorID: fl.executorID) } }
            expect(opened.flatMap { $0 } == msg, "PB-162 T14: a request sealed to the string's key opens with the vault's key")
            let sig = vault.withExecutorSecrets { _, seed in try? AppsCrypto.sign(msg, seed: seed) }
            expect(sig.flatMap { $0 }.map { AppsCrypto.verify($0, of: msg, publicKey: fl.signingPublicKey) } == true,
                   "PB-162 T14: the vault's signing seed signs for the string's public key")
        }

        // revoke: confirm, key deleted first, then the server; a proof that passed now fails
        server.onRevoke = { expect(!T.proofIsValid(proof, pf, vault: vault), "PB-162 T14: the request key is gone before the server is told") }
        do { try await T.revoke(tokenID: "tok_1", confirm: confirm, server: server, vault: vault) } catch { expect(false, "PB-162 T14: revoke works") }
        expect(confirm.asked.last == .revoke && server.revoked == ["tok_1"], "PB-162 T14: revoking asks, then tells the server")
        expect(!T.proofIsValid(proof, pf, vault: vault), "PB-162 T14: a revoked token's request is refused even if relayed")
        expect(vault.withRequestKey(tokenID: "tok_1") { _ in 1 } == nil && vault.withRequestKey(tokenID: "tok_2") { _ in 1 } == 1,
               "PB-162 T14: revoking one token leaves the other")
        expect(!String(decoding: io.data ?? Data(), as: UTF8.self).contains(forms(keys.requestKey)[1]), "PB-162 T14: the revoked request key is out of the item")
    } catch { expect(false, "PB-162 T14: create/revoke block threw") }

    // a refused confirm: nothing is done, for create and for revoke
    do {
        let (io, vault, server, confirm) = fresh()
        confirm.answer = false
        var failure: AppsTokens.Failure?
        do { _ = try await T.create(name: "Emily's app", scopes: ["ai:ask"], confirm: confirm, server: server, vault: vault, randomSecret: { secret }) }
        catch { failure = error as? AppsTokens.Failure }
        expect(failure == .notConfirmed && server.registered.isEmpty && io.writes == 0 && io.data == nil, "PB-162 T14: a refused confirm makes no token, no call, no write")
        _ = vault.storeRequestKey(keys.requestKey, tokenID: "tok_1")
        let before = io.writes
        failure = nil
        do { try await T.revoke(tokenID: "tok_1", confirm: confirm, server: server, vault: vault) } catch { failure = error as? AppsTokens.Failure }
        expect(failure == .notConfirmed && server.revoked.isEmpty && io.writes == before && vault.withRequestKey(tokenID: "tok_1") { _ in 1 } == 1,
               "PB-162 T14: a refused confirm revokes nothing")
    }

    // input rules
    do {
        let (_, vault, server, confirm) = fresh()
        var out: [AppsTokens.Failure?] = []
        for (n, sc) in [("", ["ai:ask"]), (String(repeating: "a", count: 81), ["ai:ask"]), ("Ok", []), ("Ok", ["ai:ask", "ai:ask"]), ("Ok", ["calls"])] {
            do { _ = try await T.create(name: n, scopes: sc, confirm: confirm, server: server, vault: vault) } catch { out.append(error as? AppsTokens.Failure) }
        }
        expect(out == [.badName, .badName, .badScopes, .badScopes, .badScopes] && confirm.asked.isEmpty && server.registered.isEmpty,
               "PB-162 T14: a bad name or scope is refused before the person is asked")
    }

    // failure paths: the server refuses, the vault cannot keep the key, the server fails on revoke; no text carries a secret
    do {
        var texts: [String] = []
        for e in [AppsTokens.Failure.server(status: 409, type: "token_limit"), .server(status: 409, type: "token_exists"), .server(status: 401, type: nil), .unreachable] {
            let (io, vault, server, confirm) = fresh()
            server.registerError = e
            var got: AppsTokens.Failure?
            do { _ = try await T.create(name: "Mike", scopes: ["ai:ask"], confirm: confirm, server: server, vault: vault, randomSecret: { secret }) } catch { got = error as? AppsTokens.Failure }
            texts.append(String(describing: got as Any))
            expect(got == e && !(String(decoding: io.data ?? Data(), as: UTF8.self).contains("tok_")), "PB-162 T14: a refusing server leaves no key behind")
        }
        // the vault fails after the server accepted: the token is taken back, no string
        let (io, vault, server, confirm) = fresh()
        _ = vault.identity()
        io.failWrites = true
        var got: AppsTokens.Failure?
        var made: AppsTokens.Created?
        do { made = try await T.create(name: "Mike", scopes: ["ai:ask"], confirm: confirm, server: server, vault: vault, randomSecret: { secret }) } catch { got = error as? AppsTokens.Failure }
        expect(got == .vault && made == nil && server.revoked == ["tok_1"], "PB-162 T14: a key that cannot be kept takes the token back and gives no string")
        texts.append(String(describing: got as Any))
        // revoke when the server fails: dead on this Mac, the error is thrown, a retry works
        let (_, v2, s2, c2) = fresh()
        _ = v2.storeRequestKey(keys.requestKey, tokenID: "tok_1")
        s2.revokeError = .unreachable
        got = nil
        do { try await T.revoke(tokenID: "tok_1", confirm: c2, server: s2, vault: v2) } catch { got = error as? AppsTokens.Failure }
        expect(got == .unreachable && v2.withRequestKey(tokenID: "tok_1") { _ in 1 } == nil, "PB-162 T14: a failed server call leaves the token dead on this Mac")
        s2.revokeError = nil
        var retried = true
        do { try await T.revoke(tokenID: "tok_1", confirm: c2, server: s2, vault: v2) } catch { retried = false }
        expect(retried && s2.revoked.count == 2, "PB-162 T14: a retry of revoke works with the key already gone")
        texts.append(String(describing: got as Any))
        expect(!texts.contains { leaks($0) }, "PB-162 T14: no failure text carries a secret, bearer or request key")
    }

    // an unreadable item is never overwritten; an unknown token has no key
    do {
        let io = MemoryItem()
        io.data = Data("not json".utf8)
        let vault = AppsKeyVault(io: io, makeID: { "ex_mike" })
        expect(vault.identity() == nil && !vault.storeRequestKey(keys.requestKey, tokenID: "t") && io.data == Data("not json".utf8),
               "PB-162 T14: an unreadable Keychain item is left as it is")
        let (_, v2, _, _) = fresh()
        let pf = AppsCrypto.ProofFields(tokenID: "tok_x", executorID: "ex_mike", clientRequestID: "c", issuedAt: "x", replyKey: "y", bodyRest: Data())
        expect(!T.proofIsValid(AppsCrypto.proof(requestKey: keys.requestKey, pf), pf, vault: v2), "PB-162 T14: a token this executor did not make is refused")
    }
}
