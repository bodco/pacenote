// Calls > Team in the style Daybook: whose calls (one person, several, everyone) and a day, a week or a month of them.
// Mine | Team stands in the same place on both sides. Who, when and in which project a call was is in the hover hint.

import LiveTipsCore
import SwiftUI

/// A quiet switch of two or three words, as high as the fields next to it.
struct DaySwitch<T: Hashable>: View {
    let options: [(T, String)]
    @Binding var selection: T
    let label: String
    @Environment(\.pnTheme) private var t

    var body: some View {
        HStack(spacing: 0) {
            ForEach(options, id: \.0) { v, name in
                let on = selection == v
                Button { selection = v } label: {
                    Text(name).font(t.homeText(14, on ? .semibold : .regular)).foregroundStyle(on ? PN.C.text : PN.C.text2).lineLimit(1).fixedSize()
                        .padding(.horizontal, 14).frame(height: 36)
                        .background(on ? PN.C.bg : .clear, in: RoundedRectangle(cornerRadius: t.radiusField - 3)).contentShape(Rectangle())
                }
                .buttonStyle(.plain).accessibilityAddTraits(on ? .isSelected : [])
            }
        }
        .padding(4).background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
        .accessibilityElement(children: .contain).accessibilityLabel(label)
    }
}

/// Mine | Team; not there for someone without a team.
struct DayCallsSwitch: View {
    @AppStorage("dayCallsTeam") private var team = false
    @ObservedObject private var store = DayTeamStore.shared
    @ObservedObject private var acct = PacenoteAccount.shared
    var body: some View {
        if store.visible {
            DaySwitch(options: [(false, L("day.team.mine")), (true, L("team.tab"))], selection: $team, label: L("day.team.whose"))
        }
    }
}

/// The Calls screen: my calls or the team's.
struct DayCallsSides<Mine: View>: View {
    @ViewBuilder let mine: () -> Mine
    @AppStorage("dayCallsTeam") private var team = false
    @AppStorage("callFilterOrg") private var chosen = ""          // the side menu's organization, "" all
    @ObservedObject private var store = DayTeamStore.shared
    @ObservedObject private var acct = PacenoteAccount.shared

    var body: some View {
        Group { if team && store.visible { DayTeamView(chosen: chosen) } else { mine() } }
            .task(id: acct.me?.userID) { await store.askGuest() }
    }
}

struct DayTeamView: View {
    /// The organization of the side menu, the one that filters Mine too; "" shows the people of all of them as one team.
    let chosen: String
    @ObservedObject private var store = DayTeamStore.shared
    @ObservedObject private var acct = PacenoteAccount.shared
    @AppStorage("dayTeamSpan") private var spanName = TeamBoard.Span.day.rawValue
    @State private var tries = 0
    @Environment(\.pnTheme) private var t

    private var span: TeamBoard.Span { TeamBoard.Span(rawValue: spanName) ?? .day }
    private var orgs: [String] { TeamBoard.orgs(chosen: chosen, mine: acct.me?.orgs.map(\.id) ?? [], team: store.orgs.map(\.id)) }
    private struct Ask: Equatable { let orgs: [String]; let span: String; let from: Date; let who: Set<String>; let tries: Int }

    var body: some View {
        let picked = TeamBoard.picked(store.picked, among: store.people)
        let shown = TeamBoard.filter(store.entries, picked)
        let names = TeamBoard.shortNames(store.people)
        let orgs = orgs
        VStack(alignment: .leading, spacing: 14) {
            bar
            if store.people.count > 1 { DayTeamPeople(people: store.people, names: names, picked: picked) { store.picked = $0 } }
            if let p = store.problem {
                HStack(spacing: 12) {
                    Text(p).font(t.homeText(14)).foregroundStyle(PN.C.recText).fixedSize(horizontal: false, vertical: true)
                    HomeLink(L("day.team.again")) { tries += 1 }
                }
            }
            if store.partial { Text(L("day.team.partial")).font(t.homeText(14)).foregroundStyle(PN.C.text2) }
            ZStack(alignment: .topLeading) {
                Color.clear          // the card keeps its size when there is nothing under the bar
                if orgs.isEmpty && !store.demo { say(L("day.team.noTeam", ["org": acct.me?.org(chosen)?.name ?? ""])) } else { board(shown, picked, names) }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
        .padding(20)
        .background(PN.C.bg, in: RoundedRectangle(cornerRadius: t.radiusCard))
        .clipShape(RoundedRectangle(cornerRadius: t.radiusCard))
        .padding(.vertical, 12).padding(.trailing, 12).padding(.leading, 4)
        .background(PN.C.surface2)
        .task(id: Ask(orgs: orgs, span: spanName, from: TeamBoard.range(span, store.day).start, who: store.partial ? picked : [], tries: tries)) {
            await store.load(orgs: orgs, span: span, force: tries > 0 && store.problem != nil)
        }
        .trackScreen("team_calls", o: orgs.count == 1 ? orgs[0] : nil)
    }

    @ViewBuilder private func board(_ shown: [TeamBoard.Entry], _ picked: Set<String>, _ names: [String: String]) -> some View {
        if shown.isEmpty && store.loading {
            PNSpinner(size: 22).frame(maxWidth: .infinity, maxHeight: .infinity)
        } else if shown.isEmpty && (store.problem != nil || store.people.isEmpty) {
            if store.problem == nil { none }
        } else {
            switch span {
            case .day: DayTeamDay(day: store.day, people: store.people.filter { picked.isEmpty || picked.contains($0.id) }, names: names, entries: shown, now: ShotDemo.now)
            case .week: if shown.isEmpty { none } else { DayTeamWeek(day: store.day, entries: shown, open: openDay) }
            case .month: DayTeamMonth(day: store.day, entries: shown, open: openDay)
            }
        }
    }

    private var none: some View { say(L("day.team.none")) }
    private func say(_ s: String) -> some View { Text(s).font(t.homeText(15)).foregroundStyle(PN.C.text2).padding(.top, 8) }

    private func openDay(_ d: Date) { store.day = Calendar.current.startOfDay(for: d); spanName = TeamBoard.Span.day.rawValue }

    // MARK: the bar

    private var bar: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 12) { DayCallsSwitch(); dates; Spacer(minLength: 0); spans }
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 12) { DayCallsSwitch(); Spacer(minLength: 0); spans }
                dates
            }
        }
    }

    private var spans: some View {
        DaySwitch(options: TeamBoard.Span.allCases.map { ($0.rawValue, L("day.team." + $0.rawValue)) }, selection: $spanName, label: L("day.team.period"))
    }

    private var dates: some View {
        let r = TeamBoard.range(span, store.day), here = r.contains(ShotDemo.now) && ShotDemo.now < r.end
        return HStack(spacing: 2) {
            arrow("chevron.left", -1)
            arrow("chevron.right", 1)
            Text(title(r)).font(t.homeText(16, .semibold)).foregroundStyle(PN.C.text).lineLimit(1).fixedSize().padding(.leading, 6)
                .accessibilityAddTraits(.isHeader)
            if !here { HomeLink(L("home.today")) { store.day = Calendar.current.startOfDay(for: ShotDemo.now) }.padding(.leading, 14) }
            if store.loading && !store.entries.isEmpty { PNSpinner(size: 14).padding(.leading, 10) }
        }
        .frame(height: 44)
    }

    private func arrow(_ symbol: String, _ n: Int) -> some View {
        let name = L("day.team." + (n < 0 ? "prev." : "next.") + span.rawValue)
        return Button { store.day = TeamBoard.move(span, store.day, by: n) } label: {
            Image(systemName: symbol).font(.system(size: 13, weight: .semibold)).foregroundStyle(PN.C.text2)
                .frame(width: 32, height: 44).contentShape(Rectangle())
        }
        .buttonStyle(.plain).help(name).accessibilityLabel(name)
    }

    private func title(_ r: DateInterval) -> String {
        switch span {
        case .day: return PastCallsView.dayName(store.day)
        case .month: return DayStrip.month(r.start)
        case .week:
            let f = DateIntervalFormatter()
            f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US")
            f.dateTemplate = "dMMM"
            // the formatter puts an en dash between the dates; this app writes a hyphen
            let days = TeamBoard.weekDays(store.day, TeamBoard.filter(store.entries, TeamBoard.picked(store.picked, among: store.people)))      // the days on the screen
            return f.string(from: days.first ?? r.start, to: days.last ?? r.start).replacingOccurrences(of: "\u{2013}", with: "-")
        }
    }
}

/// A person's letters in a circle.
struct DayAvatar: View {
    let name: String
    var size: CGFloat = 24
    var ground: Color = PN.C.bg
    @Environment(\.pnTheme) private var t
    var body: some View {
        Text(DayPeople.initials(name)).font(t.homeText(size * 0.42, .semibold)).foregroundStyle(PN.C.text2).lineLimit(1).minimumScaleFactor(0.7)
            .frame(width: size, height: size).background(ground, in: Circle()).accessibilityHidden(true)
    }
}

/// Whose calls: a click takes a person in or out, nobody chosen is everyone.
struct DayTeamPeople: View {
    let people: [TeamBoard.Person]
    let names: [String: String]
    let picked: Set<String>
    let set: (Set<String>) -> Void
    @Environment(\.pnTheme) private var t

    var body: some View {
        ScrollView(.horizontal) {
            HStack(spacing: 8) {
                ForEach(people) { p in
                    let on = picked.contains(p.id)
                    Button { set(TeamBoard.toggled(picked, p.id)) } label: {
                        HStack(spacing: 7) {
                            DayAvatar(name: p.name)
                            Text(names[p.id] ?? p.name).font(t.homeText(14, on ? .semibold : .regular)).foregroundStyle(PN.C.text).lineLimit(1).fixedSize()
                        }
                        .padding(.leading, 6).padding(.trailing, 13).frame(height: DayChipLabel.height)
                        .background(on ? PN.C.accent.opacity(0.16) : PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
                        .overlay { if on { RoundedRectangle(cornerRadius: t.radiusField).strokeBorder(PN.C.accent.opacity(0.5), lineWidth: 1) } }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain).help(p.name).accessibilityLabel(p.name).accessibilityAddTraits(on ? [.isToggle, .isSelected] : .isToggle)
                }
                if !picked.isEmpty { HomeLink(L("team.f.everyone")) { set([]) }.padding(.horizontal, 6) }
            }
        }
        .scrollIndicators(.never).frame(height: DayChipLabel.height)
        .accessibilityElement(children: .contain).accessibilityLabel(L("team.sec.people"))
    }
}

extension TeamBoard.Entry {
    /// What the row says: the name of the call, or that it is private or has none.
    @MainActor var label: String { isPrivate ? L("team.private") : title.isEmpty ? L("team.untitled") : title }

    /// Who, when, the project, and what is there to open.
    @MainActor var hint: String {
        let state = callID == nil ? (end < ShotDemo.now ? L("day.team.notRecorded") : L("day.team.planned"))
            : isPrivate ? L("team.private.help") : hasNotes ? L("day.team.notes") : L("day.team.noNotes")
        let past = end < ShotDemo.now && callID != nil ? L("day.team.over") : ""      // why the plate is paler
        return [label, ownerName + ", " + HomeView.hhmm(start) + " - " + HomeView.hhmm(end), projectName,
                comments > 0 ? L("day.team.nComments", ["n": "\(comments)"]) : "", past, state].filter { !$0.isEmpty }.joined(separator: "\n")
    }
}
