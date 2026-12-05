import SwiftUI
import LiveTipsCore

// PB-175: a call with no guests, or whose guests match no HubSpot contact, is never logged to a guess. The call page
// says why and lets the PM pick the contact or company; the Call is logged right after the pick.

enum CRMPickerFlow {
    /// Why the call has no HubSpot target, or nil (not connected, no CRM use of this call, or it has a target).
    /// Shown only when the PM uses HubSpot for this call: its link file exists (Refresh ran) or Auto logging is on.
    /// `events`: the calendar events to look the call's event up in (the publisher's new value when the calendar reloads).
    @MainActor static func gap(file: String, events: [CalendarService.CalEvent]? = nil) -> CRMTargetGap.Reason? {
        guard CRMService.shared.connected else { return nil }
        let base = file.hasSuffix(".md") ? String(file.dropLast(3)) : file
        let link = CRMLink.load(base: base)
        guard link != nil || SettingsWindow.model.config.crm.autoWrites(.calls) else { return nil }
        let l = link ?? CRMLink()
        // an event outside the loaded calendar window (or a calendar not loaded yet) is "not known", never "no guests"
        let ev = l.occurrence.isEmpty ? nil : (events ?? CalendarService.shared.events).first(where: { ([$0.id] + $0.copies).contains(l.occurrence) })
        return CRMTargetGap.reason(targets: CRMCallLogger.refs(l),
                                   guests: CRMTargetGap.guests(occurrence: l.occurrence, event: ev.map { ($0.attendees, $0.emails) }))
    }

    /// Stores the picked record in the call's link (a link of another portal is not kept) and logs the Call.
    /// Returns "" when logged, else the line to show.
    @MainActor static func pick(file: String, contact: CRMContact?, company: CRMCompany?) async -> String {
        let base = file.hasSuffix(".md") ? String(file.dropLast(3)) : file
        guard let c = CRMService.shared.connector() else { return L("crm.notConnected") }
        do {
            let portal = try await c.portalId()
            var l = CRMLink.load(base: base) ?? CRMLink()
            if l.portalId != portal {
                var fresh = CRMLink(); fresh.callKey = l.callKey; fresh.occurrence = l.occurrence
                l = fresh
            }
            l.portalId = portal
            l = CRMCallLogger.keyed(base: base, l)
            let merged = CRMPeopleFlow.merge(l, company: company, contacts: contact.map { [$0] } ?? [])
            // in the call's queue turn, like Relink, so it never lands in the middle of a Call write
            _ = try await CRMCallSync.relink(key: l.callKey) {
                var d = CRMLink.load(base: base) ?? merged
                if d.portalId != merged.portalId { d = merged }      // another portal's ids (deal, Call, Meeting) never stay
                else { d.companyId = merged.companyId; d.companyName = merged.companyName; d.contactIds = merged.contactIds; d.contactNames = merged.contactNames }
                d.save(base: base)
            }
        } catch {
            return (error as? CRMError)?.message ?? error.localizedDescription
        }
        return await CRMCallLogger.run(file, source: "click").line
    }
}

struct CRMNoTargetLine: View {
    let file: String
    @State private var reason: CRMTargetGap.Reason? = nil
    @State private var open = false
    @State private var query = ""
    @State private var contacts: [CRMContact] = []
    @State private var companies: [CRMCompany] = []
    @State private var busy = false
    @State private var status = ""
    @State private var searches = CRMLatestOnly()
    @Environment(\.pnTheme) private var t

    var body: some View {
        // a container that always exists, so the task runs even while there is nothing to show
        VStack(alignment: .leading, spacing: 8) {
            if let r = reason {
                PageStatusLine(key: "HubSpot", kind: .notReady, value: L(r == .noGuests ? "crm.pick.noGuests" : r == .noMatch ? "crm.pick.noMatch" : "crm.pick.unknown")) {
                    Button(L(open ? "crm.pick.hide" : "crm.pick.button")) { open.toggle() }.buttonStyle(.pnRow)
                }
                if open { picker }
            }
            // also after a successful pick, when the reason is gone ("Logged to HubSpot.")
            if !status.isEmpty { Text(status).font(t.homeText(13)).foregroundStyle(PN.C.text3) }
        }
        .task(id: file) {
            // another call's page: nothing of the previous call's picker stays
            status = ""; open = false; query = ""; contacts = []; companies = []
            reason = CRMPickerFlow.gap(file: file)
        }
        // the calendar loads (or reloads) after the page opened: the guests may be known now (@Published sends the new
        // array before the property changes, so it is passed in)
        .onReceive(CalendarService.shared.$events.dropFirst()) { evs in if !busy { reason = CRMPickerFlow.gap(file: file, events: evs) } }
    }

    private var picker: some View {
        VStack(alignment: .leading, spacing: 6) {
            TextField(L("crm.pick.search"), text: $query)
                .textFieldStyle(.roundedBorder)
                .onChange(of: query) { _, q in search(q) }
            ForEach(contacts, id: \.id) { k in
                Button(L("crm.pick.contact", ["name": k.name.isEmpty ? k.email : k.name, "email": k.email])) { choose(contact: k, company: nil) }
                    .buttonStyle(.pnRow).disabled(busy)
            }
            ForEach(companies, id: \.id) { co in
                Button(L("crm.pick.company", ["name": co.name])) { choose(contact: nil, company: co) }
                    .buttonStyle(.pnRow).disabled(busy)
            }
        }
        .padding(.leading, 124)
    }

    private func search(_ q: String) {
        let token = searches.begin()
        guard q.trimmingCharacters(in: .whitespaces).count >= 2 else { contacts = []; companies = []; return }
        Task {
            try? await Task.sleep(nanoseconds: 300_000_000)      // the PM is still typing: only the last query is sent
            guard searches.isLatest(token), let hs = CRMService.shared.connector() as? HubSpotConnector else { return }
            do {
                async let k = hs.searchContacts(query: q)
                async let co = hs.searchCompanies(query: q)
                let (kk, cc) = try await (k, co)
                guard searches.isLatest(token) else { return }
                contacts = kk; companies = cc
                if kk.isEmpty && cc.isEmpty { status = L("crm.pick.none") } else { status = "" }
            } catch {
                guard searches.isLatest(token) else { return }
                status = (error as? CRMError)?.message ?? error.localizedDescription
            }
        }
    }

    private func choose(contact: CRMContact?, company: CRMCompany?) {
        busy = true; status = L("crm.writing")
        Task {
            let line = await CRMPickerFlow.pick(file: file, contact: contact, company: company)
            busy = false
            if line.isEmpty { status = L("crm.pick.done"); open = false; reason = CRMPickerFlow.gap(file: file) } else { status = line }
        }
    }
}
