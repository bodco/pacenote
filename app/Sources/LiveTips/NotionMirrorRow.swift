import AppKit
import LiveTipsCore
import SwiftUI
import UniformTypeIdentifiers

/// PB-167: Settings > Integrations > Notion > Local copy of Notion. The built-in mirror shows its own last run (when,
/// pages, problems in plain words) and what it does now (updating, paused for a call or a preparation, waiting), with
/// Run now and Check. Before it is built in: the shared status line, Set up sync, and Move into Pacenote for a mirror
/// the person runs with their own job.
struct NotionMirrorRow: View {
    @ObservedObject var model: SettingsModel

    private var mode: String { NotionMirrorService.mode(workRoot: model.config.workRoot) }
    private var builtIn: Bool { NotionMirrorService.hasBuiltin }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                // Narrow window: the status wraps onto more lines, the buttons keep their size.
                Group { if builtIn { builtInLine } else { sharedLine } }.fixedSize(horizontal: false, vertical: true)
                Spacer()
                if builtIn {
                    Button(L("nmb.runNow")) { NotionMirrorService.shared.syncNow(); model.refreshMirror() }
                        .disabled(!model.mirrorActivity.isEmpty).fixedSize()
                } else if mode == "external" {
                    Button(L("nmb.moveIn")) { model.moveMirrorIn(picked: nil) }.help(L("nmb.moveIn.help")).fixedSize()
                    // the copy that really runs may live elsewhere (a newer one than <work>/Tools/notion-mirror)
                    Button(L("nmb.moveInPick")) { pickConfig() }.help(L("nmb.moveIn.help")).fixedSize()
                } else {
                    Button(L("set.setUpSync")) { model.setUpMirror() }.disabled(model.config.workRoot.isEmpty).fixedSize()
                    Button(L("nmb.moveInPick")) { pickConfig() }.disabled(model.config.workRoot.isEmpty).help(L("nmb.moveIn.help")).fixedSize()
                }
                if mode != "none" { Button(L("set.check")) { model.checkMirror() }.fixedSize() }
            }
            if builtIn, model.mirrorActivity.isEmpty, let r = model.mirrorRun, r.health() == "partial" || r.health() == "failed" {
                ForEach(Array(NotionMirrorBuiltin.plainErrors(r.errors).enumerated()), id: \.offset) { _, p in
                    Text(L(p.key, p.args)).font(PN.Font.caption).foregroundStyle(PN.C.danger).fixedSize(horizontal: false, vertical: true)
                }
            }
            if !model.mirrorNote.isEmpty {
                Text(model.mirrorNote).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
            if builtIn {
                Text(L("nmb.caption", ["path": NotionMirrorService.builtinDir])).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    .fixedSize(horizontal: false, vertical: true)
            } else if mode == "external" {
                Text(L("set.runByYourOwn")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
            // INT5: without Control Tower the copy holds Pacenote's databases and the shared pages
            if NotionMirrorService.layout(workRoot: model.config.workRoot) == "pacenote" {
                Text(L("nlc.mode.pacenote")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    @ViewBuilder private var builtInLine: some View {
        switch model.mirrorActivity {
        case "running": HStack(spacing: 6) { PNSpinner(size: 14); Text(L("nmb.running")) }.foregroundStyle(PN.C.text2)
        case "paused": Label(L("nmb.paused"), systemImage: "pause.circle.fill").foregroundStyle(PN.C.text2)
        case "waiting": Label(L("nmb.waiting"), systemImage: "clock").foregroundStyle(PN.C.text2)
        default:
            if let r = model.mirrorRun {
                let when = SettingsModel.updatedText(r.finishedAt, pages: r.pages)
                switch r.health() {
                case "ok": Label(when, systemImage: "checkmark.circle.fill").foregroundStyle(PN.C.turn)
                case "stale": Label(L("set.stale") + when, systemImage: "exclamationmark.triangle.fill").foregroundStyle(PN.C.onMe)
                case "partial": Label(L("nmb.partial", ["n": "\(r.errors.count)", "when": when]), systemImage: "exclamationmark.triangle.fill").foregroundStyle(PN.C.onMe)
                case "skipped": Label(L("nmb.skipped"), systemImage: "exclamationmark.triangle.fill").foregroundStyle(PN.C.onMe)
                default: Label(L("set.lastRunFailed"), systemImage: "xmark.octagon.fill").foregroundStyle(PN.C.danger)
                }
            } else {
                Label(L("nmb.notRunYet"), systemImage: "circle.dashed").foregroundStyle(PN.C.text3)
            }
        }
    }

    /// The status the person's own mirror (or nothing) writes into <work>/_notion/MIRROR_STATUS.md.
    @ViewBuilder private var sharedLine: some View {
        switch model.mirrorHealth {
        case "ok": Label(model.mirrorLastRunText, systemImage: "checkmark.circle.fill").foregroundStyle(PN.C.turn)
        case "stale": Label(L("set.stale") + model.mirrorLastRunText, systemImage: "exclamationmark.triangle.fill").foregroundStyle(PN.C.onMe)
        case "failed": Label(L("set.lastRunFailed"), systemImage: "xmark.octagon.fill").foregroundStyle(PN.C.danger)
        default: Label(model.config.workRoot.isEmpty ? L("set.workFirst") : L("set.noMirror"), systemImage: "circle.dashed").foregroundStyle(PN.C.text3)
        }
    }

    /// A mirror kept anywhere: the person picks its mirror.config.json.
    private func pickConfig() {
        let p = NSOpenPanel()
        p.canChooseFiles = true
        p.canChooseDirectories = false
        p.allowsMultipleSelection = false
        p.allowedContentTypes = [.json]
        p.message = L("nmb.pick.message")
        guard p.runModal() == .OK, let url = p.url else { return }
        model.moveMirrorIn(picked: url.path)
    }
}
