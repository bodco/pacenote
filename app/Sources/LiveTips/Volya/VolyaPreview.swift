// Volya component gallery (PB-75): every component of VolyaComponents.swift, with its variants and states, in Light and
// Dark. Two PreviewProvider entries (Xcode canvas). The app does not show it anywhere and the shot harness does not draw it,
// so it adds no baseline. Texts are existing catalog keys.

import SwiftUI

struct VolyaGallery: View {
    @State private var segment = 0
    @State private var panelSegment = 0
    @State private var toggleA = true
    @State private var toggleB = false
    @State private var checkA = true
    @State private var checkB = false
    @State private var text = ""
    @State private var filled = L("set.appearance.volya")
    @State private var nav = 1
    @Environment(\.volya) private var v

    private let readyKey = "home.state.ready", needsKey = "sheet.ui.needsYou", recKey = "rec.short.on", offKey = "call.record.off"

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: VM.gapCard) {
                group("VTitle") {
                    VTitle("set.appearance.volya", size: .xl)
                    VTitle("set.appearance.volya", size: .l)
                    VTitle("set.appearance.volya", size: .m)
                    VTitle("set.appearance.volya", size: .s)
                    VTitle("set.appearance.volya", size: .section)
                    VTitle("set.appearance.volyaDesc", size: .s)   // accent words from accent.json, in EN and UK
                }
                group("VPanel") {
                    VPanel { VTitle("set.appearance.volya", size: .s); GalleryText(text: L("set.appearance.volyaDesc")) }
                    VPanel(decor: false, glass: true) { GalleryText(text: L("set.appearance.volyaDesc")) }
                }
                group("VCard") {
                    VCard { Text(L("set.appearance.volyaDesc")) }
                    VCard(selected: false, action: {}) { Text(L("set.appearance.volya")) }
                    VCard(selected: true, action: {}) { Text(L("set.appearance.volya")) }
                }
                group("VChip") {
                    HStack {
                        VChip(text: L(readyKey)); VChip(text: L(readyKey), kind: .selected)
                        VChip(text: L(readyKey), kind: .plain, small: true, action: {})
                    }
                    HStack {
                        VChip(text: L(readyKey), kind: .state(.ready)); VChip(text: L(needsKey), kind: .state(.needs))
                        VChip(text: L(recKey), kind: .state(.rec)); VChip(text: L(offKey), kind: .state(.off))
                        VChip(text: L("notice.level.info"), kind: .state(.info)); VChip(text: L("notice.level.error"), kind: .state(.error))
                    }
                }
                group("VButton") {
                    HStack {
                        VButton(L("common.close"), kind: .primary, arrow: true, height: VM.buttonHero) {}
                        VButton(L("common.close"), kind: .secondary) {}
                        VButton(L("common.close"), kind: .link) {}
                        VButton(L("common.close"), kind: .quiet) {}
                    }
                    HStack {
                        VButton(L("common.working"), kind: .primary, isRunning: true) {}
                        VButton(L("common.close"), kind: .primary) {}.disabled(true)
                        VButton(symbol: "xmark", accessibilityLabel: L("common.close"), kind: .secondary) {}
                    }
                    VPanel(decor: false) {
                        HStack {
                            VButton(L("common.close"), kind: .panelPrimary, arrow: true, height: VM.buttonPanel) {}
                            VButton(L("common.close"), kind: .panelSecondary, height: VM.buttonPanel) {}
                            VButton(L("common.close"), kind: .link) {}
                        }
                    }
                }
                group("VSegmented") {
                    VSegmented(options: [VOption(0, L(readyKey)), VOption(1, L(needsKey)), VOption(2, L(offKey))], selection: $segment)
                    VPanel(decor: false) {
                        VSegmented(options: [VOption(0, L(readyKey)), VOption(1, L(needsKey))], selection: $panelSegment, variant: .panel)
                    }
                }
                group("VToggle, VCheckbox") {
                    VToggle(label: L(readyKey), isOn: $toggleA)
                    VToggle(label: L(offKey), isOn: $toggleB)
                    VCheckbox(label: L(readyKey), isOn: $checkA)
                    VCheckbox(label: L(offKey), isOn: $checkB)
                    VPanel(decor: false) {
                        VToggle(label: L(readyKey), isOn: $toggleA, variant: .panel)
                        VCheckbox(label: L(offKey), isOn: $checkB, variant: .panel)
                    }
                }
                group("VField") {
                    VField(text: $text, placeholder: L("search.placeholder"), kind: .light)
                    VField(text: $text, placeholder: L("search.placeholder"), kind: .search)
                    VField(text: $filled, placeholder: L("search.placeholder"), kind: .mono)
                    VField(text: $text, placeholder: L("search.placeholder"), kind: .light, error: L("notice.level.error"))
                    VPanel(decor: false) { VField(text: $text, placeholder: L("search.placeholder"), kind: .panel) }
                }
                group("VTile") {
                    HStack {
                        VTile(content: .icon("folder"), size: VM.tileRow)
                        VTile(content: .icon("folder"), size: VM.tileList)
                        VTile(content: .number("1"), size: VM.tileNumber)
                    }
                }
                group("VRow") {
                    VCard {
                        VRow(title: L(readyKey))
                        VRow(title: L(readyKey), sub: L("set.appearance.volyaDesc")) { VChip(text: L(readyKey), kind: .state(.ready)) }
                        VRow(title: L(offKey), showsDivider: false) { VToggle(label: L(offKey), isOn: $toggleB, showsLabel: false) }
                    }
                }
                group("VStepBar, VProgress") {
                    VStepBar(n: 2, total: 7)
                    VProgress(value: 0.6)
                    VPanel(decor: false) { VProgress(value: 0.6, variant: .panel) }
                }
                group("VBanner") {
                    VBanner(kind: .error, text: L("notice.level.error"), action: VBannerAction(L("common.close")) {})
                    VBanner(kind: .warning, text: L("notice.level.warning"), action: VBannerAction(L("common.close")) {})
                    VBanner(kind: .info, text: L("notice.level.info"))
                    VBanner(kind: .ask, text: L("set.appearance.volyaDesc"), action: VBannerAction(L("common.close")) {})
                }
                group("VSidebar") {
                    VSidebar(groups: [
                        VNavGroup(L(readyKey), [VNavItem(0, L(readyKey), symbol: "person"), VNavItem(1, L(needsKey), symbol: "gearshape")]),
                        VNavGroup(L(offKey), [VNavItem(2, L(offKey), symbol: "link")]),
                    ], selection: $nav)
                }
                group("VSectionHead") {
                    VSectionHead(number: 1, titleKey: "set.appearance.volya")
                }
            }
            .padding(VM.cardPadH)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Color(pnHex: v.t.bg))
    }

    private func group<C: View>(_ name: String, @ViewBuilder _ content: () -> C) -> some View {
        VStack(alignment: .leading, spacing: VM.gap) {
            Text(name).font(vGalleryCaption).foregroundStyle(v.ink3)
            content()
        }
    }

    private var vGalleryCaption: Font { v.t.font(.mono, VM.caption) }
}

/// A sample line that reads its colour from the tokens of where it sits (a panel or the page).
private struct GalleryText: View {
    let text: String
    @Environment(\.volya) private var v
    var body: some View { Text(text).font(v.t.font(.text, VM.body)).foregroundStyle(v.ink2) }
}

/// The Xcode canvas entries (a PreviewProvider: the #Preview macro needs the full Xcode, the build here uses the Command Line Tools).
struct VolyaGallery_Previews: PreviewProvider {
    static var previews: some View {
        VolyaGallery().environment(\.colorScheme, .light).frame(width: 760, height: 1200)
            .previewDisplayName("Volya components, Light")
        VolyaGallery().environment(\.colorScheme, .dark).frame(width: 760, height: 1200)
            .previewDisplayName("Volya components, Dark")
    }
}
