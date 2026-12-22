import Foundation
import LiveTipsCore

/// PB-313: Choose file in the app's Console tab (Organization > Playbook) did nothing, because the WKWebView's UI delegate
/// had no `runOpenPanelWith`. The options and the answer are pure; the delegate method must exist in both web views.
func filePanelPB313() {
    let one = FilePanelOptions(allowsMultiple: false, allowsDirectories: false)
    expect(!one.allowsMultipleSelection && !one.canChooseDirectories && one.canChooseFiles, "PB-313 panel: one file, no folders")
    let many = FilePanelOptions(allowsMultiple: true, allowsDirectories: true)
    expect(many.allowsMultipleSelection && many.canChooseDirectories && many.canChooseFiles, "PB-313 panel: several files and folders when the page asks")
    let filesOnly = FilePanelOptions(allowsMultiple: true, allowsDirectories: false)
    expect(filesOnly.allowsMultipleSelection && !filesOnly.canChooseDirectories, "PB-313 panel: multiple does not offer folders")
    let folder = FilePanelOptions(allowsMultiple: false, allowsDirectories: true)
    expect(!folder.allowsMultipleSelection && folder.canChooseDirectories, "PB-313 panel: a folder does not allow several")

    let a = URL(fileURLWithPath: "/tmp/mike-playbook.pdf"), b = URL(fileURLWithPath: "/tmp/emily-notes.pdf")
    expect(FilePanelOptions.answer(urls: [a], accepted: false, allowsMultiple: false) == nil, "PB-313 panel: Cancel answers nil")
    expect(FilePanelOptions.answer(urls: [], accepted: true, allowsMultiple: true) == nil, "PB-313 panel: no choice answers nil")
    expect(FilePanelOptions.answer(urls: [a, b], accepted: true, allowsMultiple: true) == [a, b], "PB-313 panel: several files pass")
    expect(FilePanelOptions.answer(urls: [a, b], accepted: true, allowsMultiple: false) == [a], "PB-313 panel: one file without multiple")

    // the delegates answer the page's request (the sources are read as text, like the other console checks)
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    for name in ["ConsoleTab.swift", "PacenoteBrowser.swift"] {
        let src = (try? String(contentsOf: root.appendingPathComponent("LiveTips/" + name), encoding: .utf8)) ?? ""
        expect(src.contains("runOpenPanelWith") && src.contains("completionHandler(FilePanelOptions.answer("),
               "PB-313 panel: \(name) answers the page's file panel through FilePanelOptions.answer (Cancel is nil)")
    }
}
