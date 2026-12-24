import Foundation
import LiveTipsCore
import LocalAuthentication

/// PB-162 T14: the real parts behind `AppsTokens` (the flow itself is tested in CoreChecks on fakes). No screen here: the
/// Apps screen that calls `AppsTokens.create` and `revoke` is T16.

/// Touch ID or the Mac password before a token is made or revoked (8.1). A Mac with neither says no.
struct AppsTouchIDConfirm: AppsTokens.AppsTokenConfirm {
    func confirm(_ purpose: AppsTokens.Purpose) async -> Bool {
        let ctx = LAContext()
        var err: NSError?
        guard ctx.canEvaluatePolicy(.deviceOwnerAuthentication, error: &err) else { return false }
        let reason = L(purpose == .create ? "apps.token.confirm.create" : "apps.token.confirm.revoke")
        return (try? await ctx.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason)) == true
    }
}

/// POST and DELETE of /v1/ai/tokens over the signed-in connection. Sends the hash of the bearer, never a secret or a key.
struct AppsSignedInServer: AppsTokens.AppsTokenServer {
    let account: PacenoteAccount

    private func failure(_ r: (Data, Int)) -> AppsTokens.Failure {
        let p = PacenoteServer.authProblem(r.0, status: r.1)
        return .server(status: r.1, type: p.type.isEmpty ? nil : p.type)
    }

    func register(name: String, scopes: [String], executorID: String, bearerHash: String, expiresAt: String?) async throws -> AppsTokens.Registered {
        var o: [String: Any] = ["name": name, "scopes": scopes, "executor_id": executorID, "bearer_hash": bearerHash]
        if let expiresAt { o["expires_at"] = expiresAt }
        let body = try JSONSerialization.data(withJSONObject: o)
        let r: (Data, Int)
        do { r = try await account.appsTokenCall("POST", "/v1/ai/tokens", body: body) } catch { throw AppsTokens.Failure.unreachable }
        guard r.1 == 201 || r.1 == 200 else { throw failure(r) }
        guard let id = ((try? JSONSerialization.jsonObject(with: r.0)) as? [String: Any])?["id"] as? String, !id.isEmpty else {
            throw AppsTokens.Failure.server(status: r.1, type: nil)
        }
        return AppsTokens.Registered(id: id)
    }

    func revoke(tokenID: String) async throws {
        let enc = tokenID.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? tokenID
        let r: (Data, Int)
        do { r = try await account.appsTokenCall("DELETE", "/v1/ai/tokens/" + enc, body: nil) } catch { throw AppsTokens.Failure.unreachable }
        guard r.1 == 204 || r.1 == 404 else { throw failure(r) }
    }
}
