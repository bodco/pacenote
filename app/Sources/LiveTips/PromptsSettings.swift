import AppKit
import SwiftUI
import LiveTipsCore

/// Prompts in Settings (PB-8, owner request 25.11, rules/prompts.yaml): Settings > General > Advanced > Calls > Prompts.
/// The store, the local change log and telemetry; the logic is in LiveTipsCore/PromptAdditions.swift.
enum PromptsFile {
    static var stateDir: String {
        let c = AppConfig.load(from: AppPaths.config)
        return (c.effectiveAppRoot(appSupport: AppPaths.support.path) as NSString).appendingPathComponent("state")
    }
    static var path: String { (stateDir as NSString).appendingPathComponent(PromptAdditions.storeName) }
    static var logPath: String { (stateDir as NSString).appendingPathComponent(PromptAdditions.logName) }

    static func load() -> PromptAdditions.Store { PromptAdditions.load(path: path) }

    /// Saves the PM's text for one prompt (empty = Reset): the store, one line in the local log (date, old and new
    /// text, on this Mac only) and telemetry without the text. Nothing happens when the text did not change.
    @MainActor @discardableResult static func save(id: String, text: String) -> PromptAdditions.Store {
        let (store, change) = PromptAdditions.set(load(), id: id, text: text, now: Date())
        guard let change else { return store }
        guard PromptAdditions.save(store, path: path) else { return load() }
        PromptAdditions.appendLog(change, path: logPath)
        AnalyticsTracker.shared.track("prompt_additions", PromptAdditions.telemetry(change))
        return store
    }

    static func shortDate(_ iso: String) -> String {
        guard let d = PromptAdditions.date(iso) else { return iso }
        let f = DateFormatter(); f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US"); f.setLocalizedDateFormatFromTemplate("d MMM yyyy")
        return f.string(from: d)
    }

    static func name(_ id: String) -> String { L("prompts.name." + id) }

    /// The default texts, read once from the engine (python -m livetips_m0.prompt_additions --defaults).
    @MainActor static var defaults: [String: String] = [:]
}

/// Settings > General > Advanced > Calls > Prompts: three collapsed groups, one row per prompt.
struct PromptsSettingsSection: View {
    @State private var store: PromptAdditions.Store = PromptsFile.load()
    @State private var open: PromptID?

    struct PromptID: Identifiable { let id: String }

    var body: some View {
        // inside the Calls section: Prompts, then its three collapsed groups
        DisclosureGroup {
            DaySetFoot(L("prompts.help"))
            ForEach(PromptAdditions.groups, id: \.key) { g in
                DisclosureGroup(L("prompts.group." + g.key)) {
                    ForEach(g.ids, id: \.self) { id in row(id) }
                }
            }
        } label: {
            HStack(spacing: 4) { Text(L("prompts.title")); DaySetHint(L("prompts.help")) }
        }
        .settingsAnchor("gen.prompts")
        .sheet(item: $open) { p in
            PromptEditor(id: p.id) { store = PromptsFile.load() }
        }
    }

    private func row(_ id: String) -> some View {
        HStack {
            Text(PromptsFile.name(id))
            Spacer()
            Text(store[id].map { L("prompts.additions", ["date": PromptsFile.shortDate($0.updated)]) } ?? L("prompts.default"))
                .font(PN.Font.caption).foregroundStyle(store[id] == nil ? PN.C.text3 : Color.accentColor)
            Button(L("prompts.open")) { open = PromptID(id: id) }.buttonStyle(.pnTertiary)
        }
    }
}

/// Open: the full default text, read only (select and copy), and "Your additions" with Save and Reset.
struct PromptEditor: View {
    let id: String
    let onChange: () -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var defaultText: String = ""
    @State private var loadError: String = ""
    @State private var text: String = ""
    @State private var saved: String = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(PromptsFile.name(id)).font(.title3.weight(.semibold))
            HStack {
                Text(L("prompts.defaultText")).font(PN.Font.caption.weight(.semibold))
                Spacer()
                Button(L("prompts.copy")) {
                    NSPasteboard.general.clearContents(); NSPasteboard.general.setString(defaultText, forType: .string)
                }.buttonStyle(.pnTertiary).disabled(defaultText.isEmpty)
            }
            ScrollView {
                Text(defaultText.isEmpty ? (loadError.isEmpty ? L("prompts.loading") : loadError) : defaultText)
                    .font(.system(size: 11, design: .monospaced))
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(8)
            }
            .frame(minHeight: 220)
            .background(RoundedRectangle(cornerRadius: 6).fill(PN.C.text3.opacity(0.08)))
            Text(L("prompts.yours")).font(PN.Font.caption.weight(.semibold))
            TextEditor(text: $text)
                .font(.system(size: 12))
                .frame(minHeight: 90)
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(PN.C.text3.opacity(0.3)))
            Text(L("prompts.yours.help", ["n": "\(PromptAdditions.maxChars)"]))
                .font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            HStack {
                Button(L("prompts.reset")) { text = ""; persist() }.buttonStyle(.pnSecondary).disabled(saved.isEmpty && text.isEmpty)
                Spacer()
                Button(L("prompts.close")) { dismiss() }.buttonStyle(.pnSecondary)
                Button(L("prompts.save")) { persist(); dismiss() }.buttonStyle(.pnPrimary)
                    .disabled(PromptAdditions.clean(text) == saved)
            }
        }
        .padding(18)
        .frame(width: 640, height: 600)
        .onAppear {
            saved = PromptAdditions.text(id, PromptsFile.load()); text = saved
            if let d = PromptsFile.defaults[id] { defaultText = d; return }
            PyTool.run("prompt_additions", ["--defaults"], needsAI: false) { r in
                if let d = r["defaults"] as? [String: String] {
                    PromptsFile.defaults = d
                    defaultText = d[id] ?? ""
                } else { loadError = L("prompts.loadFailed", ["err": r["error"] as? String ?? ""]) }
            }
        }
    }

    private func persist() {
        let s = PromptsFile.save(id: id, text: text)
        saved = PromptAdditions.text(id, s); text = saved
        onChange()
    }
}

/// The call page's small line: which prompt wrote the brief, the Meeting Sheet, the notes, Summary, Recap and the
/// follow-up of this call, default or the PM's additions of a date (<stem>.prompts.json).
struct PromptStampLine: View {
    let transcript: String
    @State private var items: [(id: String, stamp: PromptAdditions.Stamp)] = []

    var body: some View {
        Group {
            if !items.isEmpty {
                Text(L("prompts.stamp.label") + " " + items.map { i in
                    PromptsFile.name(i.id) + ": " + (i.stamp.isDefault ? L("prompts.stamp.default")
                        : L("prompts.stamp.additions", ["date": PromptsFile.shortDate(i.stamp.date)]))
                }.joined(separator: " · "))
                .font(PN.Font.caption).foregroundStyle(PN.C.text3)
                .textSelection(.enabled)
                .help(L("prompts.stamp.help"))
            }
        }
        .task(id: transcript) {
            let path = transcript
            let loaded = await Task.detached(priority: .utility) {
                PromptAdditions.stampLine(PromptAdditions.readStamps(transcript: path))
            }.value
            items = loaded
        }
    }
}
