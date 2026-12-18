import LiveTipsCore
import SwiftUI

/// PB-17 (rules/hubspot-tasks.yaml > settings): Settings > Integrations > HubSpot > Tasks. Whose tasks, the queue,
/// the type, priority and default due date of new tasks, the automatic add after a call (off by default), where new
/// tasks go when Notion tasks are set up too, and a live check: "N tasks match now, synced X ago" with Refresh.
struct HubSpotTasksSection: View {
    @ObservedObject var model: SettingsModel
    @ObservedObject var store = HubSpotTasks.shared
    @State private var owners: [CRMOwner] = []
    @State private var queues: [(value: String, label: String)] = []
    @State private var types: [(value: String, label: String)] = CRMTasks.types.map { ($0, L("htask.type." + $0)) }
    @State private var priorities: [(value: String, label: String)] = CRMTasks.priorities.map { ($0, L("htask.prio." + $0)) }
    @State private var loadErr = ""

    private var s: Binding<CRMTasksSettings> { $model.config.crm.tasks }

    var body: some View {
        HubSpotSafeModeSection(model: model)
        Section {
            Toggle(L("htask.enabled"), isOn: s.enabled)
            if s.wrappedValue.enabled {
                Picker(L("htask.whose"), selection: Binding(get: { s.wrappedValue.whose }, set: { v in
                    s.wrappedValue.whose = v; s.wrappedValue.whoseName = owners.first { $0.id == v }?.name ?? ""
                })) {
                    Text(L("htask.whose.me")).tag("me")
                    Text(L("htask.whose.anyone")).tag("anyone")
                    if !["me", "anyone"].contains(s.wrappedValue.whose), !owners.contains(where: { $0.id == s.wrappedValue.whose }) {
                        Text(s.wrappedValue.whoseName.isEmpty ? L("int.hubspot.ownerUnknown") : s.wrappedValue.whoseName).tag(s.wrappedValue.whose)
                    }
                    ForEach(owners) { o in Text(o.name).tag(o.id) }
                }
                Picker(L("htask.queue"), selection: Binding(get: { s.wrappedValue.queueId }, set: { v in
                    s.wrappedValue.queueId = v; s.wrappedValue.queueName = queues.first { $0.value == v }?.label ?? ""
                })) {
                    Text(L("htask.queue.any")).tag("")
                    if !s.wrappedValue.queueId.isEmpty, !queues.contains(where: { $0.value == s.wrappedValue.queueId }) {
                        Text(s.wrappedValue.queueName.isEmpty ? s.wrappedValue.queueId : s.wrappedValue.queueName).tag(s.wrappedValue.queueId)
                    }
                    ForEach(queues, id: \.value) { q in Text(q.label).tag(q.value) }
                }
                .help(L("htask.queueHelp"))
                Picker(L("htask.type"), selection: s.type) { ForEach(types, id: \.value) { o in Text(o.label).tag(o.value) } }
                Picker(L("htask.priority"), selection: s.priority) { ForEach(priorities, id: \.value) { o in Text(o.label).tag(o.value) } }
                Picker(L("htask.due"), selection: s.dueDays) {
                    ForEach([0, 1, 3, 7], id: \.self) { d in Text(L("htask.due.\(d)")).tag(d) }
                }
                Toggle(L("htask.autoAdd"), isOn: s.autoAdd).help(L("htask.autoAddHelp"))
                if NotionTasks.shared.settings.ready {
                    Picker(L("htask.destination"), selection: s.destination) {
                        Text(L("htask.dest.notion")).tag("notion"); Text(L("htask.dest.hubspot")).tag("hubspot")
                    }
                    .help(L("htask.destinationHelp"))
                }
                HStack {
                    Group {
                        if store.busy { PNSpinner(size: 14); Text(L("common.checking")) }
                        else if !store.error.isEmpty { Text(store.error).foregroundStyle(PN.C.danger).lineLimit(2) }
                        else if let at = store.syncedAt { Text(L("htask.status", ["n": "\(store.shown.count)", "ago": ago(at)])) }
                        else { Text(L("htask.notChecked")) }
                    }
                    .font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    Spacer()
                    Button(L("htask.refresh")) { store.refresh() }.buttonStyle(.pnSecondary).disabled(store.busy)
                }
                if !loadErr.isEmpty { Text(loadErr).font(PN.Font.caption).foregroundStyle(PN.C.danger) }
            }
        } header: { Text(L("htask.title")).settingsAnchor("int.hubspot.tasks") } footer: {
            Text(L("htask.footer")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        }
        .onAppear { load() }
        .onChange(of: model.config.crm.tasks) { store.refresh() }    // the live check follows every change
    }

    private func ago(_ d: Date) -> String {
        let f = RelativeDateTimeFormatter(); f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US"); f.unitsStyle = .short
        return f.localizedString(for: d, relativeTo: ShotDemo.now)
    }

    /// Owners, queues, and the portal's own task types and priorities (HubSpot's defaults when a list cannot be read).
    private func load() {
        guard let hs = CRMService.shared.connector() as? HubSpotConnector else { return }
        Task {
            do {
                owners = try await hs.owners()
                queues = (try? await hs.taskOptions("hs_queue_membership_ids")) ?? []
                if let ts = try? await hs.taskOptions("hs_task_type"), !ts.isEmpty { types = ts }
                if let ps = try? await hs.taskOptions("hs_task_priority"), !ps.isEmpty { priorities = ps }
                loadErr = ""
            } catch { loadErr = (error as? CRMError)?.message ?? error.localizedDescription }
            if s.wrappedValue.enabled { store.refresh() }
        }
    }
}

/// PB-212 (rules/hubspot-tasks.yaml > safe_mode): the writes HubSpot safe mode holds, kept in state/hubspot-safe-mode.json
/// until the person confirms or skips each one. The connector of CRMService gets `queue` while safe mode is on.
@MainActor
final class HubSpotSafeModeStore: ObservableObject {
    static let shared = HubSpotSafeModeStore()
    let queue: HubSpotSafeMode
    @Published private(set) var pending: [HubSpotHeldWrite] = []
    @Published private(set) var sending: String?
    @Published var line = ""

    private init() {
        queue = HubSpotSafeMode(path: (CallEngine.shared.appRoot as NSString).appendingPathComponent("state/hubspot-safe-mode.json"))
        queue.heldMessage = L("hsafe.held")
        queue.blockedMessage = L("hsafe.blocked")
        queue.goneMessage = L("hsafe.gone")
        queue.noAnswerMessage = L("hsafe.noAnswer")
        queue.portalMessage = L("hsafe.portal")
        queue.linkedMessage = L("hsafe.linked")
        queue.offlineMessage = L("hsafe.offline")
        queue.callGoneMessage = L("hsafe.callGone")
        queue.onChange = { Task { @MainActor in HubSpotSafeModeStore.shared.reload() } }
        reload()
    }

    /// The list from the file (read in the background the first time, so it is there after a restart).
    func reload() { Task { pending = await queue.current() } }

    /// What the row says: the kind, with a task's subject or new status, or the HubSpot id; never a note's text.
    static func title(_ w: HubSpotHeldWrite) -> String {
        switch w.kind {
        case "task.create": return L("hsafe.kind.taskCreate", ["title": w.subject])
        case "task.update": return L("hsafe.kind.taskUpdate", ["id": w.objectId, "status": L("htask.st." + w.subject)])
        case "task.delete": return L("hsafe.kind.taskDelete", ["id": w.objectId])
        case "note": return L("hsafe.kind.note")
        case "call.delete": return L("hsafe.kind.callDelete", ["id": w.objectId])
        default: return L("hsafe.kind.delete", ["object": w.object, "id": w.objectId])
        }
    }

    /// Confirm: sent once (it leaves the queue first); a note or a task of a call gets its line in that call's sync log
    /// (confirmHeld), a new task then links its commitment and the lists refresh.
    func confirm(_ w: HubSpotHeldWrite) {
        guard sending == nil else { return }
        guard let hs = CRMService.shared.connector() as? HubSpotConnector else { line = L("crm.notConnected"); return }
        sending = w.id; line = ""
        Task {
            // fix round 1: a note or a task of a call that "Delete call..." is deleting (or deleted, or whose HubSpot
            // items it removed) is not sent: that delete's HubSpot list was fixed when it started and would miss it
            if let stem = Self.callStem(w), !(await CallWriteGate.extrasDecision(file: stem, system: .hubspot).allows) {
                line = L("hsafe.callGone"); sending = nil; reload(); return
            }
            do {
                let r = try await hs.confirmHeld(w.id, queue: queue)
                if r.write.kind == "task.create" { HubSpotTasks.shared.linkConfirmed(r.write, taskId: (r.answer["id"] as? String) ?? "") }
                if r.write.object == "tasks" { HubSpotTasks.shared.refresh() }
                CRMSyncLogStore.shared.version += 1       // fix round 1: the call's sync log has the new line
                line = CRMSyncRecorder.status(L("hsafe.sent"), saved: r.logged)
            } catch { line = (error as? CRMError)?.message ?? error.localizedDescription }
            sending = nil
            reload()
        }
    }

    /// The call a held create belongs to (the stem its Confirm logs to), nil for any other write.
    static func callStem(_ w: HubSpotHeldWrite) -> String? {
        guard w.kind == "note" || w.kind == "task.create", let s = w.context["stem"], !s.isEmpty else { return nil }
        return s
    }

    /// Skip: dropped, never sent.
    func skip(_ w: HubSpotHeldWrite) {
        Task {
            if !(await queue.skip(w.id)) { line = L("hsafe.gone") }
            reload()
        }
    }
}

/// Settings > Integrations > HubSpot > Tasks, first section: the safe mode switch and the writes waiting for Confirm.
struct HubSpotSafeModeSection: View {
    @ObservedObject var model: SettingsModel
    @ObservedObject var store = HubSpotSafeModeStore.shared

    var body: some View {
        Section {
            Toggle(L("hsafe.toggle"), isOn: $model.config.crm.safeMode).help(L("hsafe.help"))
            if store.pending.isEmpty {
                if model.config.crm.safeMode { Text(L("hsafe.none")).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
            } else {
                ForEach(store.pending) { w in
                    HStack(alignment: .top, spacing: 8) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(HubSpotSafeModeStore.title(w)).font(PN.Font.body).foregroundStyle(PN.C.text).fixedSize(horizontal: false, vertical: true)
                            Text(w.error.isEmpty ? CallPageView.fmt("dMMMHHmm").string(from: w.at) : w.error)
                                .font(PN.Font.caption).foregroundStyle(PN.C.text3).lineLimit(2)
                        }
                        Spacer(minLength: 0)
                        if store.sending == w.id { PNSpinner(size: 14) }
                        Button(L("hsafe.confirm")) { store.confirm(w) }.buttonStyle(.pnSecondary).disabled(store.sending != nil)
                        Button(L("hsafe.skip")) { store.skip(w) }.buttonStyle(.pnTertiary).disabled(store.sending != nil)
                    }
                }
            }
            if !store.line.isEmpty { Text(store.line).font(PN.Font.caption).foregroundStyle(PN.C.text3).lineLimit(2) }
        } header: { Text(L("hsafe.title")) } footer: {
            Text(L("hsafe.footer")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        }
        .onAppear { store.reload() }
    }
}
