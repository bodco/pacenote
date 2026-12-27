import AppKit
import LiveTipsCore
import SwiftUI

// 0.10.0 (Meeting Sheet, phase 5): the Meeting Sheet tab of an upcoming call (S6), its Readiness (S7), Sources
// (the per-source report) and Versions tabs. Facts carry the number of their source: hover shows the quote, where
// it is and when it was checked, a click opens the source. Status chips are an icon and a word, never colour alone.
// An inline edit marks the fact Edited and Refresh never overwrites it. Mockups: ms/mockups/S6Sheet, S7Ready.

/// The open sheet of a page: loads, saves (edits), recomputes readiness through the sidecar off the main thread.
@MainActor
final class SheetDoc: ObservableObject {
    @Published var path: String
    @Published var sheet: MeetingSheet?
    @Published var versions: [(n: Int, path: String)] = []
    @Published var note = ""
    @Published var checking = false

    private var editGeneration = 0

    init(path: String) {
        self.path = path
        self.sheet = SheetCache.shared.load(path)
        self.versions = SheetCache.shared.cachedVersions(of: path)
        reload()
        // PB-270 (review 1): the stamp already proved the file moved, so the read is forced (a read still running or an
        // equal cached mtime must not swallow the signal); an equal result still publishes nothing
        watcher = SheetFileWatcher(path: path) { [weak self] in self?.reload() }
    }

    /// PB-270: watches the sheet file's stamp off the main thread; the main thread hears only when it moved.
    private var watcher: SheetFileWatcher?

    /// A forced reload: after an edit, a failed save or a readiness run (the file is known to have moved).
    func reload() { pull(force: true) }

    /// PB-270: the page follows the file; an unchanged mtime costs one stat and publishes nothing.
    func syncIfChanged() { pull(force: false) }

    private func pull(force: Bool) {
        let currentPath = path
        let generation = editGeneration
        SheetCache.shared.loadAsync(currentPath, force: force) { [weak self] loaded, vers in
            guard let self, self.path == currentPath, generation == self.editGeneration else { return }
            // PB-270: every assignment redraws the whole page, so only a real difference is published
            if SheetSync.changed(self.sheet, loaded) { self.sheet = loaded }
            if SheetSync.versionsChanged(self.versions, vers) { self.versions = vers }
        }
    }

    /// PB-100: the last deleted fact while its Undo is offered (until the next change, or 10 seconds).
    @Published var undo: SheetEdit.DeletedFact?
    private var undoToken = 0
    private var undoFile: Data?           // the file before the delete: Undo lays back the keys the app does not model

    /// Apply a change, save it, then let the sidecar compute readiness again (auto questions, old facts).
    func change(_ f: (inout MeetingSheet) -> Bool) {
        undo = nil
        apply(f)
    }

    /// PB-100: delete a fact with Undo instead of a confirm dialog; the delete is kept on Refresh like an edit.
    func delete(factID: String) {
        guard var s = sheet else { return }
        undo = nil
        guard let gone = SheetEdit.deleteFact(&s, factID: factID) else { return }
        let targetPath = path
        let updated = s
        editGeneration += 1
        let generation = editGeneration
        sheet = updated
        SheetCache.shared.writeAsync(updated, to: targetPath, keepPrevious: true) { [weak self] ok, before in
            guard let self, self.path == targetPath else { return }
            guard ok else {
                self.note = L("sheet.ui.err.save")
                if generation == self.editGeneration { self.reload() }
                return
            }
            guard generation == self.editGeneration else { return }
            self.undo = gone
            self.undoFile = before
            self.undoToken += 1
            let t = self.undoToken
            DispatchQueue.main.asyncAfter(deadline: .now() + 10) { [weak self] in
                if let self, self.undoToken == t { self.undo = nil }
            }
            self.recheck()
        }
    }

    func undoDelete() {
        guard let d = undo else { return }
        undo = nil
        apply(layBack: undoFile) { SheetEdit.restoreFact(&$0, d) }
    }

    @discardableResult
    private func apply(layBack raw: Data? = nil, _ f: (inout MeetingSheet) -> Bool) -> Bool {
        guard var s = sheet, f(&s) else { return false }
        let targetPath = path
        editGeneration += 1
        let generation = editGeneration
        sheet = s
        SheetCache.shared.writeAsync(s, to: targetPath, layBack: raw) { [weak self] ok, _ in
            guard let self, self.path == targetPath else { return }
            if !ok {
                self.note = L("sheet.ui.err.save")
                if generation == self.editGeneration { self.reload() }
                return
            }
            if generation == self.editGeneration { self.recheck() }
        }
        return true
    }

    func recheck() {
        checking = true
        SheetCLI.run("readiness", args: ["--sheet", path, "--app-root", SheetCLI.appRoot]) { r in
            self.checking = false
            if let e = SheetCLI.error(r), r.json?["state"] == nil { self.note = L("sheet.ui.err.readiness", ["e": e]) }
            self.reload()
        }
    }

    var base: String { SheetFiles.base(of: path) }
}

/// PB-270: watches one sheet file by its stamp (mtime, size, inode) on the background sheet queue. The sheet is saved
/// atomically (a new inode each time), so a vnode source would die on the first write; the stamp poll also sees a file
/// that appears later. The main thread is told only when the stamp moved.
final class SheetFileWatcher: @unchecked Sendable {
    private let path: String
    private let interval: TimeInterval
    private let onChange: @MainActor () -> Void
    private var watch = SheetStampWatch()      // touched only on the sheet queue

    init(path: String, interval: TimeInterval = 2, onChange: @escaping @MainActor () -> Void) {
        self.path = path
        self.interval = interval
        self.onChange = onChange
        // PB-270 (review 1): the baseline at once (not after the first interval), so a write in the first seconds reports
        BackgroundIO.sheetQueue.async { [weak self] in
            guard let self else { return }
            _ = self.watch.changed(FileStamp.probe(path: self.path))
            self.look()
        }
    }

    /// One look at the stamp on the sheet queue, then the next one; the chain ends when the watcher is released.
    private func look() {
        BackgroundIO.sheetQueue.asyncAfter(deadline: .now() + interval) { [weak self] in
            guard let self else { return }
            if self.watch.changed(FileStamp.probe(path: self.path)) {
                DispatchQueue.main.async { MainActor.assumeIsolated { self.onChange() } }
            }
            self.look()
        }
    }
}

/// The Meeting Sheet tab (S6).
struct MeetingSheetTab: View {
    @ObservedObject var doc: SheetDoc
    @ObservedObject var prefs = SheetPrefs.shared
    var onRefresh: () -> Void
    var onEditBlocks: () -> Void
    var onCompare: (Int) -> Void = { _ in }
    var onMethod: ((String) -> Void)? = nil      // PB-111: set where the call is known
    var call: StartCallModel? = nil              // PB-111: the call of this sheet (its method, live or not)
    @State private var width: CGFloat = 0       // 0.10.0 (Meeting Sheet, polish): the right column only on a wide page

    var body: some View {
        if let s = doc.sheet {
            // 0.10.0 (Meeting Sheet, polish): the right column "On this sheet" (mockup S6) when the page is wide enough
            ScrollViewReader { proxy in
                HStack(alignment: .top, spacing: 16) {
                    VStack(alignment: .leading, spacing: 16) {
                        headerLine(s)
                        OrgCardChangedLine(sheetPath: doc.path)     // 0.17.0 (contract 9 block 3): a colleague changed the card
                        let d = SheetDiffCounts.of(s)
                        if !d.isEmpty { diffBanner(s, d) }
                        if !doc.note.isEmpty { Text(doc.note).font(PN.Font.caption).foregroundStyle(PN.C.pending) }
                        // PB-100: the last fact of a block deleted and the block is no longer shown: Undo stays here
                        if let u = doc.undo, !(u.blockID == s.block(.myFocus)?.id ? myFocusShown(s) : s.shownBlocks.contains(where: { $0.id == u.blockID })) {
                            PageCard(spacing: 4) { SheetUndoRow(doc: doc, undo: u) }.id("sheet-undo-top")
                        }
                        myFocus(s).id("sheet-block-" + (s.block(.myFocus)?.id ?? "my_focus"))
                        ForEach(s.shownBlocks.filter { $0.type != .myFocus }) { b in
                            // PB-270: a card takes its block, its Undo and its facts' context as values and is skipped when they are equal
                            SheetBlockCard(doc: doc, block: b, sheet: s, undo: doc.undo, onRefresh: onRefresh, onMethod: onMethod, call: call)
                                .equatable().id("sheet-block-" + b.id)
                        }
                        hiddenLine(s)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    if width >= 900 { SheetOnThisSheet(sheet: s, myFocusShown: myFocusShown(s)) { id in
                        withAnimation(.easeInOut(duration: 0.25)) { proxy.scrollTo("sheet-block-" + id, anchor: .top) }
                    }.frame(width: 232) }
                }
                .background(GeometryReader { g in
                    Color.clear.onAppear { width = g.size.width }.onChange(of: g.size.width) { _, w in width = w }
                })
                // PB-432: the Undo of a block that just went away sits at the top: bring it into view
                .onChange(of: doc.undo?.fact.id) { _, id in
                    guard id != nil, let u = doc.undo, let s = doc.sheet,
                          !(u.blockID == s.block(.myFocus)?.id ? myFocusShown(s) : s.shownBlocks.contains(where: { $0.id == u.blockID })) else { return }
                    withAnimation(.easeInOut(duration: 0.25)) { proxy.scrollTo("sheet-undo-top", anchor: .top) }
                }
            }
        } else {
            PageCard { PageEmpty(icon: "doc.text", title: L("sheet.ui.err.read"), text: doc.path) }
        }
    }

    private func headerLine(_ s: MeetingSheet) -> some View {
        let read = s.sources.filter { [.full, .summarized, .truncated].contains($0.used) }.count
        let skipped = s.sources.filter { $0.used == .skipped }.count
        var parts: [String] = []
        if let b = s.builtAt { parts.append(L("sheet.ui.head.built", ["at": SheetLabels.date(b), "route": s.route.map { AIRoute.name($0) } ?? "-"])) }
        else { parts.append(L("sheet.ui.head.notBuilt")) }
        parts.append(skipped > 0 ? L("sheet.ui.head.readSkipped", ["n": "\(read)", "k": "\(skipped)"]) : L("sheet.ui.head.read", ["n": "\(read)"]))
        if let v = s.versions?.map(\.n).max() { parts.append(L("sheet.ui.head.version", ["n": "\(v)"])) }
        return HStack(spacing: 10) {
            Text(parts.joined(separator: " · ")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            SheetReadinessPill(badge: s.readinessBadge)
            VisibilityBadge(transcript: doc.base + ".md")      // 0.17.0 (B6b): "Visible to your team lead"
            if doc.checking { PNSpinner(size: 16) }
            Spacer()
            Button(L("sheet.ui.blocks.edit"), action: onEditBlocks).buttonStyle(.pnTertiary)
        }
    }

    private func diffBanner(_ s: MeetingSheet, _ d: SheetDiffCounts) -> some View {
        PageCard(spacing: 8, tint: PN.C.accent) {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: "arrow.triangle.2.circlepath").foregroundStyle(PN.C.accent)
                VStack(alignment: .leading, spacing: 4) {
                    Text(L("sheet.ui.diff.title", ["at": SheetLabels.date(s.refreshedAt ?? s.builtAt)])).font(PN.Font.body.weight(.semibold))
                    Text(L("sheet.ui.diff.counts", ["new": "\(d.new)", "changed": "\(d.changed)", "gone": "\(d.gone)"])
                         + (d.keptEdits > 0 ? " " + L("sheet.ui.diff.kept", ["n": "\(d.keptEdits)"]) : ""))
                        .font(PN.Font.body).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                }
                Spacer()
                if let prev = (s.versions?.map(\.n).max()).map({ $0 - 1 }), prev > 0 {
                    Button(L("sheet.ui.diff.compare", ["n": "\(prev)"])) { onCompare(prev) }.buttonStyle(.pnTertiary)
                }
                Button(L("sheet.ui.diff.accept")) { doc.change { SheetEdit.acceptDiff(&$0); return true } }.buttonStyle(.pnSecondary)
            }
        }
    }

    private func myFocusShown(_ s: MeetingSheet) -> Bool {
        guard let b = s.block(.myFocus) else { return false }
        return b.visible || !prefs.focus.isEmpty
    }

    /// My focus on top: the fields from Settings > Meeting Sheet, each with its fact or "Not found".
    @ViewBuilder private func myFocus(_ s: MeetingSheet) -> some View {
        if let b = s.block(.myFocus), b.visible || !prefs.focus.isEmpty {
            PageCard(spacing: 6, tint: PN.C.accent) {
                PageLabel(text: L("sheet.ui.myFocus")) { Text(L("sheet.ui.myFocus.yours")).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
                let facts = b.facts
                let extra = facts.filter { f in !prefs.focus.contains { $0.caseInsensitiveCompare(f.label ?? "") == .orderedSame } }
                // PB-399: the fields with an answer are rows; the ones nobody answered are one short line, not one warning each
                let rows = SheetFocusRows.of(fields: prefs.focus, facts: facts)
                ForEach(rows.answered) { f in SheetFactRow(doc: doc, fact: f, ctx: .of(s, f)).equatable() }
                if !rows.unanswered.isEmpty {
                    Label(L("sheet.ui.myFocus.noAnswer", ["list": rows.unanswered.joined(separator: ", ")]), systemImage: "questionmark.circle")
                        .font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.pending).padding(.vertical, 3)
                }
                ForEach(extra) { f in SheetFactRow(doc: doc, fact: f, ctx: .of(s, f)).equatable() }
                if let u = doc.undo, u.blockID == b.id { SheetUndoRow(doc: doc, undo: u) }   // PB-100
            }
        }
    }

    @ViewBuilder private func hiddenLine(_ s: MeetingSheet) -> some View {
        let hidden = s.blocks.filter { !$0.visible }
        let empty = s.blocks.filter { $0.visible && $0.onlyIfData && $0.facts.isEmpty }
        let nothing = s.blocks.filter { $0.visible && $0.nothingFound }       // 0.10.2 (Q, v4)
        if !hidden.isEmpty || !empty.isEmpty || !nothing.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                if !hidden.isEmpty {
                    HStack(spacing: 6) {
                        Text(L("sheet.ui.blocks.hidden", ["list": hidden.map(\.title).joined(separator: ", ")])).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                        ForEach(hidden) { b in
                            Button(L("sheet.ui.block.showNamed", ["title": b.title])) { doc.change { SheetEdit.block(&$0, id: b.id, .show) } }.buttonStyle(.pnTertiary)
                        }
                    }
                }
                if !empty.isEmpty {
                    Text(L("sheet.ui.blocks.onlyIfData", ["list": empty.map(\.title).joined(separator: ", ")])).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                }
                if !nothing.isEmpty {
                    Text(L("sheet.ui.blocks.nothingFound", ["list": nothing.map(\.title).joined(separator: ", ")])).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                }
            }
            .padding(.horizontal, 6)
        }
    }
}

/// 0.10.0 (Meeting Sheet, polish): the right column of S6. "On this sheet": the facts by status, then each block with
/// its facts, not found and conflicts (a click scrolls to the block), then a short sources report.
struct SheetOnThisSheet: View {
    let sheet: MeetingSheet
    var myFocusShown: Bool
    var go: (String) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            PageCard(spacing: 6) {
                PageLabel(text: L("sheet.ui.nav.title")) { EmptyView() }
                ForEach(SheetBlockCount.statuses(sheet).filter { $0.1 > 0 }, id: \.0.rawValue) { st, n in
                    HStack(spacing: 6) {
                        let l = legend(st)
                        Label(l.text, systemImage: l.icon).font(PN.Font.caption.weight(.semibold)).foregroundStyle(l.color)
                        Spacer()
                        Text("\(n)").font(PN.Font.caption.monospacedDigit()).foregroundStyle(PN.C.text2)
                    }
                }
                Divider().padding(.vertical, 4)
                PageLabel(text: L("sheet.ui.nav.blocks")) { EmptyView() }
                ForEach(blocks) { b in
                    let c = SheetBlockCount.of(b)
                    Button { go(b.id) } label: {
                        VStack(alignment: .leading, spacing: 1) {
                            Text(b.type == .myFocus ? L("sheet.ui.myFocus") : b.title).font(PN.Font.body.weight(.medium)).foregroundStyle(PN.C.text).lineLimit(1)
                            HStack(spacing: 6) {
                                Text(L("sheet.ui.nav.facts", ["n": "\(c.facts)"])).foregroundStyle(PN.C.text3)
                                if c.notFound > 0 { Text(L("sheet.ui.nav.notFound", ["n": "\(c.notFound)"])).foregroundStyle(PN.C.pending) }
                                if c.conflicts > 0 { Text(L("sheet.ui.nav.conflicts", ["n": "\(c.conflicts)"])).foregroundStyle(PN.C.pending) }
                            }
                            .font(PN.Font.caption).lineLimit(1)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain).padding(.vertical, 2)
                }
                Text(L("sheet.ui.nav.hint")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true).padding(.top, 4)
            }
            if !sheet.sources.isEmpty {
                PageCard(spacing: 6) {
                    PageLabel(text: L("sheet.ui.sources.report")) { EmptyView() }
                    ForEach(sheet.sources.sorted { $0.n < $1.n }.prefix(8)) { src in
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Text("\(src.n)").font(PN.sys(10, .bold).monospacedDigit()).foregroundStyle(PN.C.answer).frame(width: 14, alignment: .trailing)
                            VStack(alignment: .leading, spacing: 0) {
                                Text(src.title).font(PN.Font.caption.weight(.medium)).foregroundStyle(PN.C.text).lineLimit(1).truncationMode(.tail)
                                let a = SheetLabels.access(src)
                                Text(src.access == .ok ? SheetLabels.used(src.used) : a.text).font(PN.Font.caption).lineLimit(1)
                                    .foregroundStyle(src.access == .ok ? (src.used == .skipped || src.used == .truncated ? PN.C.pending : PN.C.text3) : a.color)
                            }
                        }
                    }
                }
            }
        }
    }

    private var blocks: [SheetBlock] {
        sheet.shownBlocks.filter { $0.type != .myFocus || myFocusShown }
    }

    private func legend(_ st: FactStatus) -> (text: String, icon: String, color: Color) {
        switch st {      // the same words and icons as the fact chips (SheetLabels.status)
        case .notFound: return (L("sheet.ui.status.notFound"), "questionmark.circle", PN.C.pending)
        case .needsCheck: return (L("sheet.ui.status.check"), "exclamationmark.circle", PN.C.pending)
        case .conflict: return (L("sheet.ui.status.conflict"), "arrow.left.arrow.right.circle", PN.C.pending)
        case .stale: return (L("sheet.ui.status.old"), "clock.arrow.circlepath", PN.C.onMe)
        case .edited: return (L("sheet.ui.status.edited"), "pencil.circle", PN.C.docs)
        default: return (L("sheet.ui.status.found"), "checkmark.circle", PN.C.turn)
        }
    }
}

/// One block: title, the method in the qualification header, the block menu, its facts.
/// PB-270: Equatable on values only. `doc` is not observed (it carries the actions), so a sheet change redraws a card
/// only when its block, its Undo, its facts' context or the call's method state changed.
struct SheetBlockCard: View, Equatable {
    let doc: SheetDoc
    let block: SheetBlock
    let undo: SheetEdit.DeletedFact?             // PB-100: the Undo of a fact of this block, else nil
    let ctx: [String: SheetFactContext]
    var onRefresh: () -> Void
    var onMethod: ((String) -> Void)? = nil      // PB-111: the call's method follows a pick in the header
    var call: StartCallModel? = nil              // PB-111: to show (and refresh) a block built with another method
    private let callMethod: String?              // PB-111: the call's method (nil with Sales off or no call known)
    private let pickable: Bool                   // PB-111: no pick in the header while the call runs with Sales on
    private let callLive: Bool?
    @ObservedObject var lib = SheetLibrary.shared
    @ObservedObject var methods = SalesMethods.shared     // PB-270: the method names arrive later; the card is not redrawn by doc
    @State private var confirmDelete = false

    init(doc: SheetDoc, block: SheetBlock, sheet: MeetingSheet?, undo: SheetEdit.DeletedFact?, onRefresh: @escaping () -> Void,
         onMethod: ((String) -> Void)? = nil, call: StartCallModel? = nil) {
        self.doc = doc
        self.block = block
        self.undo = undo?.blockID == block.id ? undo : nil
        self.ctx = SheetFactContext.of(sheet, block: block)
        self.onRefresh = onRefresh
        self.onMethod = onMethod
        self.call = call
        self.callMethod = call.flatMap { SalesMethod.forCall(enabled: $0.salesActive, chosen: $0.salesMethod) }
        self.pickable = call.map { SalesMethod.headerPickable(salesOn: $0.salesActive, live: $0.isLiveCall) } ?? true
        self.callLive = call?.isLiveCall
    }

    nonisolated static func == (a: SheetBlockCard, b: SheetBlockCard) -> Bool {
        a.doc === b.doc && a.block == b.block && a.undo == b.undo && a.ctx == b.ctx && a.call === b.call
            && a.callMethod == b.callMethod && a.pickable == b.pickable && a.callLive == b.callLive
    }
    @State private var adding = false
    @State private var newText = ""

    var body: some View {
        PageCard(spacing: 4) {
            PageLabel(text: block.title) {
                HStack(spacing: 8) {
                    if block.type == .qualification {
                        // PB-111 (SX4): with the call known, a pick changes the sheet and the call's method (Sales
                        // on), so prep, tips and summary agree; without it (an old version) the method is only shown
                        if let onMethod, pickable {
                            AppMenu(L("sheet.ui.method", ["m": SalesMethods.shared.label(block.method ?? SalesMethod.defaultKey)])) {   // S1: names, not keys
                                ForEach(lib.methods, id: \.self) { m in
                                    Button(SalesMethods.shared.label(m)) { doc.change { SheetEdit.setMethod(&$0, blockID: block.id, method: m) }; onMethod(m) }
                                }
                            }
                            .onAppear { SalesMethods.shared.load() }
                            .menuStyle(.borderlessButton).fixedSize().font(PN.Font.caption)
                            .help(L("sheet.ui.method.help"))
                        } else {
                            Text(L("sheet.ui.method", ["m": SalesMethods.shared.label(block.method ?? SalesMethod.defaultKey)]))
                                .onAppear { SalesMethods.shared.load() }
                                .fixedSize().font(PN.Font.caption).foregroundStyle(PN.C.text2)
                                .help(onMethod != nil ? L("sheet.ui.method.live") : "")
                        }
                    }
                    if block.editedByUser { Label(L("sheet.ui.status.edited"), systemImage: "pencil").font(PN.Font.caption).foregroundStyle(PN.C.docs) }
                    menu
                }
            }
            .padding(.bottom, 4)
            if block.type == .qualification, let c = SalesMethod.staleBlock(call: callMethod, block: block.method) {
                // PB-111: the sheet was prepared with another method than the call's (changed in Get ready later)
                HStack(spacing: 8) {
                    Label(L("sheet.ui.method.stale", ["a": SalesMethods.shared.label(block.method ?? SalesMethod.defaultKey),
                                                      "b": SalesMethods.shared.label(c)]), systemImage: "exclamationmark.triangle")
                        .font(PN.Font.caption).foregroundStyle(PN.C.pending).fixedSize(horizontal: false, vertical: true)
                    if callLive == false {     // during the call: Prepare again in the call window
                        Button(L("sheet.ui.refresh")) { SheetActions.refresh(doc: doc, blocks: [block.id], call: call); onRefresh() }
                            .buttonStyle(.pnSecondary)
                    }
                }
                .padding(.bottom, 4)
            }
            if block.type == .verbatim {
                SheetVerbatimBody(block: block)       // PB-102: the copy as it is, or why it failed
            } else if block.facts.isEmpty {
                Label(L("sheet.ui.block.empty"), systemImage: "questionmark.circle").font(PN.Font.caption).foregroundStyle(PN.C.pending)
            }
            // 0.10.0 (Meeting Sheet, round 2): a value replaced by a newer one shows as "was X" under the newer fact
            ForEach(shownFacts) { f in SheetFactRow(doc: doc, fact: f, ctx: ctx[f.id] ?? .empty).equatable() }
            if let u = undo { SheetUndoRow(doc: doc, undo: u) }   // PB-100
            if adding {
                HStack(spacing: 8) {
                    TextField(L("sheet.ui.fact.addPh"), text: $newText).textFieldStyle(.roundedBorder).onSubmit(add)
                    Button(L("common.save"), action: add).buttonStyle(.pnSecondary)
                    Button(L("common.cancel")) { adding = false; newText = "" }.buttonStyle(.pnTertiary)
                }
                .padding(.top, 6)
            }
        }
        .confirmationDialog(L("sheet.ui.block.deleteQ", ["title": block.title]), isPresented: $confirmDelete) {
            Button(L("sheet.ui.block.delete"), role: .destructive) { doc.change { SheetEdit.block(&$0, id: block.id, .delete) } }
            Button(L("common.cancel"), role: .cancel) {}
        }
    }

    /// 0.10.0 (Meeting Sheet, smoke): one row per conflict (the mockup S6: both values and Use A / Use B in one box);
    /// the other side of the pair is not shown a second time with the same box. Replaced facts show as "was X".
    private var shownFacts: [SheetFact] {
        var partners = Set<String>()
        return block.facts.filter { f in
            guard f.supersededBy == nil else { return false }
            if f.status == .conflict {
                if partners.contains(f.id) { return false }
                partners.formUnion(f.conflictWith ?? [])
            }
            return true
        }
    }

    private func add() {
        let t = newText
        doc.change { SheetEdit.addFact(&$0, blockType: block.type, text: t, now: SheetCLI.now()) != nil }
        newText = ""; adding = false
    }

    private var menu: some View {
        AppMenu(name: L("sheet.ui.block.menu")) {
            if block.type != .verbatim {   // PB-102: a copy is never edited here; Refresh of the sheet reads it again
                Button(L("sheet.ui.fact.add")) { adding = true }
                Button(L("sheet.ui.block.regenerate")) { SheetActions.refresh(doc: doc, blocks: [block.id]); onRefresh() }
            }
            Button(L("sheet.ui.block.hide")) { doc.change { SheetEdit.block(&$0, id: block.id, .hide) } }
            Button(L("sheet.ui.block.up")) { doc.change { SheetEdit.block(&$0, id: block.id, .moveUp) } }
            Button(L("sheet.ui.block.down")) { doc.change { SheetEdit.block(&$0, id: block.id, .moveDown) } }
            Divider()
            Button(L("sheet.ui.block.delete"), role: .destructive) { confirmDelete = true }
        } label: { Image(systemName: "ellipsis") }
            .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize().accessibilityLabel(L("sheet.ui.block.menu"))
    }
}

/// PB-102: a Verbatim block on the sheet page: where it is copied from and the text as Markdown (headings, lists and
/// emphasis kept, every word as in the source), or, when the copy check failed, the reason and no text.
struct SheetVerbatimBody: View {
    let block: SheetBlock

    var body: some View {
        let v = block.verbatim
        VStack(alignment: .leading, spacing: 6) {
            Text(SheetVerbatimText.from(v)).font(PN.Font.caption).foregroundStyle(PN.C.text3).lineLimit(1).truncationMode(.middle)
            if let v, v.ok {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(Array(SheetVerbatimText.lines(v.text ?? "").enumerated()), id: \.offset) { _, l in
                        Text(l.text).font(l.heading > 0 ? PN.Font.body.weight(.semibold) : PN.Font.body)
                            .foregroundStyle(PN.C.text).padding(.leading, CGFloat(l.indent) * 14)
                            .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                    }
                }
            } else {
                Label(L("sheet.ui.verbatim.failed", ["why": v?.error ?? ""]), systemImage: "exclamationmark.triangle")
                    .font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.pending).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

/// PB-102: the Verbatim text as lines for SwiftUI: Markdown inline marks (bold, italic, code) rendered, a heading line
/// bold, list items indented by their depth. The words are never changed.
enum SheetVerbatimText {
    struct Line { var text: AttributedString; var heading: Int; var indent: Int }

    static func from(_ v: SheetVerbatim?) -> String {
        let src: String
        if v?.source?.kind == "text" { src = L("sheet.ui.verbatim.pasted") }
        else { src = ((v?.source?.path ?? "") as NSString).lastPathComponent }
        let sec = (v?.sections ?? "").isEmpty ? "" : " · " + L("sheet.ui.verbatim.sectionsShort", ["s": v?.sections ?? ""])
        return L("sheet.ui.verbatim.from", ["src": src]) + sec
    }

    static func lines(_ text: String) -> [Line] {
        var out: [Line] = []
        var fence = false
        for raw in text.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n") {
            let t = raw.trimmingCharacters(in: .whitespaces)
            if t.hasPrefix("```") || t.hasPrefix("~~~") { fence.toggle(); continue }
            if fence { out.append(Line(text: AttributedString(raw), heading: 0, indent: 1)); continue }
            if t.isEmpty { continue }
            var heading = 0
            var body = raw
            if let r = t.range(of: "^#{1,6}[ \\t]+", options: .regularExpression) {
                heading = t[r].filter { $0 == "#" }.count
                body = String(t[r.upperBound...])
            }
            let indent = heading > 0 ? 0 : (raw.prefix { $0 == " " }.count / 2) + (t.range(of: "^([-*+]|\\d{1,9}[.)])[ \\t]", options: .regularExpression) != nil ? 1 : 0)
            if heading == 0, t.range(of: "^([-*+])[ \\t]", options: .regularExpression) != nil { body = "• " + String(t.dropFirst(2)) }
            else if heading == 0 { body = t }
            let a = (try? AttributedString(markdown: body, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))) ?? AttributedString(body)
            out.append(Line(text: a, heading: heading, indent: indent))
        }
        return out
    }
}

/// PB-100: the line left where a fact was deleted: its text and Undo (gone after 10 seconds or the next change).
struct SheetUndoRow: View {
    let doc: SheetDoc                  // PB-270: actions only, not observed
    let undo: SheetEdit.DeletedFact

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: "trash").foregroundStyle(PN.C.text3)
            Text(L("sheet.ui.fact.deleted", ["v": undo.fact.label.map { $0 + ": " + undo.fact.text } ?? undo.fact.text]))
                .font(PN.Font.caption).foregroundStyle(PN.C.text3).lineLimit(1).truncationMode(.tail)
            Spacer(minLength: 4)
            Button(L("sheet.ui.fact.undo")) { doc.undoDelete() }.buttonStyle(.pnTertiary)
        }
        .padding(.vertical, 4)
    }
}

/// One fact: label, text, source numbers, status chip, diff mark, inline edit, delete with Undo, the conflict choice.
/// PB-270: Equatable on the fact and its context; `doc` carries the actions and is not observed.
struct SheetFactRow: View, Equatable {
    let doc: SheetDoc
    let fact: SheetFact
    let ctx: SheetFactContext
    @State private var editing = false
    @State private var text = ""

    nonisolated static func == (a: SheetFactRow, b: SheetFactRow) -> Bool { a.doc === b.doc && a.fact == b.fact && a.ctx == b.ctx }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if editing { editor } else { line }
            if fact.status == .conflict, !(fact.conflictWith ?? []).isEmpty { conflict }
            if let old = ctx.was {
                Text(L("sheet.ui.fact.was", ["v": old.text]) + (ctx.wasSourceTitle.map { " · " + $0 } ?? ""))
                    .font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.vertical, 4)
        .padding(.horizontal, fact.diff == nil ? 0 : 6)
        .background(diffColor.map { RoundedRectangle(cornerRadius: PN.r(6)).fill($0.opacity(0.08)) })
    }

    private var diffColor: Color? {
        switch fact.diff {
        case .some(.new): return PN.C.turn
        case .some(.changed): return PN.C.accent
        case .some(.gone): return PN.C.text3
        default: return nil
        }
    }

    private var line: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            if let d = fact.diff {
                Text(L("sheet.ui.diff." + d.rawValue)).font(PN.sys(10, .bold)).foregroundStyle(diffColor ?? PN.C.text3)
                    .padding(.horizontal, 4).background(Capsule().stroke(diffColor ?? PN.C.text3))
            }
            // 0.10.0 (Meeting Sheet, polish): "Budget:" + the Not found chip, without the "Not found" text repeated.
            (Text(fact.label.map { fact.shownText.isEmpty ? $0 + ":" : $0 + ": " } ?? "").fontWeight(.semibold) + Text(fact.shownText))
                .font(PN.Font.body).foregroundStyle(fact.diff == .gone ? PN.C.text3 : PN.C.text)
                .strikethrough(fact.diff == .gone)
                .fixedSize(horizontal: false, vertical: true)
                .onTapGesture(count: 2) { start() }
            ForEach(ctx.sources) { src in SheetSourceNumber(source: src, fact: fact) }
            if let st = SheetLabels.status(fact) {
                Label(st.text, systemImage: st.icon).font(PN.Font.caption.weight(.semibold)).foregroundStyle(st.color).fixedSize()
            }
            Spacer(minLength: 4)
            Button { start() } label: { Image(systemName: "pencil").foregroundStyle(PN.C.text3) }
                .buttonStyle(.plain).help(L("sheet.ui.fact.edit")).accessibilityLabel(L("sheet.ui.fact.edit"))
            // PB-100: delete next to edit, with Undo instead of a confirm dialog
            Button { doc.delete(factID: fact.id) } label: { Image(systemName: "trash").foregroundStyle(PN.C.text3) }
                .buttonStyle(.plain).help(L("sheet.ui.fact.delete")).accessibilityLabel(L("sheet.ui.fact.delete"))
        }
    }

    private func start() { text = fact.text; editing = true }

    private var editor: some View {
        VStack(alignment: .leading, spacing: 6) {
            TextField("", text: $text, axis: .vertical).textFieldStyle(.roundedBorder).lineLimit(1...6).onSubmit(save)
            HStack(spacing: 8) {
                Button(L("common.save"), action: save).buttonStyle(.pnSecondary).keyboardShortcut(.defaultAction)
                Button(L("common.cancel")) { editing = false }.buttonStyle(.pnTertiary).keyboardShortcut(.cancelAction)
                Text(L("sheet.ui.fact.editNote")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
        }
    }

    private func save() {
        let t = text, id = fact.id
        doc.change { SheetEdit.editFact(&$0, factID: id, text: t, now: SheetCLI.now()) }
        editing = false
    }

    /// Both values side by side with the source of each: Use A / Use B / Keep both, ask on the call.
    @ViewBuilder private var conflict: some View {
        if ctx.hasSheet {
            let others = ctx.partners
            VStack(alignment: .leading, spacing: 6) {
                ForEach([fact] + others) { f in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(f.text).font(PN.Font.body.weight(.semibold))
                        Text(f.sourceIds.compactMap { ctx.titles[$0] }.joined(separator: ", ") + (f.checkedAt.map { " · " + SheetLabels.date($0) } ?? ""))
                            .font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    }
                }
                HStack(spacing: 8) {
                    ForEach([fact] + others) { f in
                        Button(L("sheet.ui.conflict.use", ["v": String(f.text.prefix(24))])) {
                            doc.change { SheetEdit.settle(&$0, factID: fact.id, .use(f.id), now: SheetCLI.now()) }
                        }.buttonStyle(.pnSecondary)
                    }
                    Button(L("sheet.ui.conflict.keepBoth")) {
                        let q = L("sheet.ui.conflict.question", ["a": fact.text, "b": others.map(\.text).joined(separator: " / ")])
                        doc.change { SheetEdit.settle(&$0, factID: fact.id, .keepBoth, now: SheetCLI.now(), question: q) }
                    }.buttonStyle(.pnTertiary)
                }
            }
            .padding(10)
            .background(RoundedRectangle(cornerRadius: PN.r(8)).fill(PN.C.pendingFill.opacity(0.08)))
        }
    }
}

/// The source number next to a fact: hover shows the quote, where and when; a click opens the source.
struct SheetSourceNumber: View {
    let source: SheetSource
    let fact: SheetFact
    var body: some View {
        Button { SheetOpen.source(source, locator: fact.locator) } label: {
            Text("\(source.n)").font(PN.sys(10, .bold).monospacedDigit()).foregroundStyle(PN.C.answer)
                .frame(minWidth: 16, minHeight: 16).background(Circle().fill(PN.C.accent.opacity(0.13)))
        }
        .buttonStyle(.plain)
        .help(tooltip)
        .accessibilityLabel(L("sheet.ui.source.n", ["n": "\(source.n)", "title": source.title]))
    }

    private var tooltip: String {
        var t = "\(source.n) · " + (fact.locator?.url ?? source.uri ?? source.title)
        if let q = fact.locator?.quote, !q.isEmpty { t += "\n\"" + q + "\"" }
        var whereParts: [String] = []
        if let p = fact.locator?.page { whereParts.append(L("sheet.ui.loc.page", ["n": "\(p)"])) }
        if let l = fact.locator?.line { whereParts.append(L("sheet.ui.loc.line", ["n": "\(l)"])) }
        if let sl = fact.locator?.slide { whereParts.append(L("sheet.ui.loc.slide", ["n": "\(sl)"])) }
        if let c = fact.locator?.cell { whereParts.append(L("sheet.ui.loc.cell", ["c": c])) }
        let checked = fact.checkedAt.map { L("sheet.ui.loc.checked", ["at": SheetLabels.date($0)]) }
        t += "\n" + ([checked].compactMap { $0 } + whereParts).joined(separator: " · ")
        return t + "\n" + L("sheet.ui.loc.click")
    }
}

// MARK: - Readiness (S7)

struct SheetReadinessTab: View {
    @ObservedObject var doc: SheetDoc
    var onAddSource: () -> Void
    var onStart: () -> Void
    @ObservedObject var lib = SheetLibrary.shared
    @State private var ownerFor: String?
    @State private var owner = ""

    var body: some View {
        if let s = doc.sheet {
            let b = s.readinessBadge
            let gaps = s.readiness?.gaps ?? []
            VStack(alignment: .leading, spacing: 16) {
                PageCard(spacing: 8) {
                    HStack(spacing: 10) {
                        Image(systemName: b.symbol).font(PN.sys(22)).foregroundStyle(SheetLabels.readiness(b).color)
                        Text(SheetLabels.readiness(b).text).font(PN.sys(22, .bold)).foregroundStyle(SheetLabels.readiness(b).color)
                        if doc.checking { PNSpinner(size: 16) }
                        Spacer()
                        Button(L("home.startCall"), action: onStart).buttonStyle(.pnPrimary)
                    }
                    Text(summary(b)).font(PN.Font.body).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                    Text(L("sheet.ui.ready.rules", ["preset": lib.preset(s.preset)?.name ?? s.preset])).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                }
                if let u = doc.undo { PageCard(spacing: 4) { SheetUndoRow(doc: doc, undo: u) } }   // PB-100: a conflict fact deleted here
                if !gaps.isEmpty {
                    PageCard(spacing: 4) {
                        PageLabel(text: L("sheet.ui.ready.gaps"))
                        ForEach(gaps) { g in gapRow(s, g) }
                    }
                }
                PageCard(spacing: 2) {
                    PageLabel(text: L("sheet.ui.ready.checks")).padding(.bottom, 4)
                    ForEach(Array((s.readiness?.checks ?? []).enumerated()), id: \.offset) { _, c in
                        HStack(spacing: 8) {
                            // 0.25 (QA): a skipped check (its block is not in the sheet) is not a passed one
                            let off = c.dropped == true || c.skipped == true
                            Image(systemName: off ? "minus.circle" : c.ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                                .foregroundStyle(off ? PN.C.text3 : c.ok ? PN.C.turn : PN.C.pending)
                            Text(ruleText(c.rule)).font(PN.Font.body).foregroundStyle(off ? PN.C.text3 : PN.C.text)
                            Spacer()
                            Text(c.dropped == true ? L("sheet.ui.check.dropped") : c.skipped == true ? (c.reason == "block_hidden" ? L("sheet.ui.check.skippedHidden") : L("sheet.ui.check.skipped")) : c.ok ? L("sheet.ui.check.ok") : L("sheet.ui.check.gap"))
                                .font(PN.Font.caption).foregroundStyle(PN.C.text3)
                        }
                        .padding(.vertical, 3)
                    }
                    if (s.readiness?.checks ?? []).isEmpty { Text(L("sheet.ui.ready.noChecks")).font(PN.Font.body).foregroundStyle(PN.C.text3) }
                }
            }
        }
    }

    private func summary(_ b: ReadinessBadge) -> String {
        switch b.state {
        case .some(.ready): return L("sheet.ui.ready.readyBody")
        case .some(.almost): return L("sheet.ui.ready.almostBody", ["n": "\(b.gaps)"])
        case .some(.notReady): return L("sheet.ui.ready.notReadyBody", ["n": "\(b.gaps)", "k": "\(b.blockers)"])
        default: return L("sheet.ui.ready.unknownBody")
        }
    }

    private func ruleText(_ rule: String) -> String {
        let k = "sheet.ui.rule." + rule
        let t = L(k)
        return t == k ? (lib.ruleGaps[rule] ?? rule.replacingOccurrences(of: "_", with: " ")) : t
    }

    private func gapRow(_ s: MeetingSheet, _ g: SheetGap) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: g.severity == .blocker ? "xmark.octagon.fill" : "exclamationmark.triangle.fill").foregroundStyle(PN.C.pending)
                Text(g.text).font(PN.Font.body.weight(.semibold)).foregroundStyle(PN.C.text).fixedSize(horizontal: false, vertical: true)
                if g.severity == .blocker { Text(L("sheet.ui.gap.blocker")).font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.pending) }
            }
            if g.rule == "no_open_conflicts", let fid = g.fact, let f = s.fact(id: fid) {
                SheetFactRow(doc: doc, fact: f, ctx: .of(s, f)).equatable().padding(.leading, 24)
            }
            HStack(spacing: 8) {
                actionButton(g, g.action, primary: true)
                ForEach(extraActions(g), id: \.rawValue) { a in actionButton(g, a, primary: false) }
                if g.action != .dropCheck { actionButton(g, .dropCheck, primary: false) }
            }
            .padding(.leading, 24)
            if ownerFor == g.id {
                HStack(spacing: 8) {
                    TextField(L("sheet.ui.gap.ownerPh"), text: $owner).textFieldStyle(.roundedBorder).frame(maxWidth: 240)
                    Button(L("common.save")) {
                        let o = owner, fid = g.fact ?? ""
                        doc.change { SheetEdit.setOwner(&$0, factID: fid, owner: o) }
                        ownerFor = nil; owner = ""
                    }.buttonStyle(.pnSecondary)
                }
                .padding(.leading, 24)
            }
        }
        .padding(.vertical, 6)
    }

    private func extraActions(_ g: SheetGap) -> [GapAction] {
        var a: [GapAction] = []
        if g.action != .addQuestion { a.append(.addQuestion) }
        if g.action != .findAgain { a.append(.findAgain) }
        if g.action != .markChecked && g.fact != nil { a.append(.markChecked) }
        if g.action != .addSource { a.append(.addSource) }
        return Array(a.prefix(2))
    }

    @ViewBuilder private func actionButton(_ g: SheetGap, _ a: GapAction, primary: Bool) -> some View {
        let title = L("sheet.ui.gap." + a.rawValue)
        let run: () -> Void = {
            switch a {
            case .addQuestion, .markChecked, .dropCheck:
                doc.change { SheetEdit.closeGap(&$0, gapID: g.id, action: a, now: SheetCLI.now(), question: a == .addQuestion ? L("sheet.ui.gap.question", ["gap": g.text]) : nil) }
            case .findAgain: SheetActions.refresh(doc: doc, blocks: g.block.map { [$0] } ?? [], findAgain: g.id)
            case .assignOwner: ownerFor = g.id
            case .addSource: onAddSource()
            default: break
            }
        }
        if primary { Button(title, action: run).buttonStyle(.pnSecondary) } else { Button(title, action: run).buttonStyle(.pnTertiary) }
    }
}

// MARK: - Sources report and versions

struct SheetSourcesTab: View {
    @ObservedObject var doc: SheetDoc
    var onAddSource: () -> Void
    var root: String? = nil               // 0.10.0 (Meeting Sheet, polish): the project folder, for the Confirm in Google copy

    var body: some View {
        if let s = doc.sheet {
            PageCard(spacing: 0) {
                PageLabel(text: L("sheet.ui.sources.report")) {
                    Button(L("sheet.ui.sources.add"), action: onAddSource).buttonStyle(.pnTertiary)
                }
                .padding(.bottom, 8)
                if let r = s.sizeReport, let t = r.totalTokens {
                    Text(L("sheet.ui.sources.total", ["t": SheetLabels.tokens(t), "w": SheetLabels.tokens(r.window), "route": r.route.map { AIRoute.name($0) } ?? "-"]))
                        .font(PN.Font.caption).foregroundStyle(PN.C.text3).padding(.bottom, 8)
                }
                // PB-53 G3 (S3, spec 9.1): the block's rows are one parent row with its items under it, not in the list
                let rows = EvidenceSourcesText.rows(s.sources, on: EvidenceService.shared.on)
                ForEach(Array(rows.plain.enumerated()), id: \.element.id) { i, src in
                    if i > 0 { Divider() }
                    SheetSourceReportRow(source: src, onFix: { fix(src, $0) }).padding(.vertical, 8)
                }
                if let parent = rows.parent {
                    Divider()
                    SheetEvidenceReportRow(parent: parent, children: rows.children, root: root, base: doc.base).padding(.vertical, 8)
                }
                if !doc.note.isEmpty { Text(doc.note).font(PN.Font.caption).foregroundStyle(PN.C.pending).padding(.top, 6) }
                if s.sources.isEmpty { Text(L("sheet.ui.sources.none")).font(PN.Font.body).foregroundStyle(PN.C.text3) }
            }
        }
    }

    /// 0.10.0 (Meeting Sheet, polish): the fix actions are real buttons, wired to the same actions as Expert step 3.
    private func fix(_ src: SheetSource, _ f: FixAction) {
        switch f {
        case .connectGoogle: SettingsWindow.show(tab: "google")          // Settings > Integrations > Google
        case .connectNotion: SettingsWindow.show(tab: "notion")          // Settings > Integrations > Notion
        case .confirmGoogle:
            GooglePicker.confirm(url: src.uri ?? "", root: root) { o in
                switch o {
                case .copied: doc.note = L("sheet.ui.sources.confirmed")
                case .note(let m): doc.note = m
                case .cancelled: break
                }
            }
        case .openInBrowser:
            if let u = src.uri, let url = URL(string: u), url.scheme != nil { NSWorkspace.shared.open(url) } else { SheetOpen.source(src) }
        default: onAddSource()                                           // paste the text, save as PDF, fill in, retry: Expert step 3
        }
    }
}

struct SheetSourceReportRow: View {
    let source: SheetSource
    var onFix: (FixAction) -> Void = { _ in }
    var body: some View {
        let a = SheetLabels.access(source)
        HStack(alignment: .top, spacing: 10) {
            Text("\(source.n)").font(PN.sys(11, .bold).monospacedDigit()).foregroundStyle(PN.C.answer)
                .frame(width: 20, height: 20).background(Circle().fill(PN.C.accent.opacity(0.13)))
            Image(systemName: SheetLabels.icon(source.type)).foregroundStyle(PN.C.text3).frame(width: 18)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Button { SheetOpen.source(source) } label: { Text(source.title).font(PN.Font.body.weight(.medium)).foregroundStyle(PN.C.text) }.buttonStyle(.plain)
                    if source.deck != nil { PagePill(text: L("sheet.ui.deck"), color: PN.C.docs) }
                    if source.auto == true { PagePill(text: L("sheet.ui.src.auto"), color: PN.C.text3) }
                }
                Text([SheetLabels.kind(source.type), SheetLabels.tokens(source.sizeTokens), source.pass.map { L("sheet.ui.pass", ["n": "\($0)"]) }].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "))
                    .font(PN.Font.caption).foregroundStyle(PN.C.text3)
                // PB-116: a cut file says how much was read, a file not read says why, in the PM's language
                if let rd = source.read, rd.worthSaying, let line = SheetLabels.read(rd) { Text(line).font(PN.Font.caption).foregroundStyle(PN.C.pending).fixedSize(horizontal: false, vertical: true) }
                else if let r = source.reason ?? source.accessReason { Text(r).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true) }
                // 0.10.0 (Meeting Sheet, fix 2026-11-12): a source Pacenote added says why (Tracker, earlier calls, digest)
                else if let w = source.why, !w.isEmpty { Text(w.joined(separator: " · ")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true) }
            }
            Spacer(minLength: 8)
            VStack(alignment: .trailing, spacing: 2) {
                // 0.10.0 (Meeting Sheet, smoke): a cut source is a warning (orange, scissors), not a green "read"
                Label(source.access == .ok ? SheetLabels.used(source.used) : a.text, systemImage: source.access == .ok ? (source.used == .skipped || source.used == .notUsed ? "minus.circle" : source.used == .truncated ? "scissors" : "checkmark.circle.fill") : a.icon)
                    .font(PN.Font.caption.weight(.semibold)).foregroundStyle(source.access == .ok ? (source.used == .skipped || source.used == .truncated ? PN.C.pending : PN.C.turn) : a.color)
                // 0.10.0 (Meeting Sheet, polish): a button, not text
                if let f = source.fixAction { Button(SheetLabels.fix(f)) { onFix(f) }.buttonStyle(.pnSecondary).controlSize(.small).fixedSize().padding(.top, 4) }
            }
        }
    }
}

/// PB-53 G3 (S3, spec 9.1): "Related evidence (project memory)" after the build: the readiness line, the count, and
/// when they apply "left out", "changed" and "removed" (from the snapshot, loaded with every pending hide applied);
/// the items collapsed under it with their reason, title and date. Opening an item shows its quote, read from the
/// snapshot in Application Support, never from the sheet. Text only; Design shapes it later.
struct SheetEvidenceReportRow: View {
    let parent: SheetSource
    let children: [SheetSource]
    var root: String?
    var base: String
    @State private var snap: EvidenceSnapshot?
    @State private var loaded = false
    @State private var open = false
    @State private var quoteOf: String?

    var body: some View {
        let lines = EvidenceSourcesText.parent(snap: loaded ? snap : nil, parent: parent, children: children, locale: L10n.lang)
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: SheetLabels.icon(parent.type)).foregroundStyle(PN.C.text3).frame(width: 18)
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 6) {
                        Text(L("ev.src.title")).font(PN.Font.body.weight(.medium)).foregroundStyle(PN.C.text)
                        PagePill(text: L("sheet.ui.src.auto"), color: PN.C.text3)
                    }
                    if loaded {
                        ForEach(Array(lines.enumerated()), id: \.offset) { _, l in
                            Text(L(l.key, l.vars)).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                Spacer(minLength: 8)
                if !children.isEmpty {
                    Button(L(open ? "ev.wiz.hide" : "ev.wiz.show")) { open.toggle() }.buttonStyle(.pnTertiary)
                }
            }
            if open {
                ForEach(children, id: \.id) { c in child(c) }
            }
        }
        .onAppear(perform: load)
    }

    private func load() {
        guard !loaded, let r = root, !r.isEmpty else { loaded = true; return }
        EvidenceService.shared.snapshot(root: r, base: base) { s in snap = s; loaded = true }
    }

    @ViewBuilder private func child(_ c: SheetSource) -> some View {
        let quotes = EvidenceSnapshot.quotes(for: c, in: snap)
        VStack(alignment: .leading, spacing: 2) {
            Button { quoteOf = quoteOf == c.id ? nil : c.id } label: {
                Text(c.reason ?? "").font(PN.Font.caption).foregroundStyle(PN.C.text).multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
            }.buttonStyle(.plain).disabled(quotes.isEmpty)
            Text(["[\(c.n)]", c.title, c.used == .skipped ? SheetLabels.used(c.used) : nil].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "))
                .font(PN.Font.caption).foregroundStyle(PN.C.text3)
            if quoteOf == c.id {
                ForEach(Array(quotes.enumerated()), id: \.offset) { _, q in
                    Text("\"\(q.quote)\"").font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                    Text([q.uri, q.lines.isEmpty ? nil : L("ev.src.lines", ["n": q.lines])].compactMap { $0 }.joined(separator: ", "))
                        .font(PN.Font.caption).foregroundStyle(PN.C.text3)
                }
            }
        }
        .padding(.leading, 28)
        .padding(.vertical, 4)
    }
}

struct SheetVersionsTab: View {
    @ObservedObject var doc: SheetDoc
    var initialOpen: Int? = nil           // "Compare with version N" from the Refresh banner
    @State private var open: Int?
    @State private var note = ""

    var body: some View {
        if let s = doc.sheet {
            let files = doc.versions
            VStack(alignment: .leading, spacing: 16) {
                PageCard(spacing: 0) {
                    PageLabel(text: L("sheet.ui.versions")).padding(.bottom, 8)
                    // 0.10.0 (Meeting Sheet, smoke): the current version shows when it was refreshed, not the first build
                    row(n: (s.versions?.map(\.n).max() ?? 1), at: s.refreshedAt ?? s.builtAt, route: s.route, note: L("sheet.ui.versions.current"), current: true)
                    ForEach(files, id: \.n) { v in
                        Divider()
                        let meta = s.versions?.first { $0.n == v.n }
                        row(n: v.n, at: meta?.builtAt, route: meta?.route, note: meta?.note, current: false)
                    }
                    if files.isEmpty { Text(L("sheet.ui.versions.one")).font(PN.Font.caption).foregroundStyle(PN.C.text3).padding(.top, 6) }
                    if !note.isEmpty { Text(note).font(PN.Font.caption).foregroundStyle(PN.C.pending).padding(.top, 6) }
                }
                if let n = open, let f = files.first(where: { $0.n == n }) {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            Text(L("sheet.ui.versions.viewing", ["n": "\(n)"])).pnSection()
                            Spacer()
                            Button(L("common.close")) { open = nil }.buttonStyle(.pnTertiary)
                        }
                        MeetingSheetTab(doc: SheetDoc(path: f.path), onRefresh: {}, onEditBlocks: {}).disabled(true)
                    }
                }
            }
            .onAppear { if open == nil { open = initialOpen } }
        }
    }

    func show(_ n: Int) { open = n }

    private func row(n: Int, at: String?, route: String?, note: String?, current: Bool) -> some View {
        HStack(spacing: 10) {
            Text(L("sheet.ui.head.version", ["n": "\(n)"])).font(PN.Font.body.weight(.semibold))
            Text([at.map { SheetLabels.date($0) }, route.map { AIRoute.name($0) }, note].compactMap { $0 }.joined(separator: " · "))
                .font(PN.Font.caption).foregroundStyle(PN.C.text3)
            Spacer()
            if current { PagePill(text: L("sheet.ui.versions.live"), color: PN.C.turn) } else {
                Button(L("common.open")) { open = n }.buttonStyle(.pnTertiary)
                Button(L("sheet.ui.versions.use")) { use(n) }.buttonStyle(.pnSecondary)
            }
        }
        .padding(.vertical, 6)
    }

    /// Use this version for live: the current sheet is kept as the next version file, the chosen one becomes the
    /// sheet, the live files are derived from it again. Nothing is deleted.
    private func use(_ n: Int) {
        guard let f = doc.versions.first(where: { $0.n == n }), let cur = doc.sheet else { return }
        let docPath = doc.path
        let docBase = doc.base
        let curMaxVer = cur.versions?.map(\.n).max() ?? 0
        let verMax = doc.versions.map(\.n).max() ?? 0
        let keep = CallLayout.sidecar(docBase, ".sheet.v\(max(verMax + 1, curMaxVer + 1)).json")
        BackgroundIO.sheetQueue.async {
            guard (try? MeetingSheetIO.load(f.path)) != nil,
                  let curData = try? Data(contentsOf: URL(fileURLWithPath: docPath)),
                  let chosenData = try? Data(contentsOf: URL(fileURLWithPath: f.path)),
                  (try? curData.write(to: URL(fileURLWithPath: keep), options: .atomic)) != nil,
                  (try? chosenData.write(to: URL(fileURLWithPath: docPath), options: .atomic)) != nil else {
                DispatchQueue.main.async { MainActor.assumeIsolated { self.note = L("sheet.ui.err.save") } }
                return
            }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    SheetCache.shared.forget(docPath)
                    self.doc.reload()
                    SheetCLI.run("derive", args: ["--sheet", docPath]) { r in
                        self.note = SheetCLI.error(r).map { L("sheet.ui.versions.deriveFailed", ["e": $0]) } ?? L("sheet.ui.versions.used", ["n": "\(n)"])
                    }
                }
            }
        }
    }
}

// MARK: - Actions that start the sidecar

@MainActor
enum SheetActions {
    /// The request the sheet was built with (<base>.sheet.request.json), or a minimal one from the sheet.
    /// PB-164 (fix round 6): `saved` is the file's content, read off the main thread (`readSaved`).
    static func request(for doc: SheetDoc, saved: [String: Any]) -> [String: Any] {
        var r = saved
        r["sheet"] = doc.path
        r["out"] = doc.base
        r["app_root"] = SheetCLI.appRoot
        if r["route"] == nil { r["route"] = doc.sheet?.route ?? SheetRoutes.preferred }
        return r
    }

    /// The sheets whose saved request is being read for a Refresh (PB-164 fix round 6).
    static var reading: Set<String> = []

    /// Reads <base>.sheet.request.json; call on a background queue.
    nonisolated static func readSaved(base: String) -> [String: Any] {
        let p = CallLayout.sidecar(base, ".sheet.request.json")
        return ((try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: p)))) as? [String: Any]) ?? [:]
    }

    /// Refresh (all, or some blocks): a new version with the diff; edited facts stay. A call in Up next refreshes
    /// through SheetRunner (the same request, Google links, route rule as Prepare); anything else through the CLI.
    static func refresh(doc: SheetDoc, blocks: [String] = [], findAgain: String? = nil, call: StartCallModel? = nil) {
        let m = call ?? UpNext.shared.items.first { SheetFiles.path(for: $0) == doc.path }
        if let m, var pr = m.prepRequest() {
            pr.refreshBase = doc.base
            var o = SheetRunner.overrides[m.id] ?? [:]
            var opt = (o["options"] as? [String: Any]) ?? [:]
            opt["blocks"] = blocks.isEmpty ? nil : blocks
            opt["find_again"] = findAgain.map { [$0] }
            o["options"] = opt
            if o["route"] == nil, let r = doc.sheet?.route, SheetRoutes.ready(r) { o["route"] = r }
            SheetRunner.overrides[m.id] = o
            if let e = PrepRunner.shared.start(pr) { doc.note = e; return }
            SheetJobs.shared.follow(kind: "refresh", call: m)
            return
        }
        // PB-164 (fix round 6): the saved request is read off the main thread (a cloud folder can hold it for seconds);
        // a second click on the same sheet while it is read starts no second job
        let base = doc.base
        guard reading.insert(base).inserted else { return }
        BackgroundIO.sheetQueue.async {
            let saved = readSaved(base: base)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    reading.remove(base)
                    var r = request(for: doc, saved: saved)
                    var o = (r["options"] as? [String: Any]) ?? [:]
                    if !blocks.isEmpty { o["blocks"] = blocks }
                    if let g = findAgain { o["find_again"] = [g] }
                    r["options"] = o
                    SheetJobs.shared.start(kind: "refresh", request: r, call: call, title: doc.sheet?.title ?? "")
                }
            }
        }
    }
}


// 0.10.0 (owner, 11.12): the Meeting Sheet in a window of its own, opened from the call window ("..." > Open Meeting
// Sheet in a window). It follows the file, so a Refresh during the call shows here too.
@MainActor
enum SheetViewWindow {
    static var windows: [String: NSWindow] = [:]

    static func show(path: String, model m: StartCallModel) {
        guard SignInGate.pass("sheet view", again: { show(path: path, model: m) }) else { return }      // PB-443
        if let w = windows[path], w.isVisible { w.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true); return }
        AnalyticsTracker.shared.begin("sheet_open")      // S5: perf sheet_open, to the sheet on screen (SheetWindowBody)
        let doc = SheetDoc(path: path)
        let host = NSHostingController(rootView: Localized { SheetWindowBody(doc: doc, model: m) })
        let w = NSWindow(contentViewController: host)
        w.tabbingMode = .disallowed
        w.styleMask.insert(.resizable)
        w.title = L("sheet.ui.tab.sheet") + ": " + m.effectiveTitle
        w.setContentSize(NSSize(width: 900, height: 780))
        w.isReleasedWhenClosed = false
        windows[path] = w
        w.center(); w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
}

private struct SheetWindowBody: View {
    @ObservedObject var doc: SheetDoc
    let model: StartCallModel
    var body: some View {
        Group {
        ScrollView {
            MeetingSheetTab(doc: doc, onRefresh: {}, onEditBlocks: { SheetPrepWindow.show(model, mode: .expert, step: 2) },
                            onMethod: { model.adoptSheetMethod($0) }, call: model)     // PB-111: read only while live with Sales on
                .padding(20)
        }
        .background(PN.C.bg)
        .periodicTick("meeting_sheet", every: 5) { doc.syncIfChanged() }     // PB-346: an unchanged file costs one stat (reload() forced a read every 5 s)
    }
        .trackScreen("sheet_view")
        .onAppear { AnalyticsTracker.shared.end("sheet_open"); CallSyncService.requestPull() }      // PB-321: a Meeting Sheet opens
    }
}
