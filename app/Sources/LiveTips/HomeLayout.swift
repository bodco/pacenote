import AppKit
import SwiftUI
import LiveTipsCore

// Pacenote 0.24 (R1, boards HM-Home, HS-HomeStates, HB-HomeBanners): the pieces of Home's layout, set from the
// style's tokens. One layout for every style (Classic too); only the tokens change.

/// PB-184: the role of a rounded shape, for `PNTheme.corner`.
enum PNCorner { case button, field, chip, segment, card, tile, check }

/// PB-184: a rounded rectangle whose radius never passes half its side, so Volya's 16 pt button and chip radius gives
/// a clean pill on a 28 or 32 pt control. Insetting (strokeBorder) takes the inset off the radius, as RoundedRectangle
/// does.
struct PNRoundRect: InsettableShape {
    var radius: CGFloat
    var inset: CGFloat = 0
    init(radius: CGFloat) { self.radius = radius }
    func path(in rect: CGRect) -> Path {
        let r = rect.insetBy(dx: inset, dy: inset)
        let corner = max(0, min(radius - inset, r.height / 2, r.width / 2))
        return RoundedRectangle(cornerRadius: corner).path(in: r)
    }
    func inset(by amount: CGFloat) -> PNRoundRect { var s = self; s.inset += amount; return s }
}

extension PNTheme {
    /// PB-184: the corner radius of a shared control or panel. Classic keeps the radius the call site gives; the other
    /// styles take the theme's token for the role, so Volya rounds and Roadbook and Broadsheet (tokens 0) stay square.
    /// Before, these sites wrote `style == .classic ? r : 0`, which left Volya square too.
    func corner(_ classic: CGFloat, _ role: PNCorner) -> CGFloat {
        if style == .classic { return classic }
        switch role {
        case .button: return radiusButton
        case .field: return radiusField
        case .chip: return radiusChip
        case .segment: return radiusSegment
        case .card: return radiusCard
        case .tile: return radiusTile
        case .check: return radiusCheckbox
        }
    }

    /// The text face (Classic: the system font).
    func homeText(_ size: CGFloat, _ weight: Font.Weight = .regular) -> Font {
        style == .classic ? .system(size: size, weight: weight) : font(.text, size, weight)
    }
    /// The mono face of labels, times and tags.
    func homeMono(_ size: CGFloat, _ weight: Font.Weight = .regular) -> Font {
        style == .classic ? .system(size: size, weight: weight).monospacedDigit() : font(.mono, size, weight)
    }
    /// The display face of numbers, titles and buttons.
    func homeDisplay(_ size: CGFloat, _ weight: Font.Weight = .heavy) -> Font {
        style == .classic ? .system(size: size, weight: weight == .black ? .heavy : weight) : font(.display, size, weight)
    }
    /// Weight of the big numbers (board heroW: Roadbook 800, Broadsheet 900).
    /// PB-74: Volya sets headings in Hanken Grotesk 600 and labels in 600 (Volya spec 3.5).
    var heroWeight: Font.Weight { style == .broadsheet ? .black : style == .roadbook ? .heavy : style == .volya || style == .daybook ? .semibold : .bold }
    /// Weight of the call title (board tW: Roadbook 700, Broadsheet 800).
    var titleWeight: Font.Weight { style == .broadsheet ? .heavy : style == .volya || style == .daybook ? .semibold : .bold }
    /// Weight of mono labels (board lblW: Roadbook 600, Broadsheet 400).
    var labelWeight: Font.Weight { style == .roadbook || style == .volya ? .semibold : .regular }
    /// Tracking of the big numbers in em (board numLS).
    /// PB-397: Broadsheet was -0.075 and the letters of the Black face touched; it now uses the Classic value.
    var numTrack: CGFloat { style == .broadsheet ? -0.02 : style == .classic || style == .daybook ? -0.02 : 0 }
    /// Size of a number set in the display face. PB-74 (Volya spec 4.2): no big highlighted numbers, so Volya caps
    /// every number at its bigNum (title size); the other styles keep the size the call site asks for.
    func numSize(_ size: CGFloat) -> CGFloat { style == .volya || style == .daybook ? min(size, bigNum) : size }
    /// Side padding of text on the highlight plate (board hlPad).
    var plateInset: CGFloat { hlBg != nil ? 10 : 0 }

    /// The countdown of the hero (board HM): Roadbook sets the words as large as the number on one line,
    /// Broadsheet puts a small line over a very large number, Classic the same at a quieter size.
    struct Countdown { let pre, num, unit: CGFloat; let preOwnLine: Bool }
    var countdown: Countdown {
        switch style {
        case .roadbook: return Countdown(pre: 88, num: 88, unit: 88, preOwnLine: false)
        case .broadsheet: return Countdown(pre: 20, num: 220, unit: 44, preOwnLine: true)
        case .classic: return Countdown(pre: 20, num: 96, unit: 32, preOwnLine: true)
        // PB-74 (Volya spec 4.2): no big highlighted numbers; the time is a title-sized line (display M)
        case .volya: return Countdown(pre: 20, num: 30, unit: 30, preOwnLine: true)
        case .daybook: return Countdown(pre: 15, num: 34, unit: 20, preOwnLine: true)      // the Day screen has its own hero (Daybook/)
        }
    }
}

/// The kind of a status tag: the colour of its dot and text, and the plate of "not ready".
enum HomeTag {
    case notReady, ready, rec, answer, neutral

    static func of(_ s: CallState) -> HomeTag {
        switch s {
        case .notReady, .failed, .noBrief, .notTranscribed: return .notReady
        case .ready, .recorded: return .ready
        case .live: return .rec
        case .preparing, .queued: return .answer
        }
    }

    func text(_ t: PNTheme) -> Color {
        switch self {
        case .notReady: return Color(pnHex: t.notreadyText)
        case .ready: return Color(pnHex: t.readyText)
        case .rec: return Color(pnHex: t.recText)
        case .answer: return Color(pnHex: t.answer)
        case .neutral: return Color(pnHex: t.ink2)
        }
    }
    func dot(_ t: PNTheme) -> Color {
        switch self {
        case .notReady: return Color(pnHex: t.notready)
        case .ready: return Color(pnHex: t.ready)
        case .rec: return Color(pnHex: t.rec)
        case .answer: return Color(pnHex: t.answer)
        case .neutral: return Color(pnHex: t.ink3)
        }
    }
    func plate(_ t: PNTheme) -> Color? { self == .notReady ? t.nrBg.map { Color(pnHex: $0) } : nil }
}

/// A status dot with an edge: square in Roadbook, round elsewhere (board stR).
struct HomeDot: View {
    let color: Color
    var size: CGFloat = 10
    @Environment(\.pnTheme) private var t
    var body: some View {
        RoundedRectangle(cornerRadius: t.statusSquare ? 0 : size / 2)
            .fill(color)
            .overlay(RoundedRectangle(cornerRadius: t.statusSquare ? 0 : size / 2).strokeBorder(Color(pnHex: t.edge), lineWidth: 1.5))
            .frame(width: size, height: size)
            .accessibilityHidden(true)
    }
}

/// Theme pass (19.11, prototype "soft"): the quiet tag of Later today: a small mark in the state's colour and the
/// words in ink3, the text face, as written (no capitals, no plate).
struct HomeQuietTag: View {
    let kind: HomeTag
    let text: String
    @Environment(\.pnTheme) private var t
    var body: some View {
        HStack(spacing: 6) {
            HomeDot(color: kind.dot(t), size: 7)
            Text(text).font(t.homeText(13, .medium)).foregroundStyle(PN.C.text3).lineLimit(1).fixedSize()
        }
        .accessibilityElement(children: .combine)
    }
}

/// Theme pass (19.11, prototype "btn q"): a quiet header button, no fill, a 1.5 pt line in the rule colour, text in ink2.
/// For actions that are not this meeting's (Plan a call, New call).
struct PNQuietButtonStyle: ButtonStyle {
    var height: CGFloat = 32
    @Environment(\.isEnabled) private var enabled
    @Environment(\.pnTheme) private var t
    func makeBody(configuration: Configuration) -> some View {
        let shape = PNRoundRect(radius: t.corner(7, .button))
        configuration.label
            .font(t.buttonFont)
            .tracking(t.buttonTracking)
            .textCase(t.caps ? .uppercase : nil)
            .foregroundStyle(PN.C.text2)
            .padding(.horizontal, 12).frame(height: height)
            .background(PN.C.text.opacity(configuration.isPressed ? 0.08 : 0), in: shape)
            .overlay(shape.strokeBorder(t.style == .classic ? Color.primary.opacity(0.15) : PN.C.rule, lineWidth: 1.5))
            .clipShape(shape).contentShape(shape)   // PB-184: without the clip a pill showed square ears at its sides in Volya
            .opacity(enabled ? 1 : 0.45)
    }
}

/// How long a preparation usually takes (PrepEstimate over state/spend-ledger.jsonl), read off the main thread.
enum HomePrepEstimate {
    @MainActor static func seconds() -> Int? {
        LiveStatusStore.shared.prepEstimateSeconds
    }
    /// "Prepare brief · ~40 s", or "Prepare brief" without an estimate.
    @MainActor static var label: String {
        guard let s = seconds() else { return L("home.prepareBrief") }
        let (n, min) = PrepEstimate.rounded(s)
        return L("home.prepareBrief.est", ["t": L(min ? "home.est.min" : "home.est.sec", ["n": "\(n)"])])
    }
}

/// The status tag of a row (board TAG), or the big status line of the hero (board BIG) with its explanation.
struct HomeTagView: View {
    let kind: HomeTag
    let text: String
    var big = false
    var sub = ""
    @Environment(\.pnTheme) private var t

    var body: some View {
        let plate = kind.plate(t)
        HStack(spacing: big ? 8 : 6) {
            HomeDot(color: kind.dot(t), size: big ? 12 : 10)
            Text(big ? t.cased(text) : (t.caps ? text.uppercased() : text))
                .font(big ? t.homeDisplay(20, .heavy) : t.homeMono(11, .semibold))
                .tracking(big && t.style != .classic ? t.bTrack * 20 : 0)
                .foregroundStyle(kind.text(t))
                .padding(.horizontal, plate == nil ? 0 : 5)
                .background(plate ?? .clear, in: RoundedRectangle(cornerRadius: t.radiusChip))   // PB-74: round in Volya and Daybook (the others have 0)
                .lineLimit(1).fixedSize()
            if big && !sub.isEmpty {
                Text(sub).font(t.homeText(15)).foregroundStyle(PN.C.text2).lineLimit(2)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

/// The mono line over a block: date, times, project, meeting app (board LBL).
struct HomeMeta: View {
    let text: String
    @Environment(\.pnTheme) private var t
    var body: some View {
        Text(t.caps ? text.uppercased() : text)
            .font(t.homeMono(12, t.labelWeight))
            .tracking(t.style == .classic ? 0 : t.lblTrack * 12)
            .foregroundStyle(PN.C.text3)
            .lineLimit(2)
    }
}

/// A text link in the link colour (board LINK).
struct HomeLink: View {
    let title: String
    var size: CGFloat = 14
    var color: Color? = nil
    let run: () -> Void
    @Environment(\.pnTheme) private var t
    @Environment(\.pageDay) private var day
    init(_ title: String, size: CGFloat = 14, color: Color? = nil, run: @escaping () -> Void) {
        self.title = title; self.size = size; self.color = color; self.run = run
    }
    var body: some View {
        Button(action: run) {
            Text(title).font(t.homeText(size, .semibold)).foregroundStyle(color ?? (day == nil ? PN.C.accent : PN.C.text2)).underline(t.style != .classic && t.style != .daybook)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

/// The bordered button of the boards (BTNS): no fill, a 1.5 pt line in ruleStrong, the display face.
/// 32 pt in the header, 40 pt in the short hero, 48 pt next to the big button.
struct PNOutlineButtonStyle: ButtonStyle {
    var height: CGFloat = 32
    @Environment(\.isEnabled) private var enabled
    @Environment(\.pnTheme) private var t
    @Environment(\.pageDay) private var day
    func makeBody(configuration: Configuration) -> some View {
        if day != nil { quiet(configuration) } else { framed(configuration) }
    }

    /// Daybook's page of a past call: a plate without a line; 40 pt next to a field, 32 pt in a row.
    private func quiet(_ configuration: Configuration) -> some View {
        let shape = RoundedRectangle(cornerRadius: t.radiusButton)
        return configuration.label.font(t.homeText(14, .semibold)).foregroundStyle(PN.C.text).lineLimit(1)
            .padding(.horizontal, 14).frame(height: height < 32 ? 32 : 40)
            .background(PN.C.rule.opacity(configuration.isPressed ? 0.7 : 1), in: shape).contentShape(shape)
            .opacity(enabled ? 1 : 0.45)
    }

    private func framed(_ configuration: Configuration) -> some View {
        let big = height >= 44
        let shape = PNRoundRect(radius: t.corner((big ? 12 : 7), .button))
        return configuration.label
            .font(big ? t.heroFont : t.buttonFont)
            .tracking(t.style == .classic ? 0 : t.bTrack * (big ? t.bigBtn : t.bSize))
            .textCase(t.caps ? .uppercase : nil)
            .foregroundStyle(PN.C.text)
            .padding(.horizontal, big ? 20 : 12).frame(height: height)
            .background(PN.C.text.opacity(configuration.isPressed ? 0.08 : 0), in: shape)
            .overlay(shape.strokeBorder(t.style == .classic ? Color.primary.opacity(0.22) : PN.C.ruleStrong, lineWidth: t.style == .classic ? 1 : 1.5))
            .clipShape(shape).contentShape(shape)   // PB-184: without the clip a pill showed square ears at its sides in Volya
            .opacity(enabled ? 1 : 0.45)
    }
}

/// The main button at a height other than 48 (the short hero of HB: 40 pt).
struct PNSolidButtonStyle: ButtonStyle {
    var height: CGFloat = 40
    @Environment(\.isEnabled) private var enabled
    @Environment(\.pnTheme) private var t
    func makeBody(configuration: Configuration) -> some View {
        let shape = PNRoundRect(radius: t.corner(9, .button))
        configuration.label
            .font(t.buttonFont).tracking(t.buttonTracking).textCase(t.caps ? .uppercase : nil)
            .foregroundStyle(PN.C.onAccent)
            .padding(.horizontal, 20).frame(height: height)
            .background(PN.C.accentFill.opacity(enabled ? (configuration.isPressed ? 0.85 : 1) : 0.4), in: shape)
            .overlay(shape.strokeBorder(t.framedAccent ? PN.C.actEdge.opacity(enabled ? 1 : 0.4) : Color.clear, lineWidth: 2))
            .contentShape(shape)
    }
}

/// The face of a filter menu (board FIELD): a 1.5 pt frame in the field colour, mono text.
struct HomeField: View {
    let text: String
    var height: CGFloat = 30
    @Environment(\.pnTheme) private var t
    var body: some View {
        Text((t.caps ? text.uppercased() : text) + " ▾")
            .font(t.homeMono(12, .semibold))
            .foregroundStyle(PN.C.text)
            .lineLimit(1)
            .padding(.horizontal, 10).frame(height: height)
            .overlay(PNRoundRect(radius: t.corner(6, .field)).strokeBorder(t.style == .classic ? Color.primary.opacity(0.22) : PN.C.field, lineWidth: 1.5))
            .contentShape(Rectangle())
    }
}

/// A 32 pt icon button of the header in ink2.
struct HomeIconButton: View {
    let symbol: String
    let label: String
    let run: () -> Void
    var body: some View {
        Button(action: run) {
            Image(systemName: symbol).font(PN.sys(15, .medium)).foregroundStyle(PN.C.text2)
                .frame(width: 32, height: 32).contentShape(Rectangle())
        }
        .buttonStyle(.plain).help(label).accessibilityLabel(label)
    }
}

/// Text on a plate when a fill is given; otherwise plain text. Theme pass (19.11, owner): on Home the yellow fill is the
/// main button's only, so the countdown and the big words no longer sit on the highlight plate.
struct HomePlate: View {
    let text: String
    let font: Font
    var tracking: CGFloat = 0
    var fill: Color? = nil
    var ink: Color? = nil
    @Environment(\.pnTheme) private var t
    var body: some View {
        Text(text).font(font).tracking(tracking)
            .foregroundStyle(ink ?? PN.C.text)
            .padding(.horizontal, fill == nil ? 0 : 8)
            .background(fill ?? .clear)
    }
}

/// The problems pill of the header (board HB, row 2): it takes the place of "AI ok" when something needs the PM.
struct HomeProblemPill: View {
    let text: String
    @Environment(\.pnTheme) private var t
    var body: some View {
        HStack(spacing: 6) {
            HomeDot(color: PN.C.notready, size: 8)
            Text(t.caps ? text.uppercased() : text).lineLimit(1)
        }
        .font(t.homeMono(12, .semibold))
        .foregroundStyle(PN.C.notreadyText)
        .padding(.horizontal, 10).frame(height: 28)
        // PB-74: a status pill, round in Volya (radiusChip), square in Roadbook and Broadsheet (their radiusChip is 0)
        .background(PN.C.notreadyPlate, in: RoundedRectangle(cornerRadius: t.style == .classic ? 14 : t.radiusChip))
        .overlay(RoundedRectangle(cornerRadius: t.style == .classic ? 14 : t.radiusChip).strokeBorder(PN.C.notready, lineWidth: 1.5))
        .contentShape(Rectangle())
    }
}

/// "AI ok" in the header (board HM): a dot and a word; a click opens the limits of the AIs the jobs use.
struct HomeAIStatus: View {
    @ObservedObject var m = AIStatusModel.shared
    @State var open = false
    @Environment(\.pnTheme) private var t
    var body: some View {
        let dot: Color = m.level == .out ? PN.C.rec : m.level == .warn ? PN.C.notready : PN.C.ready
        let word = L(m.level == .out ? "home.ai.out" : m.level == .warn ? "home.ai.warn" : "home.ai.ok")
        Group {
            if t.style == .volya { volyaTrigger }      // PB-77: Volya/VolyaNotices.swift; the popover and the refresh stay here
            else {
                Button { open.toggle() } label: {
                    HStack(spacing: 6) {
                        HomeDot(color: dot)
                        Text(t.caps ? word.uppercased() : word).font(t.homeMono(12, .semibold)).foregroundStyle(PN.C.text2).lineLimit(1)
                    }
                    .frame(height: 32).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
        .help(m.title).accessibilityLabel(m.title)
        .popover(isPresented: $open, arrowEdge: .bottom) { AIStatusList(m: m).frame(width: 380) }
        .onChange(of: open) { if open { AIUsageProbe.shared.popoverOpened() } }
        .onAppear { m.refresh(force: true) }
        .periodicTick("ai_status_home", every: 5) { m.refresh() }
    }
}

/// One Home banner (board HB, row 1): a soft band with a 4 pt edge in the colour of its kind, a square icon,
/// a title and a line under it, "later" as a link and one main button. Banners stack over the hero.
struct HomeBanner: View {
    let icon: String
    let title: String
    let sub: String
    let edge: Color
    let iconFill: Color
    let iconInk: Color
    var problem: String? = nil
    var extra: (String, () -> Void)? = nil
    var later: (String, () -> Void)? = nil
    let go: String
    var goDisabled = false
    /// The button's work is running (the update downloads or installs): a spinner next to its label.
    var busy = false
    let run: () -> Void
    @Environment(\.pnTheme) private var t

    private var iconView: some View {
        Text(icon).font(t.homeDisplay(16, .heavy)).foregroundStyle(iconInk)
            .frame(width: 30, height: 30)
            .background(iconFill, in: RoundedRectangle(cornerRadius: t.style == .daybook ? t.radiusTile : t.statusSquare || t.style != .classic ? 0 : 15))
            .accessibilityHidden(true)
    }

    /// PB-435: the least width the words get beside the buttons (a few words a line); with less room the buttons go under the words.
    static let wordsMinWidth: CGFloat = 200

    /// The words; every line wraps by words.
    private var words: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(title).font(t.homeText(16, .semibold)).foregroundStyle(PN.C.text).fixedSize(horizontal: false, vertical: true)
            if !sub.isEmpty { Text(sub).font(t.homeText(13)).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true) }
            if let p = problem { Text(p).font(t.homeText(13)).foregroundStyle(PN.C.notreadyText).fixedSize(horizontal: false, vertical: true) }
        }
    }

    @ViewBuilder private var actionItems: some View {
        if let e = extra { HomeLink(e.0, size: 14, color: PN.C.text2, run: e.1) }
        if let l = later { HomeLink(l.0, size: 14, color: PN.C.text2, run: l.1) }
        Button(action: run) {
            HStack(spacing: 8) {
                if busy { PNSpinner(size: 14, line: PN.C.onAccent, track: PN.C.onAccent.opacity(0.3)) }
                Text(go)
            }
        }
        .buttonStyle(.pnPrimary).disabled(goDisabled).fixedSize()
    }

    /// PB-435: in a narrow window (the smallest is 648 pt, the form about 320) the words used to share the row with the links and the
    /// button and shrank to a letter or two per line. Now the row stays one line only while the words keep `wordsMinWidth` (long titles
    /// and subs wrap beside the buttons as before); otherwise the buttons go under the words.
    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .center, spacing: 14) {
                iconView
                words.frame(minWidth: Self.wordsMinWidth, idealWidth: Self.wordsMinWidth, maxWidth: .infinity, alignment: .leading)
                    .padding(.trailing, 8)
                HStack(spacing: 14) { actionItems }.fixedSize()
            }
            HStack(alignment: .top, spacing: 14) {
                iconView
                VStack(alignment: .leading, spacing: 10) {
                    words
                    FlowLayout(spacing: 14, lineSpacing: 8) { actionItems }
                }
            }
        }
        .padding(.horizontal, 16).padding(.vertical, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(PN.C.surface2)
        .overlay(alignment: .leading) { Rectangle().fill(edge).frame(width: 4) }
        .clipShape(PNRoundRect(radius: t.corner(8, .card)))
        .accessibilityElement(children: .contain)
    }
}

/// A Recent calls row (board HM): the date, the title with what came out of the call, the state of its notes.
struct HomeRecentRow: View {
    let r: CallHistory.Record
    var onHide: () -> Void
    @ObservedObject private var outcomes = OutcomeCache.shared
    @ObservedObject private var kept = ServerCallFacts.shared      // PB-122-int-G
    @ObservedObject private var seriesStore = CallSeriesStore.shared
    @Environment(\.pnTheme) private var t

    /// What a row says (shared with the Volya layout): the state of its notes, its word and the line under the title.
    @MainActor static func facts(_ r: CallHistory.Record) -> (kind: HomeTag, tag: String, sub: String) {
        let transcribed = (r.lines ?? 1) > 0
        let notes = transcribed && (RecentCard.summary(r.file) != nil || ServerCallFacts.shared.known(r.file)?.notes == true)      // PB-122-int-G: kept for a wiped server call
        let kind: HomeTag = !transcribed ? .notReady : notes ? .ready : .neutral
        let tag = L(!transcribed ? "home.tag.notTranscribed" : notes ? "home.tag.notesReady" : "home.tag.transcriptOnly")
        let mins = r.minutes.map { L("call.page.minutes", ["n": "\(max(1, Int($0.rounded())))"]) } ?? ""
        let sub = [r.project, mins, RecentCard.counts(OutcomeCache.shared.outcome(r.file), kept: ServerCallFacts.shared.known(r.file))].filter { !$0.isEmpty }.joined(separator: " · ")
        return (kind, tag, sub)
    }

    var body: some View {
        let (kind, tag, sub) = Self.facts(r)
        Button { CallPageWindow.show(file: r.file) } label: {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Text(Self.day(r.start)).font(t.homeMono(12)).foregroundStyle(PN.C.text3).frame(width: 86, alignment: .leading)
                VStack(alignment: .leading, spacing: 1) {
                    HStack(spacing: 6) {
                        Text(r.title).font(t.homeText(16, .semibold)).foregroundStyle(PN.C.text).lineLimit(1)
                        if let src = r.source {
                            Text(L(src == "link" ? "tr.mark.link" : "tr.mark.file")).font(t.homeMono(10, .semibold)).foregroundStyle(PN.C.text2)
                                .padding(.horizontal, 4).background(PN.C.surface2)
                        }
                    }
                    if !sub.isEmpty { Text(sub).font(t.homeText(13)).foregroundStyle(PN.C.text2).lineLimit(1) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                HomeTagView(kind: kind, text: tag)
            }
            .padding(.vertical, 10)
            .overlay(alignment: .top) { Rectangle().fill(PN.C.rule).frame(height: 1) }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(L("home.recent.help.page"))
        .contextMenu { Self.menuItems(r, onHide: onHide) }
    }

    /// The row's context menu (shared with the Volya layout).
    @ViewBuilder static func menuItems(_ r: CallHistory.Record, onHide: @escaping () -> Void) -> some View {
        let series = CallPageView.series(of: r).count
        if let u = r.notionURL.flatMap({ URL(string: $0) }) { Button(L("home.recent.notion")) { NSWorkspace.shared.open(u) } }
        Button(L("home.recent.transcript")) { TranscriptWindow.show(file: r.file) }
        Button(L("call.page.followup")) { FollowUpWindow.show(file: r.file) }
        if series > 1 { Button(L("call.page.series", ["n": "\(series)"])) { SeriesWindow.show(record: r) } }
        Button(L("home.recent.finder")) { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: r.file)]) }
        Button(L("reassign.menu")) { ReassignPanel.show(file: r.file) }
        Divider()
        Button(L("home.recent.hide"), action: onHide)
        Button(L("call.delete.menu")) { DeleteCallPanel.show(file: r.file) }      // PB-6 T10a
    }

    /// "Mon 16 Nov"
    static func day(_ d: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US")
        f.setLocalizedDateFormatFromTemplate("EEEdMMM")
        return f.string(from: d)
    }
}

/// PB-163: a call that was scheduled and never started. Its time window is over, so it is no longer Up next; it waits here
/// as Missed, not recorded (no notes). Click: its call page. The menu opens it or deletes it.
struct MissedCallRow: View {
    let m: StartCallModel
    @Environment(\.pnTheme) private var t

    var body: some View {
        Button { UpcomingPages.open(m) } label: {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Text(HomeRecentRow.day(m.callDate)).font(t.homeMono(12)).foregroundStyle(PN.C.text3).frame(width: 86, alignment: .leading)
                VStack(alignment: .leading, spacing: 1) {
                    Text(m.effectiveTitle).font(t.homeText(16, .semibold)).foregroundStyle(PN.C.text).lineLimit(1)
                    Text(L("home.missed.sub")).font(t.homeText(13)).foregroundStyle(PN.C.text2).lineLimit(1)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                HomeTagView(kind: .notReady, text: L("home.tag.missed"))
            }
            .padding(.vertical, 10)
            .overlay(alignment: .top) { Rectangle().fill(PN.C.rule).frame(height: 1) }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(L("home.missed.help"))
        .contextMenu {
            Button(L("home.missed.open")) { UpcomingPages.open(m) }
            Divider()
            Button(L("home.missed.delete")) { UpNext.shared.remove(m) }
        }
    }
}

/// One row of a key and a value under This week (board HM: AI spend, account limits, not transcribed yet).
struct HomeFactRow<V: View>: View {
    let key: String
    @ViewBuilder let value: () -> V
    @Environment(\.pnTheme) private var t
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Text(key).font(t.homeText(15)).foregroundStyle(PN.C.text).frame(maxWidth: .infinity, alignment: .leading)
            value()
        }
        .padding(.vertical, 10)
        .overlay(alignment: .top) { Rectangle().fill(PN.C.rule).frame(height: 1) }
    }
}
