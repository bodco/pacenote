import Foundation
import LiveTipsCore

/// PB-6 T4b (spec docs/specs/PB-6-delete-call-everywhere.md, 4.3): the deleted-call ledger for the HubSpot, server and
/// Google Drive writers of a call. The choke points ask it: the Call write inside its `CRMCallQueue` turn
/// (`CRMCallSync.log`, `CRMCallDeal.write`), `CallSyncService.sync` and `run`, the Drive recording and transcript
/// uploads, Auto's people and the HubSpot tasks after a call. `place` nil is a copy with no place of its own in the
/// ledger (Drive, D3): only a call whose files were deleted blocks it. The ledger is read on `DeleteStore.queue`, never
/// on the main thread. The Notion writers have their own gate (`NotionWriteGate`, T4a).
enum CallWriteGate {
    /// The ledger's answer for this call (`file` is the transcript or its base; the key is the call's stem).
    nonisolated static func decision(file: String, place: DeletePlace?) async -> DeleteGateDecision {
        let key = CallReassign.key(file)
        return await withCheckedContinuation { k in
            DeleteStore.queue.async { k.resume(returning: CallDeleteGate.checkNow(key: key, place: place, dir: AppPaths.support)) }
        }
    }

    /// Automatic writers: true only when the ledger allows the write; any other answer is one log line, nothing sent.
    nonisolated static func auto(file: String, place: DeletePlace?, what: String) async -> Bool {
        await autoDecision(file: file, place: place, what: what).allows
    }

    /// The same check with the answer itself, for a writer that acts on why it was refused (the Drive queue).
    nonisolated static func autoDecision(file: String, place: DeletePlace?, what: String) async -> DeleteGateDecision {
        let d = await decision(file: file, place: place)
        if !d.allows { AppLog.app("\(what): not sent (\(reason(d, place))) call=\(AppLog.stem(file))") }
        return d
    }

    /// Manual writers (Retry, Allow, Apply, Upload): a place deleted on a date asks "Send it again?" and only Yes lifts
    /// it from the ledger; a deletion still running or failed, or a call whose files were deleted, is not sent and says
    /// so. `writesPlace` false: the write does not touch the place's own copy (Apply without the Call row).
    @MainActor static func manual(file: String, place: DeletePlace?, writesPlace: Bool = true, origin: AskOrigin,
                                  then: @escaping @MainActor () -> Void) {
        Task { @MainActor in
            let d = await decision(file: file, place: place)
            switch CallDeleteGate.manualStep(d, writesPlace: writesPlace) {
            case .go:
                then()
            case .ask(let at):
                guard let place else { then(); return }     // a place-less copy is never "deleted on a date"
                AskCenter.shared.ask(kind: "send-again", origin: origin,
                                     title: L("call.delete.sendAgain", ["place": from(place), "date": NotionWriteGate.day(at)]),
                                     choices: [Ask.Choice(id: "send", title: L("call.delete.sendAgainYes"), role: .primary), .cancel()]) { _ in
                    lift(file: file, place: place) { ok in
                        if ok { AppLog.app("\(place.rawValue): sent again by the PM call=\(AppLog.stem(file))"); then() }
                        else { CallEngine.shared.notify(L("call.delete.notSent", ["place": to(place)]), level: .error) }
                    }
                }
            case .refuse:
                AppLog.app("\(place?.rawValue ?? "drive"): not sent (manual: \(reason(d, place))) call=\(AppLog.stem(file))")
                CallEngine.shared.notify(L("call.delete.notSent", ["place": to(place)]), level: .error)
            }
        }
    }

    /// The "Send it again?" Yes: lifts this place of this call (ledger and journal), off the main thread.
    nonisolated static func lift(file: String, place: DeletePlace, _ done: @escaping @MainActor (Bool) -> Void) {
        let key = CallReassign.key(file)
        DeleteStore.queue.async {
            let ok = CallDeleteGate.liftNow(key: key, place: place, dir: AppPaths.support)
            DispatchQueue.main.async { MainActor.assumeIsolated { done(ok) } }
        }
    }

    // MARK: PB-6 T9, the pages and activities made from the call (D2)

    /// The ledger's answer for this call's extras in one system (`notionExtras`, `hubspotExtras`).
    nonisolated static func extrasDecision(file: String, system: ExtraSystem) async -> DeleteGateDecision {
        let key = CallReassign.key(file)
        return await withCheckedContinuation { k in
            DeleteStore.queue.async { k.resume(returning: CallDeleteGate.checkNow(key: key, extras: system, dir: AppPaths.support)) }
        }
    }

    /// Automatic makers of extras (the decision and risk add, the HubSpot tasks after a call, Auto's contacts): true
    /// only when the ledger allows; any other answer is one log line, nothing made.
    nonisolated static func autoExtras(file: String, system: ExtraSystem, what: String) async -> Bool {
        let d = await extrasDecision(file: file, system: system)
        if !d.allows { AppLog.app("\(what): not made (\(reason(d, nil))) call=\(AppLog.stem(file))") }
        return d.allows
    }

    /// Manual makers (Add to register, Apply in Update HubSpot): extras deleted on a date ask "Send it again?" and only
    /// Yes lifts that system's mark; a deletion still running or failed, or a call whose files were deleted, is not
    /// sent and says so. `makes` false: this write makes none of the system's objects, so only a deleted call stops it.
    /// Nonisolated (it answers on the main actor), so a menu action of the call page can call it as it is.
    nonisolated static func manualExtras(file: String, system: ExtraSystem, makes: Bool = true, origin: AskOrigin,
                                         then: @escaping @MainActor () -> Void) {
        let place = system == .notion ? "Notion" : "HubSpot"
        Task { @MainActor in
            let d = await extrasDecision(file: file, system: system)
            switch CallDeleteGate.manualStep(d, writesPlace: makes) {
            case .go:
                then()
            case .ask(let at):
                AskCenter.shared.ask(kind: "send-again", origin: origin,
                                     title: L("call.delete.sendAgain", ["place": place, "date": NotionWriteGate.day(at)]),
                                     choices: [Ask.Choice(id: "send", title: L("call.delete.sendAgainYes"), role: .primary), .cancel()]) { _ in
                    liftExtras(file: file, system: system) { ok in
                        if ok { AppLog.app("\(system.ledgerKey): sent again by the PM call=\(AppLog.stem(file))"); then() }
                        else { CallEngine.shared.notify(L("call.delete.notSent", ["place": place]), level: .error) }
                    }
                }
            case .refuse:
                AppLog.app("\(system.ledgerKey): not made (manual: \(reason(d, nil))) call=\(AppLog.stem(file))")
                CallEngine.shared.notify(L("call.delete.notSent", ["place": place]), level: .error)
            }
        }
    }

    /// The "Send it again?" Yes for a system's extras, off the main thread.
    nonisolated static func liftExtras(file: String, system: ExtraSystem, _ done: @escaping @MainActor (Bool) -> Void) {
        let key = CallReassign.key(file)
        DeleteStore.queue.async {
            let ok = CallDeleteGate.liftExtrasNow(key: key, extras: system, dir: AppPaths.support)
            DispatchQueue.main.async { MainActor.assumeIsolated { done(ok) } }
        }
    }

    /// The place in "deleted from {place}" and "Not sent to {place}" (brand names stay as they are).
    @MainActor static func from(_ p: DeletePlace?) -> String { p == .server ? L("call.delete.place.serverFrom") : name(p) }
    @MainActor static func to(_ p: DeletePlace?) -> String { p == .server ? L("call.delete.place.serverTo") : name(p) }
    @MainActor static func name(_ p: DeletePlace?) -> String {
        switch p {
        case .hubspot: return "HubSpot"
        case .notion: return "Notion"
        case nil: return "Google Drive"
        default: return "Pacenote"
        }
    }

    /// For the app log only (no title, no ids).
    nonisolated static func reason(_ d: DeleteGateDecision, _ p: DeletePlace?) -> String {
        switch d {
        case .allow: return "allowed"
        case .deleted: return "deleted from \(p?.rawValue ?? "this place")"
        case .pending: return "a deletion is running or failed"
        case .callDeleted: return "the call was deleted"
        case .unreadable: return "the deleted-calls ledger cannot be read"
        }
    }
}
