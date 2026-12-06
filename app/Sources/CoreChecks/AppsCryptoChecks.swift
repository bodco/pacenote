import CryptoKit
import Foundation
import LiveTipsCore

/// PB-162 T1: the crypto of the AI routes for other apps, Swift side, on the shared vectors (Fixtures/pb162_crypto_vectors.json)
/// that spikes/m0/tests/test_apps_crypto_pb162.py reads too. Python seals and Swift opens here; Swift seals and Python
/// opens through the "swift" part of the file, recorded from the PB162_SWIFT_VECTORS line this check prints while that
/// part is empty (spikes/m0/tests/pb162_vector_gen.py record).
func appsCryptoPB162() {
    typealias C = AppsCrypto
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    guard let raw = try? Data(contentsOf: repo.appendingPathComponent("Fixtures/pb162_crypto_vectors.json")),
          let v = (try? JSONSerialization.jsonObject(with: raw)) as? [String: Any] else {
        expect(false, "PB-162 T1: the vector file reads"); return
    }
    func hex(_ s: Any?) -> Data {
        let chars = Array((s as? String) ?? "")
        var out = Data()
        var i = 0
        while i + 1 < chars.count { out.append(UInt8(String(chars[i...i + 1]), radix: 16) ?? 0); i += 2 }
        return out
    }
    func flip(_ d: Data, _ i: Int) -> Data { var o = d; o[o.startIndex + i] ^= 0x01; return o }
    let keys = v["keys"] as? [String: String] ?? [:]
    let encSK = hex(keys["executor_enc_sk"]), encPK = hex(keys["executor_enc_pk"])
    let replySK = hex(keys["reply_sk"]), replyPK = hex(keys["reply_pk"])
    let signSeed = hex(keys["executor_sign_seed"]), signPK = hex(keys["executor_sign_pk"])

    // the suite and the labels are the ones of the file (and of the Python client)
    let suite = v["suite"] as? [String: Any] ?? [:]
    expect(suite["kem_id"] as? Int == C.kemID && suite["kdf_id"] as? Int == C.kdfID && suite["aead_id"] as? Int == C.aeadID
           && suite["enc_length"] as? Int == C.encLength, "PB-162 T1: suite ids")
    expect((v["labels"] as? [String: String]) == C.labels, "PB-162 T1: labels equal the vector file")

    // CryptoKit's HPKE against RFC 9180 A.2.1 (with the RFC's own associated data)
    if let r = v["rfc9180_a21"] as? [String: String] {
        let sk = try? Curve25519.KeyAgreement.PrivateKey(rawRepresentation: hex(r["skRm"]))
        expect(sk?.publicKey.rawRepresentation == hex(r["pkRm"]), "PB-162 T1: RFC 9180 A.2.1 public key")
        let pt = sk.flatMap { sk -> Data? in
            guard var rec = try? HPKE.Recipient(privateKey: sk, ciphersuite: C.suite, info: hex(r["info"]), encapsulatedKey: hex(r["pkEm"]))
            else { return nil }
            return try? rec.open(hex(r["ct"]), authenticating: hex(r["aad"]))
        }
        expect(pt == hex(r["pt"]), "PB-162 T1: CryptoKit opens the RFC 9180 A.2.1 ciphertext")
    } else { expect(false, "PB-162 T1: RFC 9180 vector present") }

    // HKDF split of the token secret
    let token = v["token"] as? [String: String] ?? [:]
    let split = C.split(tokenSecret: hex(token["secret"]))
    expect(split?.serverBearer == hex(token["server_bearer"]) && split?.requestKey == hex(token["request_key"]),
           "PB-162 T1: the token secret splits into the vector's bearer and request key")
    expect(C.split(tokenSecret: Data("short".utf8)) == nil, "PB-162 T1: a short secret is refused")

    // HMAC proof
    let p = v["proof"] as? [String: String] ?? [:]
    let fields = C.ProofFields(tokenID: p["token_id"] ?? "", executorID: p["executor_id"] ?? "", clientRequestID: p["client_request_id"] ?? "",
                               issuedAt: p["issued_at"] ?? "", replyKey: p["reply_key"] ?? "", bodyRest: Data((p["body_rest"] ?? "").utf8))
    let rk = hex(token["request_key"])
    expect(Data(SHA256.hash(data: fields.bodyRest)) == hex(p["body_rest_sha256"]), "PB-162 T1: body hash (UTF-8 with / and non-ASCII)")
    expect(C.proofInput(fields) == hex(p["input"]), "PB-162 T1: proof input bytes")
    expect(C.proof(requestKey: rk, fields) == hex(p["proof"]) && C.proofIsValid(hex(p["proof"]), requestKey: rk, fields),
           "PB-162 T1: proof equals the Python one")
    var changed = [fields, fields, fields, fields, fields, fields]
    changed[0].tokenID = "tok_02"; changed[1].executorID = "ex_02"; changed[2].clientRequestID = "b3a0c1d3"
    changed[3].issuedAt = "2026-12-03T10:15:01Z"; changed[4].replyKey = "AAAA"; changed[5].bodyRest = Data("{\"job\":\"ask\"}".utf8)
    expect(changed.allSatisfy { !C.proofIsValid(hex(p["proof"]), requestKey: rk, $0) }, "PB-162 T1: any changed field fails the proof")
    expect(!C.proofIsValid(hex(p["proof"]), requestKey: hex(token["server_bearer"]), fields)
           && !C.proofIsValid(flip(hex(p["proof"]), 31), requestKey: rk, fields), "PB-162 T1: the bearer or a changed proof fails")

    // Python seals, Swift opens; a changed byte and wrong ids fail
    let sealed = v["sealed"] as? [[String: String]] ?? []
    expect(sealed.count == 2, "PB-162 T1: two Python-sealed vectors")
    func sk(_ e: [String: String]) -> Data { e["recipient"] == "executor_enc" ? encSK : replySK }
    func openEntry(_ e: [String: String], data: Data? = nil, token t: String? = nil, executor x: String? = nil,
                   purpose: AppsCrypto.Purpose? = nil, key: Data? = nil) -> Data? {
        guard let pu = purpose ?? AppsCrypto.Purpose(rawValue: e["purpose"] ?? "") else { return nil }
        return try? C.open(data ?? Data(base64Encoded: e["sealed_b64"] ?? "") ?? Data(), privateKey: key ?? sk(e), purpose: pu,
                           tokenID: t ?? e["token_id"] ?? "", executorID: x ?? e["executor_id"] ?? "")
    }
    for e in sealed {
        expect(openEntry(e) == Data((e["plaintext"] ?? "").utf8), "PB-162 T1: Swift opens the Python-sealed \(e["purpose"] ?? "?")")
    }
    if let e = sealed.first, let bytes = Data(base64Encoded: e["sealed_b64"] ?? "") {
        expect([3, 40, bytes.count - 1].allSatisfy { openEntry(e, data: flip(bytes, $0)) == nil }, "PB-162 T1: a changed byte (enc, body, tag) fails")
        expect(openEntry(e, token: "tok_02") == nil && openEntry(e, executor: "ex_02") == nil && openEntry(e, purpose: .result) == nil,
               "PB-162 T1: another token, executor or purpose fails")
        expect(openEntry(e, key: replySK) == nil && openEntry(e, data: bytes.prefix(40)) == nil, "PB-162 T1: wrong key, short input fail")
    }

    // Swift seals and opens its own; fresh ephemeral key per message
    let ask = Data("What should I ask Emily about the pilot?".utf8)
    let s1 = try? C.seal(ask, to: encPK, purpose: .ask, tokenID: "tok_01", executorID: "ex_01")
    let s2 = try? C.seal(ask, to: encPK, purpose: .ask, tokenID: "tok_01", executorID: "ex_01")
    expect(s1?.count == C.encLength + ask.count + 16 && s1?.prefix(32) != s2?.prefix(32), "PB-162 T1: wire length, fresh ephemeral key")
    expect(s1.flatMap { try? C.open($0, privateKey: encSK, purpose: .ask, tokenID: "tok_01", executorID: "ex_01") } == ask,
           "PB-162 T1: Swift round trip")

    // Ed25519: the Python signature verifies here; a Swift signature verifies here (recorded for Python below)
    let signed = v["signed"] as? [[String: String]] ?? []
    expect((try? C.signingPublicKey(seed: signSeed)) == signPK, "PB-162 T1: Ed25519 public key from the seed")
    for s in signed {
        let m = Data((s["message"] ?? "").utf8)
        expect(C.verify(hex(s["signature"]), of: m, publicKey: signPK) && !C.verify(hex(s["signature"]), of: m + Data(" ".utf8), publicKey: signPK)
               && !C.verify(flip(hex(s["signature"]), 0), of: m, publicKey: signPK), "PB-162 T1: Python Ed25519 signature verifies, a change fails")
    }

    // Swift seals, Python opens: the "swift" part of the file
    let sw = v["swift"] as? [String: Any] ?? [:]
    let swSealed = sw["sealed"] as? [[String: String]] ?? [], swSigned = sw["signed"] as? [[String: String]] ?? []
    for e in swSealed { expect(openEntry(e) == Data((e["plaintext"] ?? "").utf8), "PB-162 T1: the recorded Swift seal opens") }
    for s in swSigned { expect(C.verify(hex(s["signature"]), of: Data((s["message"] ?? "").utf8), publicKey: signPK), "PB-162 T1: recorded Swift signature") }
    if swSealed.isEmpty || swSigned.isEmpty {
        let askPT = "{\"client_request_id\":\"c4d5e6f7\",\"messages\":[{\"content\":\"What did Mike promise about the pilot?\",\"role\":\"user\"}]}"
        let resultPT = "{\"answer\":{\"text\":\"A pilot account by Friday.\"},\"ask_id\":\"ask_02\",\"status\":\"answered\"}"
        let routes = "{\"as_of\":\"2026-12-06T09:00:00Z\",\"routes\":[]}"
        let a = try? C.seal(Data(askPT.utf8), to: encPK, purpose: .ask, tokenID: "tok_01", executorID: "ex_01")
        let r = try? C.seal(Data(resultPT.utf8), to: replyPK, purpose: .result, tokenID: "tok_01", executorID: "ex_01")
        let sig = try? C.sign(Data(routes.utf8), seed: signSeed)
        let out: [String: Any] = [
            "sealed": [["by": "swift", "purpose": "ask", "recipient": "executor_enc", "token_id": "tok_01", "executor_id": "ex_01",
                        "plaintext": askPT, "sealed_b64": a?.base64EncodedString() ?? ""],
                       ["by": "swift", "purpose": "result", "recipient": "reply", "token_id": "tok_01", "executor_id": "ex_01",
                        "plaintext": resultPT, "sealed_b64": r?.base64EncodedString() ?? ""]],
            "signed": [["by": "swift", "message": routes, "signature": sig.map { $0.map { String(format: "%02x", $0) }.joined() } ?? ""]],
        ]
        if let line = try? JSONSerialization.data(withJSONObject: out, options: [.sortedKeys]) {
            print("PB162_SWIFT_VECTORS " + (String(data: line, encoding: .utf8) ?? ""))
        }
        expect(false, "PB-162 T1: Swift-made vectors recorded in Fixtures/pb162_crypto_vectors.json "
               + "(record the PB162_SWIFT_VECTORS line above with spikes/m0/tests/pb162_vector_gen.py record)")
    }
}
