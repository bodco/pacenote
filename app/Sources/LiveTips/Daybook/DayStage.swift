// The Day screen (style Daybook), the pieces of the right part: the coloured head of a call, its buttons, plain lists.

import SwiftUI
import LiveTipsCore

private struct DayTightKey: EnvironmentKey { static let defaultValue = false }
extension EnvironmentValues {
    /// The buttons of the head with less air, so that a long language keeps them in one row.
    var dayTight: Bool { get { self[DayTightKey.self] } set { self[DayTightKey.self] = newValue } }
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
            HStack(spacing: 12) {
                lead().font(t.homeText(15, .semibold)).lineLimit(1)
                Spacer(minLength: 0)
                DayPeople(names: people, ground: fill)
            }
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
    @State private var all = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        if !lines.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text(title).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text).padding(.bottom, 2).accessibilityAddTraits(.isHeader)
                ForEach(Array((all ? lines : Array(lines.prefix(limit))).enumerated()), id: \.offset) { _, l in
                    Text(l).font(t.homeText(14)).foregroundStyle(PN.C.text).textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, 14).padding(.vertical, 10).frame(maxWidth: .infinity, alignment: .leading)
                        .background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
                }
                if !all && lines.count > limit { HomeLink(L("day.more", ["n": "\(lines.count - limit)"]), size: 14) { all = true }.padding(.top, 2) }
            }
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
            FlowLayout(spacing: 6, lineSpacing: 8, content: content).environment(\.dayTight, true)
        }
    }
}
