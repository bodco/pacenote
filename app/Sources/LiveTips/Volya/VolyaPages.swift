// The frame of the Volya pages pushed into Home (PB-77, group 1 of Task 4: Tracker, Insights, Series, PastCalls, TeamTab):
// the back bar, the page ground with its padding and the title block, and the two-column grid that collapses to one
// column below about 900 pt (spec 4.8). Layout only: the screens' views keep their state and actions.

import SwiftUI
import LiveTipsCore

/// Layout numbers of the Volya pages (spec 3.6: page padding 20, gap between cards 14).
enum VP {
    static let bar: CGFloat = 52
    static let side: CGFloat = 360
    static let column: CGFloat = 420
    static let find: CGFloat = 240
    static let listLimit = 12
}

/// ‹ the screen below (Command-[), what this page is, and the page's own items on the right.
struct VolyaPageBar<Right: View>: View {
    let crumb: String
    @ViewBuilder var right: () -> Right
    @ObservedObject private var nav = HomeNav.shared
    @Environment(\.volya) private var v

    var body: some View {
        HStack(spacing: VM.gap) {
            VButton("‹ " + nav.backTitle(at: max(0, nav.path.count - 1)), kind: .quiet, height: VM.buttonInline) { nav.back() }
                .keyboardShortcut("[", modifiers: .command).help(L("nav.back.help"))
            VolyaCaption(text: crumb)
            Spacer(minLength: VM.gap)
            right()
        }
        .padding(.horizontal, VH.page)
        .frame(height: VP.bar)
        .overlay(alignment: .bottom) { Rectangle().fill(v.rule).frame(height: v.t.hairline) }
    }
}

extension VolyaPageBar where Right == EmptyView {
    init(crumb: String) { self.init(crumb: crumb) { EmptyView() } }
}

/// The page: the bar, then a scrolling column on the page ground with the page padding and the card gap.
struct VolyaPage<Bar: View, Content: View>: View {
    @ViewBuilder var bar: () -> Bar
    @ViewBuilder var content: () -> Content
    @Environment(\.volya) private var v

    var body: some View {
        VStack(spacing: 0) {
            bar()
            ScrollView {
                VStack(alignment: .leading, spacing: VH.gapCard, content: content)
                    .padding(VH.page)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .background(Color(pnHex: v.t.bg))
    }
}

/// A meta line over a display M title, with the page's controls on the right; in a narrow window they go under it.
struct VolyaTitleBlock<Controls: View>: View {
    let meta: String
    let title: VTitle
    @ViewBuilder var controls: () -> Controls

    var body: some View {
        let c = controls()
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .bottom, spacing: VH.gapCard) {
                VStack(alignment: .leading, spacing: VM.tight) { VolyaCaption(text: meta); title }
                Spacer(minLength: VM.gap)
                c
            }
            VStack(alignment: .leading, spacing: VM.gap) {
                VolyaCaption(text: meta)
                title
                HStack(spacing: VM.gap) { c }
            }
        }
    }
}

/// Two columns (the main one and a side one) that become one under the other in a narrow window.
struct VolyaColumns<Main: View, Side: View>: View {
    @ViewBuilder var main: () -> Main
    @ViewBuilder var side: () -> Side

    var body: some View {
        let m = main(), s = side()
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .top, spacing: VH.gapCard) {
                VStack(alignment: .leading, spacing: VH.gapCard) { m }.frame(minWidth: VP.column, maxWidth: .infinity, alignment: .topLeading)
                VStack(alignment: .leading, spacing: VH.gapCard) { s }.frame(width: VP.side, alignment: .topLeading)
            }
            VStack(alignment: .leading, spacing: VH.gapCard) { m; s }
        }
    }
}

/// A card's head: the section title, a count chip, and the card's own items on the right.
struct VolyaCardHead<Right: View>: View {
    let title: String
    var count: String = ""
    var state: VChipKind = .plain
    @ViewBuilder var right: () -> Right

    var body: some View {
        HStack(spacing: VM.gap) {
            VTitle(text: title, size: .section)
            if !count.isEmpty { VChip(text: count, kind: state, small: true) }
            Spacer(minLength: VM.gap)
            right()
        }
    }
}

extension VolyaCardHead where Right == EmptyView {
    init(title: String, count: String = "", state: VChipKind = .plain) {
        self.init(title: title, count: count, state: state) { EmptyView() }
    }
}

extension HomeTag {
    /// The state chip kind of a tag, for the pages (the same mapping as Home's rows).
    var chipKind: VChipKind { .state(chipState) }
}
