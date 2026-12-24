// The Day screen (style Daybook), the pieces of the right part: the coloured head of a call, its buttons, plain lists.

import SwiftUI
import LiveTipsCore

private struct DayTightKey: EnvironmentKey { static let defaultValue = false }
extension EnvironmentValues {
    /// The buttons of the head with less air, so that a long language keeps them in one row.
    var dayTight: Bool { get { self[DayTightKey.self] } set { self[DayTightKey.self] = newValue } }
}

extension View {
    /// The content of a popover: its own ink and ground. A popover inherits the text colour of the view it opens from,
    /// and on the coloured head of a call (DayHero) that is white, so its words were white on white (24.12).
    @MainActor func popoverInk() -> some View { foregroundStyle(PN.C.text).background(PN.C.bg) }
}

/// A button on the coloured head: white for the main one, a light veil for the rest. All of one height.
struct DayHeroButtonStyle: ButtonStyle {
    var main = false
    /// A running preparation: how much of it is done.
    var progress: Double? = nil
    @Environment(\.isEnabled) private var enabled
    @Environment(\.dayTight) private var tight
    @Environment(\.pnTheme) private var t
    static let height: CGFloat = 44

    func makeBody(configuration: Configuration) -> some View {
        let shape = RoundedRectangle(cornerRadius: t.radiusButton)
        configuration.label
            .font(t.homeText(tight ? 14 : 15, .semibold)).lineLimit(1)
            .foregroundStyle(main ? Color(pnHex: PNTheme.daybookLight.ink) : Color.white)
            .padding(.horizontal, tight ? 11 : 20).frame(height: Self.height)
            .background(alignment: .leading) {
                GeometryReader { g in
                    ZStack(alignment: .leading) {
                        Color.white.opacity((main ? 1 : 0.17) * (configuration.isPressed ? 0.8 : 1))
                        if let p = progress { Color.black.opacity(0.12).frame(width: g.size.width * max(0, min(1, p))) }
                    }
                }
            }
            .clipShape(shape).contentShape(shape)
            .opacity(enabled || progress != nil ? 1 : 0.55)
    }
}

/// The people of a call as circles; the names are in the hint.
struct DayPeople: View {
    let names: [String]
    let ground: Color
    @Environment(\.pnTheme) private var t

    var body: some View {
        if !names.isEmpty {
            HStack(spacing: -4) {
                ForEach(Array(names.prefix(4).enumerated()), id: \.offset) { _, n in circle(Self.initials(n)) }
                if names.count > 4 { circle("+\(names.count - 4)") }
            }
            .help(names.joined(separator: "\n"))
            .accessibilityElement(children: .ignore).accessibilityLabel(HomeView.peopleLine(names))
        }
    }

    private func circle(_ s: String) -> some View {
        Text(s).font(t.homeText(12, .semibold)).foregroundStyle(.white)
            .frame(width: 32, height: 32)
            .background(Color.white.opacity(0.24), in: Circle())
            .background(ground, in: Circle())
            .overlay(Circle().strokeBorder(ground, lineWidth: 1.5))
    }

    static func initials(_ name: String) -> String {
        name.split(whereSeparator: { $0 == " " || $0 == "." }).prefix(2).compactMap(\.first).map(String.init).joined().uppercased()
    }
}

/// When and who in one line; in a narrow window who goes under it, so the time is never cut.
struct DayHeadRow<Lead: View, People: View>: View {
    @ViewBuilder let lead: () -> Lead
    @ViewBuilder let people: () -> People

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 12) { lead(); Spacer(minLength: 0); people() }
            VStack(alignment: .leading, spacing: 8) { lead(); people() }
        }
    }
}

/// The coloured head: when, who, the name, one line at most, the buttons.
struct DayHero<Lead: View, Actions: View>: View {
    let fill: Color
    let title: String
    var text = ""
    var people: [String] = []
    var titleHelp = ""
    var openTitle: (() -> Void)? = nil
    @ViewBuilder let lead: () -> Lead
    @ViewBuilder let actions: () -> Actions
    @Environment(\.pnTheme) private var t

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            DayHeadRow { lead().font(t.homeText(15, .semibold)).lineLimit(1) } people: { DayPeople(names: people, ground: fill) }
            .frame(minHeight: 34)
            name.padding(.top, 22)
            if !text.isEmpty {
                Text(text).font(t.homeText(15)).lineLimit(4).fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: 560, alignment: .leading).padding(.top, 10).help(text)
            }
            actions().padding(.top, 22)
        }
        .foregroundStyle(.white)
        .padding(.horizontal, 24).padding(.top, 18).padding(.bottom, 24)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(fill, in: RoundedRectangle(cornerRadius: t.radiusCard - 4))
    }

    @ViewBuilder private var name: some View {
        let label = Text(title).font(t.homeDisplay(34, .bold)).tracking(-0.7).lineLimit(3).multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true).frame(maxWidth: 560, alignment: .leading)
        if let openTitle { Button(action: openTitle) { label }.buttonStyle(.plain).help(titleHelp).accessibilityAddTraits(.isHeader) }
        else { label.accessibilityAddTraits(.isHeader) }
    }
}

/// A heading and its lines, nothing else.
struct DayList: View {
    let title: String
    let lines: [String]
    var limit = 5
    /// A list has a point before each line; one text of its own does not.
    var bullets = true
    @State private var all = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        if !lines.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text(title).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text).padding(.bottom, 2).accessibilityAddTraits(.isHeader)
                ForEach(Array((all ? lines : Array(lines.prefix(limit))).enumerated()), id: \.offset) { _, l in
                    // plain rows: a plate around a line reads as a field to type in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        if bullets { Circle().fill(PN.C.text3).frame(width: 5, height: 5).alignmentGuide(.firstTextBaseline) { $0[.bottom] + 3 }.accessibilityHidden(true) }
                        Text(l).font(t.homeText(15)).lineSpacing(2).foregroundStyle(PN.C.text).textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .padding(.vertical, 4)
                }
                if !all && lines.count > limit { HomeLink(L("day.more", ["n": "\(lines.count - limit)"]), size: 14) { all = true }.padding(.top, 2) }
            }
        }
    }
}

/// Buttons that go on to the next row, where the last one ("...") never stands alone: it takes the button before it along.
struct DayWrap: Layout {
    var spacing: CGFloat = 6
    var lineSpacing: CGFloat = 8

    private func rows(_ sizes: [CGSize], _ width: CGFloat) -> [[Int]] {
        func wide(_ r: [Int]) -> CGFloat { r.reduce(0) { $0 + sizes[$1].width } + spacing * CGFloat(max(0, r.count - 1)) }
        var out: [[Int]] = []
        for i in sizes.indices {
            if let r = out.last, wide(r + [i]) <= width { out[out.count - 1].append(i) } else { out.append([i]) }
        }
        if out.count > 1, let last = out.last, last.count == 1, out[out.count - 2].count > 1, let mate = out[out.count - 2].last, wide([mate] + last) <= width {
            out[out.count - 2].removeLast(); out[out.count - 1] = [mate] + last
        }
        return out
    }

    private func sizes(_ subviews: Subviews, _ width: CGFloat) -> [CGSize] {
        subviews.map { v in
            let s = v.sizeThatFits(.unspecified)
            return s.width > width ? v.sizeThatFits(ProposedViewSize(width: width, height: nil)) : s
        }
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity, s = sizes(subviews, width), r = rows(s, width)
        let high = r.reduce(0) { $0 + ($1.map { s[$0].height }.max() ?? 0) } + lineSpacing * CGFloat(max(0, r.count - 1))
        let widest = r.map { row in row.reduce(0) { $0 + s[$1].width } + spacing * CGFloat(max(0, row.count - 1)) }.max() ?? 0
        return CGSize(width: proposal.width ?? widest, height: high)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let s = sizes(subviews, bounds.width)
        var y = bounds.minY
        for row in rows(s, bounds.width) {
            var x = bounds.minX
            for i in row { subviews[i].place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(s[i])); x += s[i].width + spacing }
            y += (row.map { s[$0].height }.max() ?? 0) + lineSpacing
        }
    }
}

/// The buttons of the head in a row; with less air where the row is tight, in two rows where even that does not fit.
struct DayButtons<V: View>: View {
    @ViewBuilder let content: () -> V
    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 10, content: content)
            HStack(spacing: 6, content: content).environment(\.dayTight, true)
            DayWrap(spacing: 6, lineSpacing: 8) { content() }.environment(\.dayTight, true)
        }
    }
}
