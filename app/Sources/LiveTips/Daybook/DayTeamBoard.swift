// The team's calls in the style Daybook as a day (a column per person on the time line), a week and a month.
// A column never gets narrower than its text needs: with many people the board scrolls sideways.

import LiveTipsCore
import SwiftUI

/// A click on a call: a recorded one opens its page; a planned one has nothing to open, its link is in the menu.
struct DayTeamTap<V: View>: View {
    let e: TeamBoard.Entry
    @ViewBuilder let content: () -> V
    var body: some View {
        Group {
            if e.callID != nil { Button { DayTeamStore.shared.open(e) } label: { content() }.buttonStyle(.plain) } else { content() }
        }
        .contextMenu {
            if e.callID != nil { Button(L("common.open")) { DayTeamStore.shared.open(e) } }
            if let u = e.link, e.end > ShotDemo.now { Button(L("teamcal.join")) { NSWorkspace.shared.open(u) } }
        }
        .help(e.hint)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(e.hint.replacingOccurrences(of: "\n", with: ". "))
        .accessibilityAddTraits(e.callID != nil ? .isButton : [])
    }
}

/// The plate of a call: the project's colour, quieter when it is over; a dashed edge when it was only in the calendar.
private struct DayTeamPlate: ViewModifier {
    let e: TeamBoard.Entry
    let radius: CGFloat
    @State private var hover = false
    @Environment(\.pnTheme) private var t
    @ObservedObject private var colours = DayModel.shared      // PB-373: a colour chosen in Settings shows at once
    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius), slot = e.isPrivate ? nil : DayTeamStore.shared.colour(e.projectName)
        let past = e.end < ShotDemo.now, missed = past && e.callID == nil
        content.foregroundStyle(missed ? PN.C.text2 : PN.C.text)
            .background(missed ? Color.clear : DayInk.tint(slot, t, quiet: past && !hover), in: shape)
            .background(PN.C.bg, in: shape)      // the hour lines do not run through a call
            .overlay { if missed { shape.strokeBorder(DayInk.line(slot, t).opacity(0.6), style: StrokeStyle(lineWidth: 1, dash: [4, 3])) } }
            .clipShape(shape).contentShape(shape)
            .onHover { hover = $0 && e.callID != nil }
    }
}

// MARK: day

/// How far the time line is scrolled: only the hours on the left are drawn again.
@MainActor private final class DayTeamScroll: ObservableObject { @Published var y: CGFloat = 0 }

private struct DayTeamOffset: PreferenceKey {
    static let defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = nextValue() }
}

struct DayTeamDay: View {
    let day: Date
    let people: [TeamBoard.Person]
    let names: [String: String]
    let entries: [TeamBoard.Entry]
    let now: Date
    @State private var scroll = DayTeamScroll()
    @Environment(\.pnTheme) private var t

    private static let hour = DayTimeline.hour, gutter = DayTimeline.gutter, head: CGFloat = 40, least: CGFloat = 150

    var body: some View {
        let mine = TeamBoard.on(day, entries), hours = DayPlan.hours(day, mine.map(\.slot))
        let by = Dictionary(grouping: mine, by: \.ownerID)
        GeometryReader { g in
            let room = max(0, g.size.width - Self.gutter)
            let each = max(Self.least, room / CGFloat(max(1, people.count))), width = each * CGFloat(max(1, people.count))
            HStack(spacing: 0) {
                DayTeamHours(scroll: scroll, hours: hours, now: ShotDemo.isToday(day) ? y(now, hours) : nil, label: HomeView.hhmm(now))
                    .frame(width: Self.gutter, height: max(0, g.size.height - Self.head), alignment: .topLeading).clipped()
                    .padding(.top, Self.head)
                ScrollView(.horizontal) {
                    VStack(spacing: 0) {
                        HStack(spacing: 0) {
                            ForEach(people) { p in
                                HStack(spacing: 7) {
                                    DayAvatar(name: p.name, ground: PN.C.surface2)
                                    Text(names[p.id] ?? p.name).font(t.homeText(14, .semibold)).foregroundStyle(PN.C.text).lineLimit(1)
                                }
                                .frame(width: each, height: Self.head, alignment: .topLeading).help(p.name)
                                .accessibilityElement(children: .ignore).accessibilityLabel(p.name).accessibilityAddTraits(.isHeader)
                            }
                        }
                        lines(hours, by, each, width, mine)
                    }
                    .frame(width: width, height: g.size.height)
                }
                .scrollDisabled(width <= room + 0.5)
            }
        }
    }

    private func lines(_ hours: ClosedRange<Int>, _ by: [String: [TeamBoard.Entry]], _ each: CGFloat, _ width: CGFloat, _ mine: [TeamBoard.Entry]) -> some View {
        ScrollViewReader { proxy in
            ScrollView {
                ZStack(alignment: .topLeading) {
                    VStack(spacing: 0) {
                        ForEach(Array(hours), id: \.self) { h in
                            Rectangle().fill(PN.C.rule).frame(height: 1).frame(height: h == hours.upperBound ? 1 : Self.hour, alignment: .top).id(h)
                        }
                    }
                    ForEach(Array(people.enumerated()), id: \.element.id) { i, p in
                        column(by[p.id] ?? [], hours, each - 8).offset(x: each * CGFloat(i))
                    }
                    if ShotDemo.isToday(day), y(now, hours) >= 0, y(now, hours) <= Self.hour * CGFloat(hours.count - 1) {
                        Rectangle().fill(PN.C.rec).frame(height: 1.5).offset(y: y(now, hours) - 0.75).allowsHitTesting(false).accessibilityHidden(true)
                    }
                }
                .frame(width: width, alignment: .topLeading)
                .padding(.top, DayTimeline.top).padding(.bottom, 16)
                .background(GeometryReader { g in Color.clear.preference(key: DayTeamOffset.self, value: g.frame(in: .named("dayTeamLine")).minY) })
            }
            .coordinateSpace(name: "dayTeamLine")
            .onPreferenceChange(DayTeamOffset.self) { v in MainActor.assumeIsolated { scroll.y = v } }
            .onAppear { proxy.scrollTo(focus(hours, mine), anchor: .top) }
            .onChange(of: day) { proxy.scrollTo(focus(hours, mine), anchor: .top) }
            .onChange(of: entries.isEmpty) { proxy.scrollTo(focus(hours, mine), anchor: .top) }
        }
    }

    private func column(_ list: [TeamBoard.Entry], _ hours: ClosedRange<Int>, _ w: CGFloat) -> some View {
        // a very short call is drawn taller than it lasts: the lanes are worked out from what is drawn
        let least = Double(DayTimeline.minBlock / Self.hour) * 3600
        let lanes = DayPlan.lanes(list.map { .init(id: $0.id, start: $0.start, end: max($0.end, $0.start.addingTimeInterval(least))) })
        return ZStack(alignment: .topLeading) {
            ForEach(list) { e in
                let lane = lanes[e.id] ?? .init(column: 0, columns: 1), each = w / CGFloat(lane.columns)
                let top = y(e.start, hours), h = max(DayTimeline.minBlock, y(e.end, hours) - top) - 3, short = h < 40
                DayTeamTap(e: e) {
                    HStack(alignment: short ? .center : .top, spacing: 5) {
                        if e.isPrivate { Image(systemName: "lock.fill").font(.system(size: 10)).padding(.top, short ? 0 : 3) }
                        Text(e.label).font(t.homeText(13, .semibold)).lineLimit(short ? 1 : max(2, Int((h - 10) / 17))).multilineTextAlignment(.leading)
                        Spacer(minLength: 0)
                        if e.hasNotes { Image(systemName: "checkmark").font(.system(size: 10, weight: .bold)).padding(.top, short ? 0 : 3) }
                    }
                    .padding(.horizontal, 9).padding(.top, short ? 0 : 6)
                    .frame(width: max(0, each - 3), height: h, alignment: short ? .leading : .topLeading)
                    .modifier(DayTeamPlate(e: e, radius: min(t.radiusChip, h / 3)))
                }
                .offset(x: each * CGFloat(lane.column), y: top + 1)
            }
        }
    }

    private func focus(_ hours: ClosedRange<Int>, _ list: [TeamBoard.Entry]) -> Int {
        let from = ShotDemo.isToday(day) ? now : list.map(\.start).min()
        let h = from.map { Calendar.current.component(.hour, from: $0) - 1 } ?? hours.lowerBound
        return min(hours.upperBound, max(hours.lowerBound, h))
    }

    /// By the clock on the wall, so a day with a clock change still puts 14:00 on the 14:00 line.
    private func y(_ d: Date, _ hours: ClosedRange<Int>) -> CGFloat {
        if d >= DayPlan.bounds(day).end { return CGFloat(24 - hours.lowerBound) * Self.hour }
        let c = Calendar.current.dateComponents([.hour, .minute], from: d)
        return (CGFloat((c.hour ?? 0) - hours.lowerBound) + CGFloat(c.minute ?? 0) / 60) * Self.hour
    }
}

/// The hours stay on the left while the people scroll sideways.
private struct DayTeamHours: View {
    @ObservedObject var scroll: DayTeamScroll
    let hours: ClosedRange<Int>
    let now: CGFloat?
    let label: String
    @Environment(\.pnTheme) private var t

    var body: some View {
        ZStack(alignment: .topLeading) {
            ForEach(Array(hours), id: \.self) { h in
                let at = CGFloat(h - hours.lowerBound) * DayTimeline.hour
                if now.map({ abs($0 - at) > 14 }) ?? true {
                    Text(String(format: "%02d:00", h)).font(t.homeText(12)).monospacedDigit().foregroundStyle(PN.C.text3).offset(y: at - 8)
                }
            }
            if let n = now, n >= 0, n <= CGFloat(hours.count - 1) * DayTimeline.hour {
                Text(label).font(t.homeText(11, .semibold)).monospacedDigit().foregroundStyle(.white)
                    .padding(.horizontal, 5).frame(height: 18).background(PN.C.rec, in: RoundedRectangle(cornerRadius: 5)).offset(y: n - 9)
            }
        }
        // the frame of the lines already has their top padding in it
        .offset(y: scroll.y + DayTimeline.top)
        .accessibilityHidden(true)
    }
}

// MARK: week

struct DayTeamWeek: View {
    let day: Date
    let entries: [TeamBoard.Entry]
    let open: (Date) -> Void
    @Environment(\.pnTheme) private var t

    var body: some View {
        let days = TeamBoard.weekDays(day, entries)
        GeometryReader { g in
            let gap: CGFloat = 10, n = CGFloat(days.count)
            let each = max(124, (g.size.width - gap * (n - 1)) / n), width = each * n + gap * (n - 1)
            ScrollView(.horizontal) {
                VStack(alignment: .leading, spacing: 8) {
                    HStack(spacing: gap) { ForEach(days, id: \.self) { d in head(d).frame(width: each) } }
                    ScrollView {
                        HStack(alignment: .top, spacing: gap) {
                            ForEach(days, id: \.self) { d in
                                LazyVStack(spacing: 6) { ForEach(TeamBoard.on(d, entries)) { e in card(e) } }.frame(width: each)
                            }
                        }
                        .padding(.bottom, 12)
                    }
                    .scrollIndicators(.never)
                }
                .frame(width: width, height: g.size.height, alignment: .topLeading)
            }
            .scrollDisabled(width <= g.size.width + 0.5)
        }
    }

    private func head(_ d: Date) -> some View {
        let n = TeamBoard.on(d, entries).count
        return Button { open(d) } label: {
            HStack(spacing: 5) {
                Text(DayStrip.name(d)).font(t.homeText(14)).foregroundStyle(PN.C.text2)
                Text("\(Calendar.current.component(.day, from: d))").font(t.homeText(16, .semibold)).foregroundStyle(ShotDemo.isToday(d) ? PN.C.accent : PN.C.text)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 10).frame(height: 36).contentShape(Rectangle())
        }
        .buttonStyle(.plain).help(DayStrip.full(d) + "\n" + DayTeamMonth.count(n)).accessibilityLabel(DayStrip.full(d) + ", " + DayTeamMonth.count(n))
    }

    private func card(_ e: TeamBoard.Entry) -> some View {
        DayTeamTap(e: e) {
            VStack(alignment: .leading, spacing: 5) {
                HStack(spacing: 5) {
                    Text(HomeView.hhmm(e.start)).font(t.homeText(13)).monospacedDigit().foregroundStyle(PN.C.text2)
                    if e.isPrivate { Image(systemName: "lock.fill").font(.system(size: 10)).foregroundStyle(PN.C.text2) }
                    Spacer(minLength: 0)
                    DayAvatar(name: e.ownerName, size: 22)
                }
                Text(e.label).font(t.homeText(13, .semibold)).lineLimit(2).multilineTextAlignment(.leading).frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.horizontal, 10).padding(.vertical, 8)
            .modifier(DayTeamPlate(e: e, radius: t.radiusChip))
        }
    }
}

// MARK: month

struct DayTeamMonth: View {
    let day: Date
    let entries: [TeamBoard.Entry]
    let open: (Date) -> Void
    @Environment(\.pnTheme) private var t

    /// "1 call", "5 calls".
    static func count(_ n: Int) -> String { n == 0 ? L("day.team.none") : L("day.team.n." + TeamBoard.plural(n, lang: L10n.lang), ["n": "\(n)"]) }

    var body: some View {
        let rows = TeamBoard.monthRows(day, entries), columns = rows.first?.count ?? 5
        let byDay = Dictionary(grouping: entries) { Calendar.current.startOfDay(for: $0.start) }
        GeometryReader { g in
            let high = max(84, (g.size.height - 28 - 6 * CGFloat(rows.count)) / CGFloat(max(1, rows.count)))
            VStack(spacing: 6) {
                HStack(spacing: 6) {
                    ForEach(0..<columns, id: \.self) { i in
                        Text(rows.lazy.compactMap { $0[i] }.first.map(DayStrip.name) ?? "").font(t.homeText(13)).foregroundStyle(PN.C.text2)
                            .padding(.leading, 10).frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                .frame(height: 22).accessibilityHidden(true)
                ScrollView {
                    VStack(spacing: 6) {
                        ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                            HStack(spacing: 6) {
                                ForEach(Array(row.enumerated()), id: \.offset) { _, d in
                                    if let d { DayTeamCell(day: d, entries: byDay[Calendar.current.startOfDay(for: d)] ?? []) { open(d) } }
                                    else { Color.clear.frame(maxWidth: .infinity) }
                                }
                            }
                            .frame(height: high)
                        }
                    }
                }
                .scrollIndicators(.never)
            }
        }
    }
}

private struct DayTeamCell: View {
    let day: Date
    let entries: [TeamBoard.Entry]
    let open: () -> Void
    @State private var hover = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        let who = TeamBoard.tally(entries), text = DayTeamMonth.count(entries.count)
        Button(action: open) {
            VStack(alignment: .leading, spacing: 0) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text("\(Calendar.current.component(.day, from: day))").font(t.homeText(15, .semibold))
                        .foregroundStyle(ShotDemo.isToday(day) ? PN.C.accent : entries.isEmpty ? PN.C.text3 : PN.C.text)
                    Spacer(minLength: 0)
                    if !entries.isEmpty { Text(text).font(t.homeText(13)).foregroundStyle(PN.C.text2).lineLimit(1) }
                }
                Spacer(minLength: 0)
                HStack(spacing: -4) {
                    ForEach(who.prefix(who.count > 4 ? 3 : 4), id: \.person.id) { x in ring(DayAvatar(name: x.person.name, size: 24)) }
                    if who.count > 4 { ring(Text("+\(who.count - 3)").font(t.homeText(11, .semibold)).foregroundStyle(PN.C.text2).frame(width: 24, height: 24).background(PN.C.bg, in: Circle())) }
                }
            }
            .padding(10).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .background(entries.isEmpty ? PN.C.surface2.opacity(0.45) : hover ? PN.C.rule : PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain).onHover { hover = $0 }
        .help(([DayStrip.full(day)] + (who.isEmpty ? [text] : who.map { $0.person.name + ": \($0.n)" })).joined(separator: "\n"))
        .accessibilityLabel(DayStrip.full(day) + ", " + text)
    }

    private func ring<V: View>(_ v: V) -> some View { v.overlay(Circle().strokeBorder(PN.C.surface2, lineWidth: 1.5)) }
}
