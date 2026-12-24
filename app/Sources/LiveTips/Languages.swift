import LiveTipsCore
import SwiftUI

/// Languages the speech model (Whisper) knows, for the call's language choice (2026-10-27, owner:
/// English and Ukrainian on top, then every language with a search, several at once).
enum Languages {
    static let top = ["en", "uk"]
    /// PB-381: the list lives in LiveTipsCore (CallLanguage.all), so the core's rules and CoreChecks see the same languages.
    static let all: [(code: String, name: String)] = CallLanguage.all
    static func englishName(_ code: String) -> String { all.first { $0.code == code }?.name ?? code }
    /// The language name in the interface language (macOS knows them all), English as the fallback.
    /// Each name is looked up once per interface language: the lists and their search ask for all of them on every key press.
    static func name(_ code: String) -> String {
        let ui = L10n.lang, key = ui + ":" + code
        if let known = namesLock.withLock({ knownNames[key] }) { return known }
        var out = englishName(code)
        if ui != "en", let n = Locale(identifier: ui).localizedString(forLanguageCode: code), !n.isEmpty {
            out = n.prefix(1).uppercased() + String(n.dropFirst())
        }
        namesLock.withLock { knownNames[key] = out }
        return out
    }
    private static let namesLock = NSLock()
    nonisolated(unsafe) private static var knownNames: [String: String] = [:]
    static func label(_ codes: [String]) -> String {
        guard !codes.isEmpty else { return L("lang.choose") }
        if codes.count > 2 { return L("lang.more", ["name": name(codes[0]), "n": "\(codes.count - 1)"]) }
        return codes.map(name).joined(separator: " + ")
    }
}

/// Search and tick one or more languages, five at most; the first ticked is the main one. One language = the
/// transcript is written in it (other languages come out translated); several = each as spoken.
struct LanguagePicker: View {
    @Binding var codes: [String]
    @State private var q = ""
    @State private var top = Languages.top       // with the languages of the projects and the last used ones, once open
    @Environment(\.pnTheme) private var t

    private var day: Bool { t.style == .daybook }

    private var rest: [String] {
        guard !q.isEmpty else { return Languages.all.map(\.code).filter { !top.contains($0) } }
        let s = q.lowercased()
        return Languages.all.filter { l in l.name.lowercased().contains(s) || Languages.name(l.code).lowercased().contains(s) }.map(\.code)
    }

    private var note: String {
        if CallLanguagePick.full(codes) { return L("lang.max", ["n": "\(CallLanguagePick.maxLanguages)"]) }
        return codes.count == 1 ? L("lang.one", ["name": Languages.name(codes[0])]) : L("lang.several")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: day ? 10 : 6) {
            search
            ScrollView {
                VStack(alignment: .leading, spacing: 1) {
                    if q.isEmpty {
                        ForEach(top, id: \.self) { c in row(c) }
                        Divider().padding(.vertical, 4)
                    }
                    ForEach(rest, id: \.self) { c in row(c) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            Text(note).font(day ? t.homeText(13) : PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        }
        .padding(day ? 16 : 12).frame(width: day ? 330 : 300, height: day ? 430 : 380)
        .popoverInk()
        .onAppear { top = Languages.suggested(including: codes) }
    }

    @ViewBuilder private var search: some View {
        let field = TextField("", text: $q, prompt: Text(L("lang.findALanguage"))).accessibilityLabel(L("lang.findALanguage"))
        if day { field.dayField() } else { field.textFieldStyle(.roundedBorder) }
    }

    private func row(_ code: String) -> some View {
        let on = codes.contains(code)
        let shut = !on && CallLanguagePick.full(codes)
        return HStack(spacing: 8) {
            Button { codes = CallLanguagePick.toggle(code, in: codes) } label: {
                HStack(spacing: 8) {
                    Image(systemName: on ? "checkmark.square.fill" : "square").foregroundStyle(tick(on))
                    Text(Languages.name(code)).font(day ? t.homeText(15) : nil)
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, 6).padding(.vertical, day ? 6 : 4).contentShape(Rectangle())
            }
            .buttonStyle(.plain).disabled(shut).opacity(shut ? 0.45 : 1).accessibilityAddTraits(on ? .isSelected : [])
            if on && codes.count > 1 { place(code) }
        }
    }

    private func tick(_ on: Bool) -> Color { on ? (day ? PN.C.text : Color.accentColor) : Color.secondary }

    @ViewBuilder private func place(_ code: String) -> some View {
        let f = day ? t.homeText(13) : PN.Font.caption
        if codes.first == code { Text(L("lang.main")).font(f).foregroundStyle(PN.C.text3).padding(.trailing, 6) }
        else {
            Button { codes = CallLanguagePick.main(code, in: codes) } label: {
                Text(L("lang.makeMain")).font(f).foregroundStyle(PN.C.text2).padding(.trailing, 6).contentShape(Rectangle())
            }
            .buttonStyle(.plain).accessibilityLabel(L("lang.makeMain") + ": " + Languages.name(code))
        }
    }
}

/// PB-381 (owner 24.12): one language from the whole list, for what is written in one language (the brief, the project
/// and client language): search, the call's languages on top, then the person's recent ones, then every other language.
struct LanguageOnePicker: View {
    let code: String
    let call: [String]
    /// A first row for "no language of its own" (the client language "same as the project"); nil: no such row.
    var empty: String? = nil
    let pick: (String) -> Void
    @State private var q = ""
    @Environment(\.pnTheme) private var t

    private var day: Bool { t.style == .daybook }

    private var order: (top: [String], rest: [String]) {
        CallLanguage.singleChoiceOrder(call: call, recent: Languages.recent())
    }

    private var found: [String] {
        let s = q.lowercased()
        return Languages.all.filter { l in l.name.lowercased().contains(s) || Languages.name(l.code).lowercased().contains(s) || l.code == s }.map(\.code)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: day ? 10 : 6) {
            search
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 1) {
                    if q.isEmpty {
                        if let empty { row("", empty) }
                        ForEach(order.top, id: \.self) { c in row(c, Languages.name(c)) }
                        if !order.top.isEmpty || empty != nil { Divider().padding(.vertical, 4) }
                        ForEach(order.rest, id: \.self) { c in row(c, Languages.name(c)) }
                    } else {
                        ForEach(found, id: \.self) { c in row(c, Languages.name(c)) }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .padding(day ? 16 : 12).frame(width: day ? 330 : 300, height: day ? 430 : 380)
    }

    @ViewBuilder private var search: some View {
        let field = TextField("", text: $q, prompt: Text(L("lang.findALanguage"))).accessibilityLabel(L("lang.findALanguage"))
        if day { field.dayField() } else { field.textFieldStyle(.roundedBorder) }
    }

    private func row(_ c: String, _ name: String) -> some View {
        let on = c == code
        return Button { pick(c); if !c.isEmpty { Languages.rememberOne(c) } } label: {
            HStack(spacing: 8) {
                Image(systemName: "checkmark").opacity(on ? 1 : 0).foregroundStyle(day ? PN.C.text : Color.accentColor)
                Text(name).font(day ? t.homeText(15) : nil)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 6).padding(.vertical, day ? 6 : 4).contentShape(Rectangle())
        }
        .buttonStyle(.plain).accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// PB-381: the current language as a chip (Daybook) or a pop-up button; a click opens LanguageOnePicker.
struct LanguageOneButton: View {
    let code: String
    let call: [String]
    let label: String
    var empty: String? = nil
    let pick: (String) -> Void
    @State private var open = false
    @Environment(\.pnTheme) private var t

    private var text: String { code.isEmpty ? (empty ?? L("lang.choose")) : Languages.name(code) }

    var body: some View {
        Button { open = true } label: {
            if t.style == .daybook { DayChipLabel(text: text, menu: true) }
            else {
                HStack(spacing: 5) {
                    Text(text)
                    Image(systemName: "chevron.down").font(.system(size: 9, weight: .semibold)).foregroundStyle(PN.C.text3)
                }
                .padding(.horizontal, 8).padding(.vertical, 4)
                .background(RoundedRectangle(cornerRadius: LT.radius).fill(PN.C.surface2)).contentShape(Rectangle())
            }
        }
        .buttonStyle(.plain).fixedSize()
        .help(label).accessibilityLabel(label + ": " + text)
        .popover(isPresented: $open, arrowEdge: .bottom) {
            LanguageOnePicker(code: code, call: call, empty: empty) { pick($0); open = false }
        }
    }
}

/// A choice in Start call: icon, current value, chevron; all the same width and colour (owner 2026-10-27).
struct ChoicePill<Content: View>: View {
    let symbol: String
    let label: String
    let help: String
    @ViewBuilder var content: (_ close: @escaping () -> Void) -> Content
    @State private var open = false

    var body: some View {
        Button { open = true } label: {
            HStack(spacing: 6) {
                Image(systemName: symbol).foregroundStyle(Color.accentColor).frame(width: 18)
                Text(label).lineLimit(1).truncationMode(.tail)
                Spacer(minLength: 4)
                Image(systemName: "chevron.down").font(PN.Font.caption.weight(.semibold)).foregroundStyle(Color.accentColor)
            }
            .padding(.horizontal, 10).padding(.vertical, 8)
            .frame(maxWidth: .infinity)
            .background(RoundedRectangle(cornerRadius: LT.radius).fill(Color.accentColor.opacity(0.10)))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(help)
        .popover(isPresented: $open, arrowEdge: .bottom) { content({ open = false }) }
    }
}

/// A short list of options inside a ChoicePill popover.
struct OptionList: View {
    let options: [(tag: String, label: String, hint: String)]
    @Binding var selection: String
    var close: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            ForEach(options, id: \.tag) { o in
                Button { selection = o.tag; close() } label: {
                    HStack(alignment: .top, spacing: 8) {
                        Image(systemName: "checkmark").opacity(selection == o.tag ? 1 : 0).foregroundStyle(Color.accentColor)
                        VStack(alignment: .leading, spacing: 1) {
                            Text(o.label)
                            if !o.hint.isEmpty { Text(o.hint).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true) }
                        }
                        Spacer()
                    }
                    .padding(.horizontal, 6).padding(.vertical, 5).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
        .padding(10).frame(width: 300)
    }
}

// MARK: - 0.8.7 (G4, J2): short language choices

extension Languages {
    private static let recentKey = "recentCallLangs"

    /// The languages to offer first: English and Ukrainian, the languages of the PM's projects, the last 3 used.
    @MainActor
    static func suggested(including current: [String] = []) -> [String] {
        let reg = ProjectRegistry.load(from: AppPaths.projects)
        let fromProjects = reg.projects.filter { $0.status != "archived" }.flatMap { $0.defaultLanguage.split(separator: "+").map(String.init) }
        let recent = UserDefaults.standard.stringArray(forKey: recentKey) ?? []
        var seen = Set<String>(), out: [String] = []
        for c in top + fromProjects + recent + current where all.contains(where: { $0.code == c }) && seen.insert(c).inserted { out.append(c) }
        return out
    }

    /// Keeps the last 3 languages chosen (newest first).
    static func remember(_ codes: [String]) {
        var r = UserDefaults.standard.stringArray(forKey: recentKey) ?? []
        for c in codes.reversed() { r.removeAll { $0 == c }; r.insert(c, at: 0) }
        UserDefaults.standard.set(Array(r.prefix(3)), forKey: recentKey)
    }

    static func toggle(_ code: String, in codes: [String]) -> [String] { CallLanguagePick.toggle(code, in: codes) }

    /// PB-381: the languages the person picked last (newest first), for a one-language choice.
    static func recent() -> [String] { UserDefaults.standard.stringArray(forKey: recentKey) ?? [] }

    /// PB-381: a one-language pick counts as recent too.
    static func rememberOne(_ code: String) { remember([code]) }
}

/// 0.8.7 (J2): the language as a row of chips (the suggested languages) plus "More…", a popover with search.
struct LanguageChips: View {
    @Binding var codes: [String]
    @State private var more = false

    var body: some View {
        let list = Languages.suggested(including: codes)
        HStack(spacing: 6) {
            ForEach(list, id: \.self) { c in
                let on = codes.contains(c)
                Button { codes = Languages.toggle(c, in: codes); Languages.remember(codes) } label: {
                    HStack(spacing: 4) {
                        if on { Image(systemName: "checkmark").font(.caption2.weight(.bold)) }
                        Text(Languages.name(c))
                    }
                    .font(PN.Font.caption.weight(on ? .semibold : .regular))
                    .foregroundStyle(on ? PN.C.accent : PN.C.text2)
                    .padding(.horizontal, 9).padding(.vertical, 4)
                    .background(Capsule().fill(on ? PN.C.accent.opacity(0.14) : PN.C.surface2))
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(on ? .isSelected : [])
            }
            Button(L("lang.moreButton")) { more = true }.buttonStyle(.pnTertiary)
                .popover(isPresented: $more, arrowEdge: .bottom) {
                    LanguagePicker(codes: Binding(get: { codes }, set: { codes = $0; Languages.remember($0) }))
                }
        }
    }
}

/// 0.8.7 (G4): the language as a pop-up: the suggested languages with ticks, then "More…" with search.
struct LanguageMenu: View {
    @Binding var codes: [String]
    @State private var more = false

    var body: some View {
        AppMenu(name: L("lang.callLanguage"), arrow: true) {
            ForEach(Languages.suggested(including: codes), id: \.self) { c in
                Toggle(Languages.name(c), isOn: Binding(get: { codes.contains(c) }, set: { _ in
                    codes = Languages.toggle(c, in: codes); Languages.remember(codes) }))
            }
            Divider()
            Button(L("lang.moreButton")) { more = true }
        } label: { Text(Languages.label(codes)) }
        .menuStyle(.borderlessButton).fixedSize()
        .popover(isPresented: $more, arrowEdge: .bottom) {
            LanguagePicker(codes: Binding(get: { codes }, set: { codes = $0; Languages.remember($0) }))
        }
    }
}

// MARK: - before the start (Daybook, 23.12.2026): the call's languages, why these, and a pick

extension StartCallModel {
    /// A pick by hand for this call.
    func pickLanguages(_ codes: [String]) {
        guard let v = CallLanguageDefaults.clean(codes.joined(separator: "+")) else { return }
        language = v; languageTouched = true; languagePicked = true
        Languages.remember(CallLanguageDefaults.codes(v))
        UpNext.shared.touch(self)
    }

    /// The languages in full and where they were chosen.
    var languageHint: String {
        let r = rememberedLanguage
        let newer = r?.at.map { $0 > languageAt } ?? false
        let series = !title.isEmpty && SeriesMemory.shared.lookup(seriesKey: seriesKey, title: title) != nil
        let from = CallLanguagePick.source(picked: languagePicked, saved: UpNext.shared.contains(self), series: series, tipsNewer: newer,
                                           tipsKnown: r != nil, settings: AppConfigStore.shared.config.callLanguage)
        let names = startLanguages.map(Languages.name).joined(separator: ", ")
        return L("lang.help", ["names": names]) + "\n" + L("lang.from." + from.rawValue)
    }
}

/// The languages a call would start with, for a call of the calendar too: its setup is made once, off the body, and saved
/// only when the PM picks something.
struct CallLanguageHost<Content: View>: View {
    let event: CalendarService.CalEvent?
    let model: StartCallModel?
    @ViewBuilder let content: (_ codes: [String], _ hint: String, _ pick: @escaping ([String]) -> Void) -> Content
    @State private var draft: StartCallModel?

    private var shown: StartCallModel? {
        if let model { return model }
        guard let d = draft, let e = event, e.has(d.calEventID) else { return nil }
        return d
    }

    var body: some View {
        Group {
            if let m = shown { CallLanguageOf(model: m, pick: pick, content: content) }
            else { content(TranscribeLanguages.defaults(settings: AppConfigStore.shared.config.callLanguage), "", pick) }
        }
        .task(id: event?.id) {
            guard model == nil, let e = event else { return }
            let m = StartCallModel()
            m.applyEvent(e, scanDisk: false)
            draft = m
        }
    }

    private func pick(_ codes: [String]) {
        if let model { model.pickLanguages(codes); return }
        guard event != nil else { return }
        let m = AheadCall(id: "", event: event, model: nil, start: Date()).setup()
        m.pickLanguages(codes)
        UpNext.shared.save(m)
        draft = m
    }
}

private struct CallLanguageOf<Content: View>: View {
    @ObservedObject var model: StartCallModel
    let pick: ([String]) -> Void
    @ViewBuilder let content: (_ codes: [String], _ hint: String, _ pick: @escaping ([String]) -> Void) -> Content
    var body: some View { content(model.startLanguages, model.languageHint, pick) }
}

/// The languages on the coloured head of a call: a click opens the whole list.
struct DayLanguageButton: View {
    let codes: [String]
    let hint: String
    let pick: ([String]) -> Void
    @State private var open = false
    @Environment(\.dayTight) private var tight

    var body: some View {
        Button { open = true } label: {
            HStack(spacing: 7) {
                Text(tight ? CallLanguagePick.short(codes) : Languages.label(codes))
                Image(systemName: "chevron.down").font(.system(size: 11, weight: .semibold))
            }
        }
        .buttonStyle(DayHeroButtonStyle())
        .help(hint)
        .accessibilityLabel(L("lang.callLanguage") + ": " + codes.map(Languages.name).joined(separator: ", "))
        .popover(isPresented: $open, arrowEdge: .bottom) { LanguagePicker(codes: Binding(get: { codes }, set: pick)) }
    }
}

/// The languages of the next call in the menu bar. A menu and not a popover: the panel closes when another window takes the keyboard.
struct CallLanguageRow: View {
    let ahead: AheadCall
    @State private var top = Languages.top

    var body: some View {
        CallLanguageHost(event: ahead.event, model: ahead.model) { codes, hint, pick in
            AppMenu(name: L("lang.callLanguage")) { items(codes, pick) } label: { label(codes) }
                .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
                .help(hint).accessibilityLabel(L("lang.callLanguage") + ": " + codes.map(Languages.name).joined(separator: ", "))
                .onAppear { top = Languages.suggested(including: codes) }
        }
    }

    private func label(_ codes: [String]) -> some View {
        HStack(spacing: 5) {
            Text(L("lang.callLanguage") + ":").foregroundStyle(PN.C.text3)
            Text(Languages.label(codes)).fontWeight(.semibold).foregroundStyle(PN.C.text)
            Image(systemName: "chevron.down").font(.system(size: 9, weight: .semibold)).foregroundStyle(PN.C.text3)
        }
        .font(PN.Font.caption).lineLimit(1).frame(height: 24).contentShape(Rectangle())
    }

    @ViewBuilder private func items(_ codes: [String], _ pick: @escaping ([String]) -> Void) -> some View {
        ForEach(top, id: \.self) { c in tick(c, codes, pick) }
        Divider()
        AppSubMenu(L("lang.other")) {
            ForEach(Languages.all.map(\.code).filter { !top.contains($0) }, id: \.self) { c in tick(c, codes, pick) }
        }
    }

    private func tick(_ c: String, _ codes: [String], _ pick: @escaping ([String]) -> Void) -> some View {
        let on = Binding(get: { codes.contains(c) }, set: { (_: Bool) in pick(CallLanguagePick.toggle(c, in: codes)) })
        return Toggle(Languages.name(c), isOn: on)
    }
}
