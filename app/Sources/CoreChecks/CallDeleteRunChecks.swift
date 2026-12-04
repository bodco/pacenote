import Foundation
import LiveTipsCore

/// PB-6 T2: the retry journal, the deleted-call ledger and the order runner of "Delete call…"
/// (spec docs/specs/PB-6-delete-call-everywhere.md, 4.3; tests 4, 9 and 12).

/// A made-up executor: records every step it is asked to run, answers from a script, and on its first call reads the
/// journal and the ledger from disk (proof that both were written before the first deletion).
final class FakeDeleteExecutor: DeleteStepExecutor {
    var answers: [DeletePlace: DeleteStepResult] = [:]
    struct Call { let place: DeletePlace; let ids: DeleteIDs; let key: String }
    var calls: [Call] = []
    var firstJournal: DeleteJournal?
    var firstLedger: DeletedCallLedger?
    let dir: URL
    /// Called at the start of each step (a check can change the files on disk between steps).
    var onRun: ((DeletePlace) -> Void)?
    init(dir: URL, answers: [DeletePlace: DeleteStepResult] = [:]) { self.dir = dir; self.answers = answers }
    func run(_ place: DeletePlace, ids: DeleteIDs, callKey: String) -> DeleteStepResult {
        onRun?(place)
        if calls.isEmpty {
            firstJournal = DeleteStore.readJournal(dir: dir)
            firstLedger = DeleteStore.readLedger(dir: dir)
        }
        calls.append(Call(place: place, ids: ids, key: callKey))
        return answers[place] ?? .deleted
    }
}

func callDeleteRunPB6() {
    let fm = FileManager.default
    let dir = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb6-t2-\(UUID().uuidString)")
    defer { try? fm.removeItem(at: dir) }
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)

    /// The runner calls back on its own queue; the checks wait here (the main thread is free, the work is not on it).
    func wait(_ go: (@escaping (DeleteRunOutcome) -> Void) -> Void) -> DeleteRunOutcome? {
        let sem = DispatchSemaphore(value: 0)
        var out: DeleteRunOutcome?
        go { out = $0; sem.signal() }
        return sem.wait(timeout: .now() + 10) == .success ? out : nil
    }
    func entry(_ o: DeleteRunOutcome?) -> DeleteJournalEntry? { if case .ran(let e)? = o { return e }; return nil }
    func refusal(_ o: DeleteRunOutcome?) -> DeleteRefusal? { if case .refused(let r)? = o { return r }; return nil }

    var ids = DeleteIDs()
    ids.notionPageID = "0123456789abcdef0123456789abcdef"; ids.notionKind = .ownPage
    ids.hubspotCallID = "901"; ids.hubspotPortalID = "4455"
    ids.serverCallID = "c-1"; ids.serverOrgID = "org-team"; ids.serverUserID = "u-mike"
    ids.serverStatePath = "/Users/example/Calls/acme/live/2026-12-04-weekly-sync/.work/2026-12-04-1000-weekly-sync.sync.json"
    ids.files = ["/Users/example/Calls/acme/live/2026-12-04-weekly-sync/2026-12-04-1000-weekly-sync.md"]
    let key = "2026-12-04-1000-weekly-sync"
    let all: [DeletePlace] = [.pacenote, .local, .notion, .hubspot, .server]
    let first = DeleteJournalEntry(callKey: key, project: "acme", title: "Weekly sync with Emily", plan: all, ids: ids)
    expect(first.plan == CallDelete.order, "PB-6 T2: the journal keeps the plan in the run order, whatever order it was given")

    // test 4: order, journal before the first deletion, one failure does not stop the rest
    let fake = FakeDeleteExecutor(dir: dir, answers: [.hubspot: .failed("HubSpot answered 500")])
    let ran = entry(wait { CallDeleteRunner.start(first, dir: dir, executor: fake, done: $0) })
    expect(ran != nil, "PB-6 T2: the run finished")
    expect(fake.calls.map(\.place) == [.hubspot, .notion, .server, .local, .pacenote],
           "PB-6 T2: remote first, local last, the record at the end: \(fake.calls.map(\.place))")
    expect(fake.calls.allSatisfy { $0.key == key && $0.ids == ids }, "PB-6 T2: every step gets the call key and the journal's ids")
    let j0 = fake.firstJournal?.entries.first { $0.id == first.id }
    expect(j0 != nil && j0?.ids == ids && j0?.title == "Weekly sync with Emily",
           "PB-6 T2: the journal entry with every id is on disk before the first step runs")
    expect(j0?.results.isEmpty == true, "PB-6 T2: no step has a result before the first step runs")
    let l0 = fake.firstLedger?.row(key)
    expect(all.allSatisfy { l0?.mark($0)?.state == .pending },
           "PB-6 T2: the ledger row marks every chosen place pending before the first network call")
    expect(ran?.result(.hubspot) == .failed("HubSpot answered 500"), "PB-6 T2: the failed step keeps its reason")
    expect([DeletePlace.notion, .server, .local, .pacenote].allSatisfy { ran?.result($0) == .deleted },
           "PB-6 T2: one failed step does not stop the others")

    // after the run: the failed step stays in the journal (with its ids), the ledger keeps it pending
    let j1 = DeleteStore.readJournal(dir: dir)
    expect(j1?.entries.count == 1 && j1?.entries.first?.toRun == [.hubspot], "PB-6 T2: only the failed step is left to retry")
    let l1 = DeleteStore.readLedger(dir: dir)
    expect(l1?.row(key)?.mark(.hubspot)?.state == .pending, "PB-6 T2: a failed step stays pending in the ledger (re-creation still blocked)")
    expect([DeletePlace.notion, .server, .local, .pacenote].allSatisfy { l1?.row(key)?.mark($0)?.state == .deleted },
           "PB-6 T2: deleted places are set in the ledger for good")
    expect(l1?.row(key)?.mark(.notion)?.ids["notionPageID"] == ids.notionPageID, "PB-6 T2: the ledger keeps the remote ids")
    expect(l1?.row(key)?.mark(.server)?.ids["serverCallID"] == "c-1" && l1?.row(key)?.mark(.server)?.ids["serverStatePath"] == nil,
           "PB-6 T2: the ledger keeps remote ids only, no local paths")
    expect(l1?.row(key)?.mark(.local)?.ids.isEmpty == true, "PB-6 T2: the ledger keeps no file list")
    expect(l1?.isMarked(key, .hubspot) == true && l1?.isMarked(key, .notion) == true && l1?.isMarked("other-call", .notion) == false,
           "PB-6 T2: the ledger answers per key and place, pending or deleted")
    expect(l1?.isDeleted(key, .hubspot) == false && l1?.isDeleted(key, .notion) == true, "PB-6 T2: pending is not deleted")

    // Retry: a restart (fresh read from disk), the sidecars gone; only the failed step runs, with the journal's ids
    let again = DeleteJournalEntry(callKey: key, project: "acme", title: "x", plan: [.local], ids: DeleteIDs())
    expect(refusal(wait { CallDeleteRunner.start(again, dir: dir, executor: FakeDeleteExecutor(dir: dir), done: $0) }) == .alreadyPending,
           "PB-6 T2: a second delete of a call with a pending journal entry is refused (Retry is offered instead)")
    let retryFake = FakeDeleteExecutor(dir: dir)
    let retried = entry(wait { CallDeleteRunner.retry(entryID: first.id, dir: dir, executor: retryFake, done: $0) })
    expect(retryFake.calls.map(\.place) == [.hubspot], "PB-6 T2: Retry runs only the failed step: \(retryFake.calls.map(\.place))")
    expect(retryFake.calls.first?.ids.hubspotCallID == "901" && retryFake.calls.first?.ids.hubspotPortalID == "4455",
           "PB-6 T2: Retry reads the ids from the journal")
    expect(retried?.result(.hubspot) == .deleted && retried?.result(.notion) == .deleted, "PB-6 T2: Retry keeps the earlier results")
    expect(DeleteStore.readJournal(dir: dir)?.entries.isEmpty == true, "PB-6 T2: nothing left to retry, the journal entry is removed")
    expect(all.allSatisfy { DeleteStore.readLedger(dir: dir)?.row(key)?.mark($0)?.state == .deleted },
           "PB-6 T2: the ledger row stays after the journal entry is gone")
    expect(refusal(wait { CallDeleteRunner.retry(entryID: first.id, dir: dir, executor: retryFake, done: $0) }) == .notFound,
           "PB-6 T2: Retry of a finished entry finds nothing")

    // test 9: idempotence. A second run after full success sends nothing and reports every place already gone.
    let second = DeleteJournalEntry(callKey: key, project: "acme", title: "Weekly sync with Emily", plan: all, ids: ids)
    let idem = FakeDeleteExecutor(dir: dir)
    let twice = entry(wait { CallDeleteRunner.start(second, dir: dir, executor: idem, done: $0) })
    expect(idem.calls.isEmpty, "PB-6 T2: a second run after full success runs no step: \(idem.calls.map(\.place))")
    expect(all.allSatisfy { twice?.result($0) == .alreadyGone }, "PB-6 T2: a second run reports every place already gone")
    expect(DeleteStore.readJournal(dir: dir)?.entries.isEmpty == true, "PB-6 T2: a second run leaves no journal entry")
    let deletedAt = DeleteStore.readLedger(dir: dir)?.row(key)?.mark(.notion)?.at
    expect(deletedAt != nil && deletedAt == l1?.row(key)?.mark(.notion)?.at, "PB-6 T2: a second run keeps the first deletion date")

    // a hide-only delete (Pacenote without local) is reversible by unhide: a later full delete runs the record step again
    let key5 = "2026-12-04-1200-intro"
    let hide = FakeDeleteExecutor(dir: dir)
    _ = wait { CallDeleteRunner.start(DeleteJournalEntry(callKey: key5, project: "acme", title: "Intro", plan: [.pacenote], ids: ids),
                                      dir: dir, executor: hide, done: $0) }
    expect(hide.calls.map(\.place) == [.pacenote], "PB-6 T2: a hide-only delete runs the record step")
    let full5 = FakeDeleteExecutor(dir: dir)
    _ = wait { CallDeleteRunner.start(DeleteJournalEntry(callKey: key5, project: "acme", title: "Intro", plan: [.local, .pacenote], ids: ids),
                                      dir: dir, executor: full5, done: $0) }
    expect(full5.calls.map(\.place) == [.local, .pacenote],
           "PB-6 T2: after a hide (and an unhide) a full delete runs the record step again: \(full5.calls.map(\.place))")
    let third5 = FakeDeleteExecutor(dir: dir)
    _ = wait { CallDeleteRunner.start(DeleteJournalEntry(callKey: key5, project: "acme", title: "Intro", plan: [.local, .pacenote], ids: ids),
                                      dir: dir, executor: third5, done: $0) }
    expect(third5.calls.isEmpty, "PB-6 T2: once local is deleted the record step is final too")
    let hideAfter = FakeDeleteExecutor(dir: dir)
    let ha = entry(wait { CallDeleteRunner.start(DeleteJournalEntry(callKey: key5, project: "acme", title: "Intro", plan: [.pacenote], ids: ids),
                                                 dir: dir, executor: hideAfter, done: $0) })
    expect(hideAfter.calls.isEmpty && ha?.result(.pacenote) == .alreadyGone && DeleteStore.readLedger(dir: dir)?.isFinal(key5, .pacenote) == true,
           "PB-6 T2: a hide after a full delete runs nothing and keeps the record step final")

    // the ledger tells a hide from a full delete of the record: a failed, unrun or cancelled record step of a full
    // delete runs again even when an earlier hide set the record mark
    func hideFirst(_ k: String) {
        _ = wait { CallDeleteRunner.start(DeleteJournalEntry(callKey: k, project: "acme", title: "Hide", plan: [.pacenote], ids: ids),
                                          dir: dir, executor: FakeDeleteExecutor(dir: dir), done: $0) }
    }
    // Retry after a failed record step
    let key6 = "2026-12-04-1300-retro"
    hideFirst(key6)
    let full6 = DeleteJournalEntry(callKey: key6, project: "acme", title: "Retro", plan: [.local, .pacenote], ids: ids)
    let f6 = FakeDeleteExecutor(dir: dir, answers: [.pacenote: .failed("history could not be saved")])
    let r6 = entry(wait { CallDeleteRunner.start(full6, dir: dir, executor: f6, done: $0) })
    expect(f6.calls.map(\.place) == [.local, .pacenote] && r6?.toRun == [.pacenote],
           "PB-6 T2: after a hide, a full delete with a failed record step leaves the record step to retry")
    let rf6 = FakeDeleteExecutor(dir: dir)
    let rr6 = entry(wait { CallDeleteRunner.retry(entryID: full6.id, dir: dir, executor: rf6, done: $0) })
    expect(rf6.calls.map(\.place) == [.pacenote] && rr6?.result(.pacenote) == .deleted,
           "PB-6 T2: Retry runs the failed record step of a full delete after a hide: \(rf6.calls.map(\.place)) \(String(describing: rr6?.result(.pacenote)))")
    expect(DeleteStore.readJournal(dir: dir)?.entries.contains { $0.id == full6.id } == false, "PB-6 T2: the retried full delete leaves the journal")
    let again6 = FakeDeleteExecutor(dir: dir)
    _ = wait { CallDeleteRunner.start(DeleteJournalEntry(callKey: key6, project: "acme", title: "Retro", plan: [.local, .pacenote], ids: ids),
                                      dir: dir, executor: again6, done: $0) }
    expect(again6.calls.isEmpty, "PB-6 T2: after the retried full delete nothing runs again")

    // a crash after the files went and before the record step: Retry runs the record step
    let key7 = "2026-12-04-1500-kickoff"
    hideFirst(key7)
    _ = wait { CallDeleteRunner.start(DeleteJournalEntry(callKey: key7, project: "acme", title: "Kickoff", plan: [.local], ids: ids),
                                      dir: dir, executor: FakeDeleteExecutor(dir: dir), done: $0) }
    var crashed7 = DeleteJournalEntry(callKey: key7, project: "acme", title: "Kickoff", plan: [.local, .pacenote], ids: ids)
    crashed7.results = ["local": .deleted]
    var j7 = DeleteStore.readJournal(dir: dir) ?? DeleteJournal()
    j7.entries.append(crashed7)
    expect(DeleteStore.writeJournal(j7, dir: dir), "PB-6 T2: the record crash fixture is written")
    let f7 = FakeDeleteExecutor(dir: dir)
    let r7 = entry(wait { CallDeleteRunner.retry(entryID: crashed7.id, dir: dir, executor: f7, done: $0) })
    expect(f7.calls.map(\.place) == [.pacenote] && r7?.result(.pacenote) == .deleted,
           "PB-6 T2: Retry after a crash runs the record step of a full delete after a hide: \(f7.calls.map(\.place))")

    // Cancel, then a new full delete: the files are already gone, the record step runs
    let key8 = "2026-12-04-1530-planning"
    hideFirst(key8)
    let full8 = DeleteJournalEntry(callKey: key8, project: "acme", title: "Planning", plan: [.local, .pacenote], ids: ids)
    _ = wait { CallDeleteRunner.start(full8, dir: dir, executor: FakeDeleteExecutor(dir: dir, answers: [.pacenote: .failed("x")]), done: $0) }
    _ = wait { done in CallDeleteRunner.cancel(entryID: full8.id, dir: dir) { done($0 ? .ran(full8) : .refused(.writeFailed)) } }
    expect(DeleteStore.readLedger(dir: dir)?.isDeleted(key8, .pacenote) == true,
           "PB-6 T2: Cancel keeps the earlier hide in the ledger (the record is still hidden)")
    let f8 = FakeDeleteExecutor(dir: dir)
    let r8 = entry(wait { CallDeleteRunner.start(DeleteJournalEntry(callKey: key8, project: "acme", title: "Planning", plan: [.local, .pacenote], ids: ids),
                                                 dir: dir, executor: f8, done: $0) })
    expect(f8.calls.map(\.place) == [.pacenote] && r8?.result(.local) == .alreadyGone && r8?.result(.pacenote) == .deleted,
           "PB-6 T2: after Cancel a new full delete runs the record step: \(f8.calls.map(\.place))")

    // local fails, the record step succeeds: Retry runs local only, and then nothing is left
    let key9 = "2026-12-04-1545-onboarding"
    let full9 = DeleteJournalEntry(callKey: key9, project: "acme", title: "Onboarding", plan: [.local, .pacenote], ids: ids)
    _ = wait { CallDeleteRunner.start(full9, dir: dir, executor: FakeDeleteExecutor(dir: dir, answers: [.local: .failed("cannot move to the Trash")]), done: $0) }
    let f9 = FakeDeleteExecutor(dir: dir)
    _ = wait { CallDeleteRunner.retry(entryID: full9.id, dir: dir, executor: f9, done: $0) }
    expect(f9.calls.map(\.place) == [.local], "PB-6 T2: after a failed local step Retry runs local only: \(f9.calls.map(\.place))")
    let again9 = FakeDeleteExecutor(dir: dir)
    _ = wait { CallDeleteRunner.start(DeleteJournalEntry(callKey: key9, project: "acme", title: "Onboarding", plan: [.local, .pacenote], ids: ids),
                                      dir: dir, executor: again9, done: $0) }
    expect(again9.calls.isEmpty, "PB-6 T2: after that Retry a full delete runs nothing")

    // the files are already deleted and the sheet offers the record alone: that record step is a full delete too
    let key10 = "2026-12-04-1550-handoff"
    hideFirst(key10)
    _ = wait { CallDeleteRunner.start(DeleteJournalEntry(callKey: key10, project: "acme", title: "Handoff", plan: [.local], ids: ids),
                                      dir: dir, executor: FakeDeleteExecutor(dir: dir), done: $0) }
    let f10 = FakeDeleteExecutor(dir: dir)
    _ = wait { CallDeleteRunner.start(DeleteJournalEntry(callKey: key10, project: "acme", title: "Handoff", plan: [.pacenote], ids: ids),
                                      dir: dir, executor: f10, done: $0) }
    expect(f10.calls.map(\.place) == [.pacenote] && DeleteStore.readLedger(dir: dir)?.isFinal(key10, .pacenote) == true,
           "PB-6 T2: the record step after the files are deleted is final: \(f10.calls.map(\.place))")

    // Cancel the retry: the journal entry goes; deleted places stay, pending marks of the rest are dropped
    let key2 = "2026-12-04-1400-pipeline-review"
    let third = DeleteJournalEntry(callKey: key2, project: "acme", title: "Pipeline review", plan: [.notion, .hubspot], ids: ids)
    let f3 = FakeDeleteExecutor(dir: dir, answers: [.notion: .failed("no access")])
    _ = wait { CallDeleteRunner.start(third, dir: dir, executor: f3, done: $0) }
    expect(DeleteStore.readLedger(dir: dir)?.row(key2)?.mark(.notion)?.state == .pending, "PB-6 T2: before Cancel the failed place is pending")
    let cancelled = wait { done in CallDeleteRunner.cancel(entryID: third.id, dir: dir) { done($0 ? .ran(third) : .refused(.writeFailed)) } }
    expect(entry(cancelled) != nil, "PB-6 T2: Cancel the retry succeeds")
    expect(DeleteStore.readJournal(dir: dir)?.entries.contains { $0.id == third.id } == false, "PB-6 T2: Cancel removes the journal entry")
    let l3 = DeleteStore.readLedger(dir: dir)
    expect(l3?.row(key2)?.mark(.notion) == nil, "PB-6 T2: Cancel drops the pending mark of the place that was not deleted")
    expect(l3?.row(key2)?.mark(.hubspot)?.state == .deleted, "PB-6 T2: Cancel keeps the places that were deleted")
    expect(l3?.row(key)?.places.count == all.count, "PB-6 T2: Cancel touches no other call's row")

    // a cancelled run with nothing deleted leaves no ledger row; `skipped` drops a pending mark
    let key3 = "2026-12-04-1600-standup"
    let fourth = DeleteJournalEntry(callKey: key3, project: "acme", title: "Standup", plan: [.server, .notion], ids: ids)
    let f4 = FakeDeleteExecutor(dir: dir, answers: [.server: .failed("a sync of this call is running"), .notion: .skipped])
    let r4 = entry(wait { CallDeleteRunner.start(fourth, dir: dir, executor: f4, done: $0) })
    expect(r4?.result(.notion) == .skipped && r4?.toRun == [.server], "PB-6 T2: a skipped step is not retried")
    expect(DeleteStore.readLedger(dir: dir)?.row(key3)?.mark(.notion) == nil, "PB-6 T2: a skipped step leaves no pending mark")
    _ = wait { done in CallDeleteRunner.cancel(entryID: fourth.id, dir: dir) { done($0 ? .ran(fourth) : .refused(.writeFailed)) } }
    expect(DeleteStore.readLedger(dir: dir)?.row(key3) == nil, "PB-6 T2: a row with nothing deleted goes with Cancel")

    // a ledger write lost after a step: the journal says deleted, the ledger still says pending. Cancel and Retry
    // repair the ledger from the journal first, so a deleted place never loses its mark.
    func lostWrite(_ k: String, plan: [DeletePlace], results: [String: DeleteStepResult]) -> DeleteJournalEntry {
        var e = DeleteJournalEntry(callKey: k, project: "acme", title: "Lost write", plan: plan, ids: ids)
        e.results = results
        var j = DeleteStore.readJournal(dir: dir) ?? DeleteJournal()
        j.entries.append(e)
        var l = DeleteStore.readLedger(dir: dir) ?? DeletedCallLedger()
        var marks: [String: DeleteLedgerMark] = [:]
        for p in e.plan { marks[p.rawValue] = DeleteLedgerMark(state: .pending, at: Date()) }
        l.rows.append(DeletedCallRow(key: k, places: marks))
        expect(DeleteStore.writeJournal(j, dir: dir) && DeleteStore.writeLedger(l, dir: dir), "PB-6 T2: the lost-write fixture is written")
        return e
    }
    func cancelSync(_ id: String) -> Bool {
        entry(wait { done in CallDeleteRunner.cancel(entryID: id, dir: dir) { done($0 ? .ran(first) : .refused(.writeFailed)) } }) != nil
    }
    let key11 = "2026-12-04-1610-lost-cancel"
    let e11 = lostWrite(key11, plan: [.notion, .hubspot], results: ["hubspot": .deleted, "notion": .failed("no access")])
    expect(cancelSync(e11.id), "PB-6 T2: Cancel after a lost ledger write succeeds")
    let l11 = DeleteStore.readLedger(dir: dir)
    expect(l11?.isDeleted(key11, .hubspot) == true && l11?.row(key11)?.mark(.hubspot)?.ids["hubspotCallID"] == "901",
           "PB-6 T2: Cancel keeps a place the journal says was deleted even when its ledger write was lost")
    expect(l11?.row(key11)?.mark(.notion) == nil, "PB-6 T2: Cancel still drops the pending mark of the failed place")
    expect(DeleteStore.readJournal(dir: dir)?.entries.contains { $0.id == e11.id } == false, "PB-6 T2: Cancel removes that journal entry")

    let key12 = "2026-12-04-1620-lost-retry"
    let e12 = lostWrite(key12, plan: [.notion, .hubspot], results: ["hubspot": .deleted, "notion": .failed("no access")])
    let f12 = FakeDeleteExecutor(dir: dir)
    _ = wait { CallDeleteRunner.retry(entryID: e12.id, dir: dir, executor: f12, done: $0) }
    expect(f12.calls.map(\.place) == [.notion], "PB-6 T2: Retry after a lost ledger write runs the failed step only: \(f12.calls.map(\.place))")
    expect(f12.firstLedger?.isDeleted(key12, .hubspot) == true,
           "PB-6 T2: Retry repairs the ledger from the journal before the first step")
    expect(DeleteStore.readLedger(dir: dir)?.isDeleted(key12, .hubspot) == true, "PB-6 T2: after Retry the lost place is deleted in the ledger")

    let key13 = "2026-12-04-1630-lost-record"
    let e13 = lostWrite(key13, plan: [.notion, .local, .pacenote],
                        results: ["notion": .failed("no access"), "local": .deleted, "pacenote": .deleted])
    expect(cancelSync(e13.id), "PB-6 T2: Cancel after a lost record write succeeds")
    expect(DeleteStore.readLedger(dir: dir)?.isFinal(key13, .pacenote) == true && DeleteStore.readLedger(dir: dir)?.isDeleted(key13, .local) == true,
           "PB-6 T2: Cancel repairs a lost full delete of the record as final")

    let key14 = "2026-12-04-1640-lost-hide"
    let e14 = lostWrite(key14, plan: [.notion, .pacenote], results: ["notion": .failed("no access"), "pacenote": .deleted])
    expect(cancelSync(e14.id), "PB-6 T2: Cancel after a lost hide write succeeds")
    expect(DeleteStore.readLedger(dir: dir)?.isDeleted(key14, .pacenote) == true && DeleteStore.readLedger(dir: dir)?.isFinal(key14, .pacenote) == false,
           "PB-6 T2: Cancel repairs a lost hide as a hide, not a full delete")

    // within a run: a ledger write lost after one step is repaired by the write after the next step
    let key15 = "2026-12-04-1650-lost-in-run"
    let f15 = FakeDeleteExecutor(dir: dir)
    f15.onRun = { p in
        guard p == .notion, var l = DeleteStore.readLedger(dir: dir), let i = l.rows.firstIndex(where: { $0.key == key15 }) else { return }
        l.rows[i].places[DeletePlace.hubspot.rawValue] = DeleteLedgerMark(state: .pending, at: Date())   // the hubspot write "was lost"
        _ = DeleteStore.writeLedger(l, dir: dir)
    }
    let e15 = DeleteJournalEntry(callKey: key15, project: "acme", title: "Lost in run", plan: [.hubspot, .notion], ids: ids)
    _ = wait { CallDeleteRunner.start(e15, dir: dir, executor: f15, done: $0) }
    expect(f15.calls.map(\.place) == [.hubspot, .notion], "PB-6 T2: the lost-in-run fixture runs both steps")
    expect(DeleteStore.readLedger(dir: dir)?.isDeleted(key15, .hubspot) == true,
           "PB-6 T2: the ledger write after the next step repairs a deleted place whose write was lost")
    expect(DeleteStore.readJournal(dir: dir)?.entries.contains { $0.id == e15.id } == false, "PB-6 T2: that run leaves no journal entry")

    // a crash mid-run: an entry on disk whose later steps have no result; Retry runs those (and only those)
    let key4 = "2026-12-04-1700-demo"
    var crashed = DeleteJournalEntry(callKey: key4, project: "acme", title: "Demo", plan: [.hubspot, .server, .local, .pacenote], ids: ids)
    crashed.results = ["hubspot": .deleted]
    var jc = DeleteStore.readJournal(dir: dir) ?? DeleteJournal()
    jc.entries.append(crashed)
    expect(DeleteStore.writeJournal(jc, dir: dir), "PB-6 T2: the crash fixture is written")
    expect(crashed.toRun == [.server, .local, .pacenote], "PB-6 T2: a step with no result is left to run")
    let fc = FakeDeleteExecutor(dir: dir)
    _ = wait { CallDeleteRunner.retry(entryID: crashed.id, dir: dir, executor: fc, done: $0) }
    expect(fc.calls.map(\.place) == [.server, .local, .pacenote], "PB-6 T2: Retry after a crash runs the unfinished steps in order")

    // the journal is written before anything is deleted: an unwritable folder runs no step
    let blocked = dir.appendingPathComponent("read-only")
    try? fm.createDirectory(at: blocked, withIntermediateDirectories: true)
    try? fm.setAttributes([.posixPermissions: 0o555], ofItemAtPath: blocked.path)
    defer { try? fm.setAttributes([.posixPermissions: 0o755], ofItemAtPath: blocked.path) }
    let fb = FakeDeleteExecutor(dir: blocked)
    let nb = DeleteJournalEntry(callKey: "2026-12-04-1800-x", project: "acme", title: "X", plan: [.notion], ids: ids)
    expect(refusal(wait { CallDeleteRunner.start(nb, dir: blocked, executor: fb, done: $0) }) == .writeFailed && fb.calls.isEmpty,
           "PB-6 T2: when the journal cannot be written, nothing is deleted")

    // an unreadable ledger is never treated as empty or overwritten (a blank ledger would allow re-creation)
    let bad = dir.appendingPathComponent("bad")
    try? fm.createDirectory(at: bad, withIntermediateDirectories: true)
    let garbage = Data("{ not json".utf8)
    try? garbage.write(to: bad.appendingPathComponent(DeleteStore.ledgerName))
    let fg = FakeDeleteExecutor(dir: bad)
    expect(DeleteStore.readLedger(dir: bad) == nil, "PB-6 T2: a damaged ledger reads as unreadable, not empty")
    expect(refusal(wait { CallDeleteRunner.start(nb, dir: bad, executor: fg, done: $0) }) == .ledgerUnreadable && fg.calls.isEmpty,
           "PB-6 T2: a damaged ledger runs no step")
    expect((try? Data(contentsOf: bad.appendingPathComponent(DeleteStore.ledgerName))) == garbage, "PB-6 T2: a damaged ledger is not overwritten")
    try? garbage.write(to: bad.appendingPathComponent(DeleteStore.journalName))
    try? fm.removeItem(at: bad.appendingPathComponent(DeleteStore.ledgerName))
    expect(refusal(wait { CallDeleteRunner.start(nb, dir: bad, executor: fg, done: $0) }) == .journalUnreadable && fg.calls.isEmpty,
           "PB-6 T2: a damaged journal runs no step")
    let empty = dir.appendingPathComponent("empty")
    expect(DeleteStore.readJournal(dir: empty) == DeleteJournal() && DeleteStore.readLedger(dir: empty) == DeletedCallLedger(),
           "PB-6 T2: missing files read as empty")
    expect(refusal(wait { CallDeleteRunner.start(DeleteJournalEntry(callKey: "k", project: "", title: "", plan: [], ids: ids),
                                                 dir: empty, executor: fg, done: $0) }) == .emptyPlan, "PB-6 T2: an empty plan runs nothing")

    // test 12, runtime part: the synchronous runner refuses on the main thread (CoreChecks run on main)
    let fm1 = FakeDeleteExecutor(dir: empty)
    expect(CallDeleteRunner.runNow(nb, dir: empty, executor: fm1) == .refused(.mainThread) && fm1.calls.isEmpty,
           "PB-6 T2: the runner never runs on the main thread")
    expect(!fm.fileExists(atPath: empty.appendingPathComponent(DeleteStore.journalName).path), "PB-6 T2: a refusal on main writes nothing")

    // the on-disk format: explicit result encoding, lenient decoding (T8 adds the extras' ids)
    let enc = JSONEncoder(); enc.outputFormatting = [.sortedKeys]
    let failedJSON = (try? enc.encode(DeleteStepResult.failed("no access"))).map { String(decoding: $0, as: UTF8.self) }
    expect(failedJSON == #"{"reason":"no access","status":"failed"}"#, "PB-6 T2: a failed result is written as status and reason: \(failedJSON ?? "")")
    let goneJSON = (try? enc.encode(DeleteStepResult.alreadyGone)).map { String(decoding: $0, as: UTF8.self) }
    expect(goneJSON == #"{"status":"alreadyGone"}"#, "PB-6 T2: already gone is written as a status: \(goneJSON ?? "")")
    let minimal = #"{"entries":[{"id":"e1","callKey":"k","plan":["local","hubspot"]}]}"#
    let dec = JSONDecoder(); dec.dateDecodingStrategy = .iso8601
    let mj = try? dec.decode(DeleteJournal.self, from: Data(minimal.utf8))
    expect(mj?.entries.first?.plan == [.hubspot, .local] && mj?.entries.first?.ids == DeleteIDs(),
           "PB-6 T2: an entry with missing fields still reads (lenient), plan in run order")
    expect((try? dec.decode(DeletedCallLedger.self, from: Data(#"{"rows":[{"key":"k","places":{"notion":{"state":"pending"}}}]}"#.utf8)))?
            .isMarked("k", .notion) == true, "PB-6 T2: a ledger mark with no date or ids still reads")

    // privacy: the journal holds ids and the title, never transcript text; the ledger holds no title
    let ledgerText = (try? String(contentsOf: dir.appendingPathComponent(DeleteStore.ledgerName), encoding: .utf8)) ?? ""
    expect(!ledgerText.isEmpty && !ledgerText.contains("Weekly sync with Emily") && !ledgerText.contains("/Users/example"),
           "PB-6 T2: the ledger has no title and no local path")

    callDeleteMainThreadPB6()
}

/// PB-6 T2, test 12: the journal and ledger I/O is in the PB-164 main-thread guard.
func callDeleteMainThreadPB6() {
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let tree = MainThreadCallGraph.sources(root: src)
    let decls = MainThreadCallGraph.index(sources: tree)
    func label(_ d: MainThreadCallGraph.Decl) -> String { (d.owner.isEmpty ? "" : d.owner + ".") + d.name }
    // the guard sees the journal and ledger reads and writes as file access (a rename would turn the rule off)
    for name in ["DeleteStore.load", "DeleteStore.save"] {
        let ds = decls.filter { label($0) == name && !$0.nested }
        expect(!ds.isEmpty && ds.allSatisfy { MainThreadCallGraph.touchesDisk($0) != nil },
               "PB-6 T2: the main-thread guard indexes \(name) as file access")
    }
    let io: Set<String> = ["DeleteStore.readJournal", "DeleteStore.writeJournal", "DeleteStore.readLedger", "DeleteStore.writeLedger"]
    let ioHits = Set(MainThreadCallGraph.hits(sources: tree, roots: io).map { String($0.root.split(separator: " ").first ?? "") })
    expect(ioHits == io, "PB-6 T2: the guard sees every journal and ledger read and write reach the disk: \(ioHits.sorted())")
    // the entry points the sheet will call reach no file on the main thread, through any helper
    let entries: Set<String> = ["CallDeleteRunner.start", "CallDeleteRunner.retry", "CallDeleteRunner.cancel", "CallDeleteRunner.runNow"]
    for name in entries {
        expect(decls.contains { label($0) == name && !$0.nested }, "PB-6 T2: the guard indexes \(name)")
    }
    for h in MainThreadCallGraph.hits(sources: tree, roots: entries) {
        expect(false, "PB-6 T2: \(h.root) touches the file system on the main thread: \(h.path)")
    }
    for h in MainThreadCallGraph.hits(sources: tree, roots: entries, primitives: MainThreadCallGraph.blockingPrimitives) {
        expect(false, "PB-6 T2: \(h.root) waits for other work on the main thread: \(h.path)")
    }
    // a surface that reads the journal or the ledger itself on the main thread is caught; through the runner it is not
    let store = tree.filter { $0.0.hasSuffix("/CallDeleteStore.swift") }
    expect(store.count == 1, "PB-6 T2: CallDeleteStore.swift is in the guard's tree")
    func roots(_ code: String) -> Set<String> {
        let hits = MainThreadCallGraph.hits(sources: store + [("LiveTips/HomeDeleteFixture.swift", code)])
        return Set(hits.map { String($0.root.split(separator: " ").first ?? "") })
    }
    expect(roots("@MainActor final class HomeDelA {\n    func open(_ d: URL) { _ = DeleteStore.readLedger(dir: d) }\n}") == ["HomeDelA.open"],
           "PB-6 T2: a ledger read on the main thread of a surface is caught")
    expect(roots("@MainActor final class HomeDelB {\n    func save(_ d: URL) { _ = DeleteStore.writeJournal(DeleteJournal(), dir: d) }\n}") == ["HomeDelB.save"],
           "PB-6 T2: a journal write on the main thread of a surface is caught")
    expect(roots("@MainActor final class HomeDelC {\n    func confirm(_ e: DeleteJournalEntry, _ d: URL, _ x: DeleteStepExecutor) {\n        CallDeleteRunner.start(e, dir: d, executor: x) { _ in }\n    }\n}").isEmpty,
           "PB-6 T2: the runner's entry point from a surface passes (its work is on the delete queue)")
}
