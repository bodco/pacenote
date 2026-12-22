// Volya layout of the Tracker (PB-77, group 1 of Task 4: board Tracker; handoff spec sections 4, 5 and 8).
// One view: TrackerScreen keeps the tab, the filters, the search and the new task; list, groups, facts, doneBinding,
// rowMenu, newItem and addTask are shared with the other layout. Tabs are one segmented group with the counts in the
// titles (4.2: no big numbers), a filter is a chip (selected when set, 4.4), a group is a card with a state chip for its
// count (Overdue: error, Waiting: needs you), a task row has a real checkbox, a decision or risk its state chip.

import SwiftUI
import LiveTipsCore

extension TrackerScreen {
    var volyaBody: some View {
        VolyaPage {
            VolyaPageBar(crumb: L("home.nav.tracker"))
        } content: {
            VolyaTitleBlock(meta: subline, title: VTitle("home.nav.tracker", size: .m)) {
                if model.loading { PNSpinner(size: VM.spinner) }
                if PacenoteAccount.shared.signedIn {      // PB-321: pull what the phone and colleagues changed, now
                    VButton(L("tracker.refresh"), kind: .secondary) { refreshFromServer() }
                }
                if tab == "tasks" || notionOn {
                    VButton(L(tab == "tasks" ? "tracker.newTask" : tab == "decisions" ? "tracker.newDecision" : "tracker.newRisk"),
                            kind: .primary, arrow: true) { newItem() }
                }
            }
            if !notionOn {
                VBanner(kind: .warning, text: L("tracker.localBanner"), action: VBannerAction(L("export.connectNotion")) { SettingsWindow.show(tab: "notion") })
            }
            VSegmented(options: [VOption("tasks", L("page.tab.tasks") + " \(list(.task).count)"),
                                 VOption("decisions", L("page.tab.decisions") + " \(list(.decision).count)"),
                                 VOption("risks", L("page.tab.risks") + " \(list(.risk).count)")],
                       selection: $tab)
                .fixedSize()
            ViewThatFits(in: .horizontal) {
                HStack(spacing: VM.gap) { filterMenus; Spacer(minLength: VM.gap); VField(text: $find, placeholder: L("tracker.find"), kind: .search).frame(width: VP.find) }
                VStack(alignment: .leading, spacing: VM.gap) {
                    HStack(spacing: VM.gap) { filterMenus }
                    VField(text: $find, placeholder: L("tracker.find"), kind: .search).frame(width: VP.find)
                }
            }
            if newOpen && tab == "tasks" { volyaNewTask }
            if !org.note.isEmpty {
                if org.noteIsError { VBanner(kind: .error, text: org.note) } else { VolyaCaption(text: org.note) }
            }
            ForEach(groups.filter { !$0.rows.isEmpty }, id: \.title) { g in
                VCard {
                    VolyaCardHead(title: g.title, count: "\(g.rows.count)",
                                  state: g.kind == .danger ? .state(.error) : g.kind == .waiting ? .state(.needs) : .plain)
                    ForEach(sorted(g.rows)) { r in volyaTrackerRow(r, danger: g.kind == .danger) }
                }
            }
            if list(tab == "decisions" ? .decision : tab == "risks" ? .risk : .task).isEmpty {
                VCard { VolyaCaption(text: L("page.tasks.none")) }
            }
            VolyaCaption(text: L(footKey))
        }
        .sheet(item: $orgSheet) { m in OrgItemSheet(mode: m) { orgSheet = nil } }
    }

    /// A filter's label: a chip with the name and the value, selected (accent) when the filter is set (spec 4.4).
    func volyaFilterLabel(_ label: String, _ value: String, set: Bool) -> some View {
        VChip(text: label + ": " + value + " ▾", kind: set ? .selected : .plain)
    }

    /// The decision or risk state as a chip (spec 4.3): proposed needs you, a risk needs you until closed, made is ready.
    private func volyaItemChip(_ r: TrackerItem, _ fourth: String) -> some View {
        let s = r.status.lowercased()
        let proposed = ["proposed", "draft", "pending", "waiting"].contains(s)
        let quiet = ["reverted", "superseded", "cancelled", "canceled"].contains(s) || (r.kind == .risk && r.done)
        let state: VChipState = (r.kind == .risk && !r.done) || proposed ? .needs : quiet ? .off : .ready
        return VChip(text: fourth.isEmpty ? L("tracker.open") : fourth, kind: .state(state), small: true)
    }

    private func volyaTrackerRow(_ r: TrackerItem, danger: Bool) -> some View {
        let f = facts(r)
        let callLine = r.callFile.isEmpty ? (r.orgItem == nil ? r.callTitle : "") : ""
        let sub = [r.project, f.third, callLine, f.note].filter { !$0.isEmpty }.joined(separator: " · ")
        return HStack(alignment: .center, spacing: VM.gap) {
            if r.kind == .task {
                VCheckbox(label: "", isOn: doneBinding(r)).fixedSize()
                    .accessibilityLabel(L("reg.markDoneA11y", ["text": r.title]))
                    .disabled(r.orgItem.map { !$0.canEdit } ?? false)
            }
            VRow(title: r.title, sub: sub) {
                HStack(spacing: VM.tight) {
                    if !r.callFile.isEmpty {
                        VButton(r.callTitle.isEmpty ? L("tracker.call") : r.callTitle, kind: .link, height: VM.buttonInline) { CallPageWindow.show(file: r.callFile) }
                    }
                    if r.kind == .task {
                        VChip(text: f.fourth, kind: danger ? .state(.error) : r.done ? .state(.off) : .plain, small: true)
                    } else {
                        volyaItemChip(r, f.fourth)
                    }
                }
            }
        }
        .contentShape(Rectangle())
        .onTapGesture(count: 2) { if let u = URL(string: r.url), !r.url.isEmpty { NSWorkspace.shared.open(u) } }
        .contextMenu { rowMenu(r) }
    }

    private var volyaNewTask: some View {
        let choices = newTaskChoices
        return VCard {
            HStack(spacing: VM.gap) {
                VField(text: $newText, placeholder: L("page.tasks.addPh"), onSubmit: addTask)
                Menu {
                    ForEach(choices.projects, id: \.slug) { p in Button(p.name) { newProject = p.slug } }
                } label: { VChip(text: choices.chosen + " ▾") }
                    .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
                VButton(L("page.tasks.add"), kind: .primary, action: addTask)
                    .disabled(newText.trimmingCharacters(in: .whitespaces).isEmpty || newProject.isEmpty)
            }
        }
    }
}
