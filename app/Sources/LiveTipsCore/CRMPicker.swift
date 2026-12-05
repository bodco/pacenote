import Foundation

// PB-175: a call that matched no HubSpot contact (or had no guests) is not logged to a guess. The call page says why
// and lets the PM pick the contact or company; the Call is logged after the pick, to exactly that record.

public enum CRMTargetGap {
    /// Thrown by CRMCallSync.log when the call has no contact, company or deal to be logged to: nothing is sent.
    public static let noTargetCode = 422

    public enum Reason: Equatable { case noGuests, noMatch, unknown }

    /// Nil when the call has a target. `guests`: how many invitees the call's calendar event has (the PM left out); nil when the event is not known.
    public static func reason(targets: [CRMRef], guests: Int?) -> Reason? {
        let has = targets.contains { ["contacts", "companies", "deals"].contains($0.type) && !$0.id.isEmpty && $0.id != "none" }
        guard let guests else { return has ? nil : .unknown }      // no saved calendar occurrence: the guests are not known
        return has ? nil : (guests == 0 ? .noGuests : .noMatch)
    }

    public static func error() -> CRMError {
        CRMError(code: noTargetCode, message: "No HubSpot contact, company or deal is chosen for this call. Pick one on the call page.", scope: "target")
    }
}

extension HubSpotConnector {
    /// The picker's search: read only, by a name or an email start (two letters at least). Never creates anything.
    public func searchContacts(query: String) async throws -> [CRMContact] {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard q.count >= 2 else { return [] }
        let token = q.split(separator: " ").last.map(String.init) ?? q
        let r = try await call("POST", "/crm/v3/objects/contacts/search", [
            "filterGroups": ["firstname", "lastname", "email"].map { ["filters": [["propertyName": $0, "operator": "CONTAINS_TOKEN", "value": token + "*"]]] },
            "properties": ["firstname", "lastname", "email", "jobtitle"], "limit": 10])
        return ((r["results"] as? [[String: Any]]) ?? []).compactMap { c in
            guard let id = c["id"] as? String else { return nil }
            return CRMContact(id: id, name: [Self.p(c, "firstname"), Self.p(c, "lastname")].filter { !$0.isEmpty }.joined(separator: " "),
                              email: Self.p(c, "email"), role: Self.p(c, "jobtitle"))
        }
    }

    public func searchCompanies(query: String) async throws -> [CRMCompany] {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard q.count >= 2 else { return [] }
        let token = q.split(separator: " ").last.map(String.init) ?? q
        let r = try await call("POST", "/crm/v3/objects/companies/search", [
            "filterGroups": ["name", "domain"].map { ["filters": [["propertyName": $0, "operator": "CONTAINS_TOKEN", "value": token + "*"]]] },
            "properties": ["name", "domain"], "limit": 10])
        return ((r["results"] as? [[String: Any]]) ?? []).compactMap { c in
            guard let id = c["id"] as? String else { return nil }
            return CRMCompany(id: id, name: Self.p(c, "name"), domain: Self.p(c, "domain"))
        }
    }
}
