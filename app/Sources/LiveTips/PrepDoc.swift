import AppKit
import SwiftUI
import LiveTipsCore

/// 2026-10-28 (owner): read (and correct) a call's preparation before the call starts: the full
/// prep-....brief.md in a window, rendered; Edit shows the text, Save writes it back (the first version is kept as
/// .orig.md). During the call the tips window has the same thing as its Preparation pane.
@MainActor
final class PrepDocWindow {
    static var windows: [String: NSWindow] = [:]

    static func show(path: String, title: String) {
        guard SignInGate.pass("prep document", again: { show(path: path, title: title) }) else { return }      // PB-443
        if let w = windows[path] { w.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true); return }
        let w = NSWindow(contentViewController: NSHostingController(rootView: PrepDocView(path: path, title: title)))
        w.tabbingMode = .disallowed      // 0.8.7 (A1): never tabs
        w.title = L("prep.windowTitle", ["title": title])
        w.styleMask.insert(.resizable)
        w.setContentSize(NSSize(width: 640, height: 760))
        w.isReleasedWhenClosed = false
        windows[path] = w
        w.center(); w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    /// Cached main-thread-safe brief path lookup (zero FileManager calls).
    static func cachedPath(for m: StartCallModel) -> String? {
        if let b = m.prepBase, LiveStatusStore.shared.briefExists[b] == true {
            return CallLayout.sidecar(b, ".brief.md")
        }
        if let p = m.prep, p.matches, let root = m.root {
            return ((root as NSString).appendingPathComponent("live") as NSString).appendingPathComponent(p.file)
        }
        return nil
    }

    /// The brief of a planned or chosen call, if it has been written.
    static func path(for m: StartCallModel) -> String? {
        briefPath(prepBase: m.prepBase, chosenPath: m.chosenPrepPath, matchedFile: m.prep.flatMap { $0.matches ? $0.file : nil },
                  root: m.root)
    }

    /// The same lookup from plain values (review round 10: a call start runs it off the main thread).
    nonisolated static func briefPath(prepBase: String?, chosenPath: @autoclosure () -> String?, matchedFile: String?,
                                      root: String?) -> String? {
        let fm = FileManager.default
        if let b = prepBase, fm.fileExists(atPath: CallLayout.sidecar(b, ".brief.md")) { return CallLayout.sidecar(b, ".brief.md") }
        if let c = chosenPath(), fm.fileExists(atPath: c) { return c }
        if let f = matchedFile, let root = root {
            if let p = CallLayout.prepPath(live: (root as NSString).appendingPathComponent("live"), name: f) { return p }
        }
        return nil
    }
}

/// Pacenote 0.8 (F4, REDESIGN-SPEC 6): the brief reads like a document. A click on a line edits it in place (Enter
/// saves, Esc cancels); checkboxes are real and write [x] into the file, the same checklist the tips window shows as the
/// agenda. "Prepared 09:40 · for 12:18" under the call's name; Show in Finder and the whole text are in the menu.
struct PrepDocView: View {
    let path: String
    let title: String
    var background: Color = PN.C.bg       // 0.10.0 (Meeting Sheet, polish): the call page puts it on the white card (PN.C.surface)
    @State private var text = ""
    @State private var mtime: Date?
    @State private var editingAll = false
    @State private var editLine: Int?
    @State private var lineText = ""
    @State private var saved = ""
    @FocusState private var lineFocus: Bool

    var body: some View {
        VStack(spacing: 0) {
            HStack(alignment: .top, spacing: 10) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(PN.sys(17, .semibold)).foregroundStyle(PN.C.text).lineLimit(2)
                    Text(times).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                }
                Spacer()
                if !saved.isEmpty { Text(saved).font(PN.Font.caption).foregroundStyle(PN.C.turn) }
                if editingAll {
                    Button(L("common.cancel")) { load(); editingAll = false }.buttonStyle(.pnSecondary)
                    Button(L("common.save")) { save(); editingAll = false }.buttonStyle(.pnPrimary).keyboardShortcut("s", modifiers: .command)
                } else {
                    AppMenu {
                        Button(L("prep.editAll")) { editingAll = true }
                        Button(L("home.recent.finder")) { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)]) }
                    } label: { Image(systemName: "ellipsis") }
                        .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                        .accessibilityLabel(L("home.more"))
                }
            }
            .padding(.horizontal, 18).padding(.vertical, 12)
            Divider()
            if editingAll {
                TextEditor(text: $text).font(PN.sys(13, mono: true)).padding(8)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 5) {
                        ForEach(Array(text.components(separatedBy: "\n").enumerated()), id: \.offset) { i, raw in
                            if editLine == i {
                                TextField("", text: $lineText)
                                    .textFieldStyle(.roundedBorder)
                                    .focused($lineFocus)
                                    .onSubmit { commitLine(i) }
                                    .onExitCommand { editLine = nil }
                            } else if let done = Self.checkbox(raw) {
                                Toggle(isOn: Binding(get: { done }, set: { toggle(i, $0) })) {
                                    MarkdownBlocks(text: Self.checkboxText(raw))
                                }
                                .toggleStyle(.pnCheckbox)
                            } else {
                                MarkdownBlocks(text: raw)
                                    .contentShape(Rectangle())
                                    .onTapGesture { if !raw.trimmingCharacters(in: .whitespaces).isEmpty { lineText = raw; editLine = i; lineFocus = true } }
                                    .help(L("prep.clickToEdit"))
                            }
                        }
                    }
                    .padding(18).frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .background(background)
        .frame(minWidth: 480, minHeight: 400)
        .onAppear { load() }
    }

    /// "Prepared 09:40 · for 12:18": the file's time and the call's time from its name (prep-<date>-<HHMM>-...).
    private var times: String {
        var parts: [String] = []
        if let m = mtime {
            let f = DateFormatter(); f.dateFormat = ShotDemo.isToday(m) ? "HH:mm" : "d MMM HH:mm"
            parts.append(L("prep.prepared", ["at": f.string(from: m)]))
        }
        let n = (path as NSString).lastPathComponent
        if let r = n.range(of: "\\d{4}-\\d\\d-\\d\\d-(\\d\\d)(\\d\\d)", options: .regularExpression) {
            let hhmm = String(n[r].suffix(4))
            parts.append(L("prep.for", ["at": String(hhmm.prefix(2)) + ":" + String(hhmm.suffix(2))]))
        }
        return parts.joined(separator: " · ")
    }

    static func checkbox(_ raw: String) -> Bool? {
        let t = raw.trimmingCharacters(in: .whitespaces)
        if t.hasPrefix("- [ ] ") || t.hasPrefix("* [ ] ") { return false }
        if t.lowercased().hasPrefix("- [x] ") || t.lowercased().hasPrefix("* [x] ") { return true }
        return nil
    }
    static func checkboxText(_ raw: String) -> String {
        String(raw.trimmingCharacters(in: .whitespaces).dropFirst(6))
    }

    private func toggle(_ i: Int, _ on: Bool) {
        var lines = text.components(separatedBy: "\n")
        guard i < lines.count else { return }
        let lead = String(lines[i].prefix { $0 == " " })
        lines[i] = lead + "- [" + (on ? "x" : " ") + "] " + Self.checkboxText(lines[i])
        text = lines.joined(separator: "\n")
        write(log: false)
    }

    private func commitLine(_ i: Int) {
        var lines = text.components(separatedBy: "\n")
        if i < lines.count, lines[i] != lineText { lines[i] = lineText; text = lines.joined(separator: "\n"); save() }
        editLine = nil
    }

    private func load() {
        let p = path
        BackgroundIO.workQueue.async {
            let loadedText = (try? String(contentsOfFile: p, encoding: .utf8)) ?? ""
            let loadedMtime = (try? FileManager.default.attributesOfItem(atPath: p))?[.modificationDate] as? Date
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    text = loadedText
                    mtime = loadedMtime
                }
            }
        }
    }

    private func save() { write(log: true) }

    private func write(log: Bool) {
        let orig = path.replacingOccurrences(of: ".brief.md", with: ".brief.orig.md")
        if orig != path, !FileManager.default.fileExists(atPath: orig) { try? FileManager.default.copyItem(atPath: path, toPath: orig) }
        let old = (try? String(contentsOfFile: path, encoding: .utf8)) ?? ""
        try? text.write(toFile: path, atomically: true, encoding: .utf8)
        if log {
            // 2026-10-28 (owner): every correction is logged to learn from (EditLog).
            var t = String(text.split(separator: "\n").first ?? "")
            if let r = t.range(of: "Live Brief:") { t = String(t[r.upperBound...]) }
            if let r = t.range(of: " (prep") { t = String(t[..<r.lowerBound]) }
            t = t.trimmingCharacters(in: .whitespaces)
            let project = (((path as NSString).deletingLastPathComponent as NSString).deletingLastPathComponent as NSString).lastPathComponent
            EditLog.addBriefEdit(title: t.isEmpty ? "Call" : t, project: project, file: path, before: old, after: text, when: "before the call")
        }
        saved = L("prep.saved", ["at": Date().formatted(date: .omitted, time: .shortened)])
    }
}

/// A light Markdown view for the briefs: headings, bullets, numbered points, tables (as aligned text), paragraphs.
struct MarkdownBlocks: View {
    let text: String

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            ForEach(Array(text.components(separatedBy: "\n").enumerated()), id: \.offset) { _, raw in
                line(raw)
            }
        }
        .textSelection(.enabled)
    }

    /// 0.9.0 (rules/agenda.yaml): the <!-- agenda:ID --> markers on checklist lines stay in the file and never show.
    static func hideMarkers(_ s: String) -> String {
        s.replacingOccurrences(of: "\\s*<!--\\s*agenda:[a-zA-Z0-9_-]{1,80}\\s*-->", with: "", options: .regularExpression)
    }

    private func inline(_ raw: String) -> Text {
        let s = Self.hideMarkers(raw)
        if let a = try? AttributedString(markdown: s, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)) { return Text(a) }
        return Text(s)
    }

    @ViewBuilder private func line(_ raw: String) -> some View {
        let t = raw.trimmingCharacters(in: .whitespaces)
        if t.isEmpty {
            Spacer().frame(height: 4)
        } else if t.hasPrefix("### ") {
            inline(String(t.dropFirst(4))).font(.callout.weight(.semibold)).padding(.top, 4)
        } else if t.hasPrefix("## ") {
            inline(String(t.dropFirst(3))).font(PN.sys(.headline, 13, .semibold)).padding(.top, 8)
        } else if t.hasPrefix("# ") {
            inline(String(t.dropFirst(2))).font(PN.sys(.title3.weight(.semibold), 15, .semibold))
        } else if t.range(of: "^[-*•]\\s+", options: .regularExpression) != nil {
            let lead = raw.prefix { $0 == " " }.count
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text("•").foregroundStyle(PN.C.text3)
                inline(t.replacingOccurrences(of: "^[-*•]\\s+", with: "", options: .regularExpression))
            }
            .padding(.leading, CGFloat(min(lead, 8)) * 6)
        } else if let r = t.range(of: "^\\d+[.)]\\s+", options: .regularExpression) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(t[r].trimmingCharacters(in: .whitespaces)).foregroundStyle(PN.C.text3).monospacedDigit()
                inline(String(t[r.upperBound...]))
            }
        } else if t.hasPrefix("|") {
            if t.range(of: "^\\|?\\s*:?-{2,}", options: .regularExpression) == nil {
                Text(t.trimmingCharacters(in: CharacterSet(charactersIn: "|")).replacingOccurrences(of: "|", with: "  ·  "))
                    .font(PN.sys(.callout, 12))
            }
        } else {
            inline(t)
        }
    }
}
