import Foundation
import LiveTipsCore

/// PB-175: HubSpot's contacts and companies for the picker, plus the calls of FakeHubSpotCalls. Never the network.
final class FakeHubSpotPicker: CRMTransport {
    let calls = FakeHubSpotCalls()
    var searches: [(path: String, body: [String: Any])] = []
    func send(_ method: String, _ path: String, _ body: [String: Any]?) async throws -> (Int, [String: Any], [String: String]) {
        if method == "POST" && path == "/crm/v3/objects/contacts/search" {
            searches.append((path, body ?? [:]))
            return (200, ["results": [["id": "P7", "properties": ["firstname": "Mike", "lastname": "Brown", "email": "mike@northwind.example", "jobtitle": "CTO"]]]], [:])
        }
        if method == "POST" && path == "/crm/v3/objects/companies/search" {
            searches.append((path, body ?? [:]))
            return (200, ["results": [["id": "C9", "properties": ["name": "Northwind", "domain": "northwind.example"]]]], [:])
        }
        return try await calls.send(method, path, body)
    }
}

/// PB-175: a call with no guests, or with guests that match no contact, is not logged to a guess; the PM picks a
/// contact or company and the Call goes to exactly that record.
func crmPicker() async {
    // the reason the call page gives
    expect(CRMTargetGap.reason(targets: [], guests: 0) == .noGuests, "picker: no guests and no target is the no-guests reason")
    expect(CRMTargetGap.reason(targets: [], guests: 2) == .noMatch, "picker: guests that matched nothing is the no-match reason")
    expect(CRMTargetGap.reason(targets: [CRMRef("deals", "none")], guests: 0) == .noGuests, "picker: 'No deal' is not a target")
    expect(CRMTargetGap.reason(targets: [CRMRef("contacts", "P7")], guests: 0) == nil
           && CRMTargetGap.reason(targets: [CRMRef("companies", "C9")], guests: 1) == nil, "picker: a contact or a company is a target")

    let key = "22222222-2222-2222-2222-222222222222"
    let log = CRMCallLog(key: key, title: "Intro with Northwind", start: Date(timeIntervalSince1970: 1_780_000_000), durationMs: 600_000,
                         direction: "OUTBOUND", body: CRMCallLog.body(summary: ["Intro"], nextSteps: [], participants: [], link: "", key: key))
    let t = FakeHubSpotPicker(); let hs = HubSpotConnector(transport: t, sleep: { _ in })
    let q = CRMCallQueue()
    final class Stored { var id = "" }
    let st = Stored()
    func write(_ refs: [CRMRef]) async throws -> CRMCallResult {
        try await CRMCallSync.log(log, connector: hs, queue: q, fallback: CRMCallTarget(portalId: "500", callKey: key, associations: refs),
                                  load: { CRMCallTarget(callId: st.id, portalId: "500", callKey: key, associations: refs) },
                                  save: { st.id = $0 }, requireTarget: true)
    }
    // no pick: nothing is sent, not even an unlinked Call
    var err: CRMError? = nil
    do { _ = try await write([]) } catch { err = error as? CRMError }
    expect(err?.code == CRMTargetGap.noTargetCode && t.calls.calls.isEmpty && !t.calls.log.contains { $0.hasPrefix("POST /crm/v3/objects/calls") },
           "picker: with no contact, company or deal the Call is not written")

    // the app's write goes through the deal-aware write: the same guard
    var err2: CRMError? = nil
    do { _ = try await CRMCallDeal.write(log, connector: hs, queue: CRMCallQueue(), fallback: (CRMCallTarget(portalId: "500", callKey: key), ""),
                                         load: { nil }, save: { _, _ in }, requireTarget: true) } catch { err2 = error as? CRMError }
    expect(err2?.code == CRMTargetGap.noTargetCode && t.calls.calls.isEmpty && t.calls.log.isEmpty, "picker: the deal-aware write refuses it too")
    // fix round 1: an event that is not among the loaded calendar events is "not known", never "no guests"
    expect(CRMTargetGap.guests(occurrence: "ev1", event: nil) == nil
           && CRMTargetGap.reason(targets: [], guests: CRMTargetGap.guests(occurrence: "ev1", event: nil)) == .unknown,
           "picker: an event outside the calendar window is not reported as having no guests")
    expect(CRMTargetGap.guests(occurrence: "", event: (["Mike Brown"], ["mike@northwind.example"])) == nil, "picker: no saved occurrence: guests not known")
    expect(CRMTargetGap.guests(occurrence: "ev1", event: ([], [])) == 0
           && CRMTargetGap.reason(targets: [], guests: CRMTargetGap.guests(occurrence: "ev1", event: ([], []))) == .noGuests,
           "picker: a found event with no invitees is the no-guests reason")
    expect(CRMTargetGap.guests(occurrence: "ev1", event: (["Mike Brown", "Emily Clark"], ["mike@northwind.example", "emily@northwind.example"])) == 2
           && CRMTargetGap.reason(targets: [], guests: 2) == .noMatch, "picker: a found event with guests is the no-match reason")
    // the Apply window and the Call send() treat the refusal the same way (no failed line, no Retry)
    expect(CRMTargetGap.isGap(CRMTargetGap.error()) && !CRMTargetGap.isGap(CRMError(code: CRMTargetGap.noTargetCode, message: "x"))
           && !CRMTargetGap.isGap(CRMError(code: CRMPortal.mismatchCode, message: "x", scope: "portal")), "picker: only the target refusal is the gap")
    expect(CRMTargetGap.reason(targets: [], guests: nil) == .unknown && CRMTargetGap.reason(targets: [CRMRef("companies", "C9")], guests: nil) == nil,
           "picker: guests not known gives the neutral reason")

    // the search is read only and short queries are not sent
    let none = try? await hs.searchContacts(query: "M")
    expect(none?.isEmpty == true && t.searches.isEmpty, "picker: one letter sends no search")
    let found = (try? await hs.searchContacts(query: "Mike Br")) ?? []
    let cos = (try? await hs.searchCompanies(query: "north")) ?? []
    expect(found.map(\.id) == ["P7"] && found.first?.name == "Mike Brown" && cos.map(\.id) == ["C9"], "picker: search reads contacts and companies")
    expect(t.searches.count == 2 && t.calls.log.isEmpty, "picker: the search writes nothing")
    let f0 = ((t.searches[0].body["filterGroups"] as? [[String: Any]])?.first?["filters"] as? [[String: Any]])?.first
    expect(f0?["operator"] as? String == "CONTAINS_TOKEN" && f0?["value"] as? String == "Br*", "picker: the contact search sends a token filter of the last word")

    // after the pick the Call carries exactly the picked record
    let w = try? await write([CRMRef("contacts", found[0].id)])
    let made = w.flatMap { t.calls.assoc[$0.id] } ?? []
    expect(w?.created == true && made.count == 1 && made[0].hasPrefix("P7#") && st.id == w?.id && t.calls.calls.count == 1,
           "picker: after the pick the Call is logged once, to the picked contact only")
    // a company pick goes the same way, and a second write updates the same Call
    let again = try? await write([CRMRef("contacts", "P7"), CRMRef("companies", cos[0].id)])
    expect(again?.created == false && again?.id == w?.id && t.calls.calls.count == 1
           && (t.calls.assoc[w?.id ?? ""] ?? []).contains("companies/C9"), "picker: a second pick adds the company to the same Call")
}
