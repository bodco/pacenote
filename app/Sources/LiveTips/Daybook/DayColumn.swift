// The Day screen (style Daybook), left part: the days of the week and the day as a time line. Calls at the same time stand
// side by side; the colour is the project's, the title is the only text, everything else is in the hover hint.

import SwiftUI
import LiveTipsCore

/// PB-373: draws its content again when the colour of a project changes. For a screen that reads DayModel.shared.colours
/// without being a view of its own (the content is read when this body is drawn, never earlier).
struct DayColoursWatch<Content: View>: View {
    @ObservedObject private var m = DayModel.shared
    let content: () -> Content
    init(@ViewBuilder _ content: @escaping () -> Content) { self.content = content }
    var body: some View { _ = m.colours; return content() }
}

/// The colours of a call's block and hero.
enum DayInk {
    static let tintLight = 0.16, tintDark = 0.20        // test_theme_daybook.py checks the text on them
    /// The solid fill (white text on it); grey for a call without a project.
    static func fill(_ slot: Int?, _ t: PNTheme) -> Color {
        guard let s = slot, PNProjectPalette.fill.indices.contains(s) else { return Color(pnHex: t.dark ? t.ruleStrong : t.ink2) }
        return Color(pnHex: PNProjectPalette.fill[s])
    }
    static func line(_ slot: Int?, _ t: PNTheme) -> Color {
        guard let s = slot, PNProjectPalette.light.indices.contains(s) else { return Color(pnHex: t.ink3) }
        return Color(pnHex: t.dark ? PNProjectPalette.dark[s] : PNProjectPalette.light[s])
    }
    static func tint(_ slot: Int?, _ t: PNTheme, quiet: Bool = false) -> Color {
        line(slot, t).opacity((t.dark ? tintDark : tintLight) * (quiet ? 0.55 : 1))
    }
}

/// How a block looks: what is ahead, what is over, what the PM is not on.
struct DayBlock: Identifiable {
    enum Look { case ahead, over, notMine }
    enum Mark { case none, tick, busy, live }
    var row: DayRow
    var colour: Int?
    var look: Look
    var mark: Mark
    var selected: Bool
    var hint: String
    var id: String { row.id }
}

/// The week on top: a day is its name, its number and a dot per call.
struct DayStrip: View {
    let days: [Date]
    let day: Date
    let dots: (Date) -> [Int?]
    let open: (Date) -> Void
    @Environment(\.pnTheme) private var t

    var body: some View {
        HStack(spacing: 4) {
            ForEach(days, id: \.self) { d in
                let on = Calendar.current.isDate(d, inSameDayAs: day), today = ShotDemo.isToday(d), all = dots(d)
                Button { open(d) } label: {
                    VStack(spacing: 3) {
                        Text(Self.name(d)).font(t.homeText(12)).foregroundStyle(PN.C.text3)
                        Text("\(Calendar.current.component(.day, from: d))").font(t.homeText(18, .semibold))
                            .foregroundStyle(today ? PN.C.accent : PN.C.text)
                        HStack(spacing: 2) {
                            ForEach(Array(all.prefix(6).enumerated()), id: \.offset) { _, c in Circle().fill(DayInk.line(c, t)).frame(width: 4, height: 4) }
                        }
                        .frame(height: 4)
                    }
                    .padding(.vertical, 7).frame(maxWidth: .infinity)
                    .background(on ? PN.C.bg : Color.clear, in: RoundedRectangle(cornerRadius: t.radiusButton))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help(L("day.nCalls", ["n": "\(all.count)"]))
                .accessibilityLabel(Self.full(d) + ", " + L("day.nCalls", ["n": "\(all.count)"]))
                .accessibilityAddTraits(on ? .isSelected : [])
            }
        }
    }

    static func format(_ d: Date, _ template: String) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US")
        f.setLocalizedDateFormatFromTemplate(template)
        return f.string(from: d)
    }
    static func name(_ d: Date) -> String { format(d, "EEE") }
    /// "November 2026"; Ukrainian writes months in lower case, a heading starts with a capital.
    static func month(_ d: Date) -> String {
        let s = format(d, "MMMMyyyy")
        return s.prefix(1).uppercased() + s.dropFirst()
    }
    static func full(_ d: Date) -> String { format(d, "EEEEdMMMM") }
}

/// The day as a time line.
struct DayTimeline: View {
    let day: Date
    let blocks: [DayBlock]
    let now: Date
    let open: (DayRow) -> Void
    let menu: (DayRow) -> AnyView
    @Environment(\.pnTheme) private var t

    static let hour: CGFloat = 62, gutter: CGFloat = 50, minBlock: CGFloat = 24, top: CGFloat = 8

    var body: some View {
        let slots = blocks.map(\.row.slot)
        let hours = DayPlan.hours(day, slots)
        // a very short call is drawn taller than it lasts: the columns are worked out from what is drawn
        let least = Double(Self.minBlock / Self.hour) * 3600
        let lanes = DayPlan.lanes(slots.map { .init(id: $0.id, start: $0.start, end: max($0.end, $0.start.addingTimeInterval(least))) })
        let isToday = ShotDemo.isToday(day)
        ScrollViewReader { proxy in
            ScrollView {
                ZStack(alignment: .topLeading) {
                    VStack(spacing: 0) {
                        ForEach(Array(hours), id: \.self) { h in hourLine(h, last: h == hours.upperBound) }
                    }
                    GeometryReader { g in
                        let w = max(0, g.size.width - Self.gutter)
                        ForEach(blocks) { b in
                            let lane = lanes[b.id] ?? .init(column: 0, columns: 1)
                            let each = w / CGFloat(lane.columns)
                            let y = offset(b.row.slot.start, hours), h = max(Self.minBlock, offset(b.row.slot.end, hours) - y)
                            DayBlockView(b: b, size: CGSize(width: max(0, each - 3), height: h - 3)) { open(b.row) }
                                .contextMenu { menu(b.row) }
                                .offset(x: Self.gutter + each * CGFloat(lane.column), y: y + 1)
                        }
                        if isToday, now >= start(hours), offset(now, hours) <= Self.hour * CGFloat(hours.count - 1) { nowLine(w).offset(y: offset(now, hours)) }
                    }
                }
                .padding(.top, Self.top).padding(.bottom, 16)
            }
            .onAppear { proxy.scrollTo(focus(hours, slots, isToday), anchor: .top) }
            .onChange(of: day) { proxy.scrollTo(focus(hours, slots, isToday), anchor: .top) }
        }
    }

    /// An hour before now, or before the first call of another day.
    private func focus(_ hours: ClosedRange<Int>, _ slots: [DayPlan.Slot], _ isToday: Bool) -> Int {
        let from = isToday ? now : (slots.map(\.start).min() ?? start(hours))
        return min(hours.upperBound, max(hours.lowerBound, Calendar.current.component(.hour, from: from) - 1))
    }

    private func start(_ hours: ClosedRange<Int>) -> Date {
        Calendar.current.date(bySettingHour: hours.lowerBound, minute: 0, second: 0, of: day) ?? day
    }

    /// By the clock on the wall, so a day with a clock change still puts 14:00 on the 14:00 line.
    private func offset(_ d: Date, _ hours: ClosedRange<Int>) -> CGFloat {
        let cal = Calendar.current
        if d >= DayPlan.bounds(day).end { return CGFloat(24 - hours.lowerBound) * Self.hour }
        let c = cal.dateComponents([.hour, .minute], from: d)
        return (CGFloat((c.hour ?? 0) - hours.lowerBound) + CGFloat(c.minute ?? 0) / 60) * Self.hour
    }

    private func hourLine(_ h: Int, last: Bool) -> some View {
        HStack(alignment: .top, spacing: 0) {
            Text(String(format: "%02d:00", h)).font(t.homeText(12)).monospacedDigit().foregroundStyle(PN.C.text3)
                .frame(width: Self.gutter, alignment: .leading).offset(y: -8)
            Rectangle().fill(PN.C.rule).frame(height: 1)
        }
        .frame(height: last ? 1 : Self.hour, alignment: .top)
        .id(h)
        .accessibilityHidden(true)
    }

    private func nowLine(_ w: CGFloat) -> some View {
        HStack(spacing: 0) {
            Text(HomeView.hhmm(now)).font(t.homeText(11, .semibold)).monospacedDigit().foregroundStyle(.white)
                .padding(.horizontal, 5).frame(height: 18)
                .background(PN.C.rec, in: RoundedRectangle(cornerRadius: 5))
                .frame(width: Self.gutter, alignment: .leading)
            Rectangle().fill(PN.C.rec).frame(width: w, height: 1.5)
        }
        .offset(y: -9)
        .allowsHitTesting(false).accessibilityHidden(true)
    }
}

/// One call on the time line.
struct DayBlockView: View {
    let b: DayBlock
    let size: CGSize
    let run: () -> Void
    @Environment(\.pnTheme) private var t

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: min(t.radiusChip, size.height / 3))
        let ink: Color = b.selected ? .white : b.look == .ahead ? PN.C.text : b.look == .over ? PN.C.text2 : PN.C.text3
        let short = size.height < 40        // one line, in the middle of the block
        Button(action: run) {
            HStack(alignment: short ? .center : .top, spacing: 6) {
                Text(b.row.title).font(t.homeText(13, .semibold)).lineLimit(short ? 1 : 2).multilineTextAlignment(.leading)
                Spacer(minLength: 0)
                switch b.mark {
                case .none: EmptyView()
                case .tick: Image(systemName: "checkmark").font(.system(size: 10, weight: .bold)).padding(.top, short ? 0 : 3)
                case .busy: PNSpinner(size: 12, line: ink, track: ink.opacity(0.3)).padding(.top, short ? 0 : 2)
                case .live: Circle().fill(b.selected ? Color.white : PN.C.rec).frame(width: 8, height: 8).padding(.top, short ? 0 : 4)
                }
            }
            .foregroundStyle(ink)
            .padding(.horizontal, 10).padding(.top, short ? 0 : 6)
            .frame(width: size.width, height: size.height, alignment: short ? .leading : .topLeading)
            .background(fill, in: shape)
            .overlay { if b.look == .notMine && !b.selected { shape.strokeBorder(DayInk.line(b.colour, t).opacity(0.7), style: StrokeStyle(lineWidth: 1, dash: [4, 3])) } }
            .clipShape(shape).contentShape(shape)
        }
        .buttonStyle(.plain)
        .help(b.hint)
        .accessibilityLabel(b.row.title + ". " + b.hint)
        .accessibilityAddTraits(b.selected ? .isSelected : [])
    }

    private var fill: Color {
        if b.selected { return DayInk.fill(b.colour, t) }
        switch b.look {
        case .ahead: return DayInk.tint(b.colour, t)
        case .over: return DayInk.tint(b.colour, t, quiet: true)
        case .notMine: return .clear
        }
    }
}
