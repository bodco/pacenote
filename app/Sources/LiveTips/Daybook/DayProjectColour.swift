// PB-373 (owner 2026-12-24): the PM sets the colour of a project (or of a workspace) in Settings. A row of the colours the
// palette offers, each with its name for VoiceOver, the chosen one marked, and Automatic (the colour Pacenote gave it).
// A change shows at once on every screen that reads DayModel.shared.colours, for past and coming calls.

import LiveTipsCore
import PacenoteDesign
import SwiftUI

struct ProjectColourRow: View {
    /// The key of the colours: "project:<slug>" or "workspace:<name>" (DayModel.colourKey gives it for a name).
    let key: String
    @ObservedObject private var day = DayModel.shared
    @Environment(\.pnTheme) private var t

    private func fill(_ slot: Int) -> Color { Color(pnHex: PNProjectPalette.fill[slot]) }
    /// On the dark ground a fill is close to the ground, so it has an edge of its light shade.
    private func edge(_ slot: Int) -> Color { t.dark ? DayInk.line(slot, t) : .clear }
    private func name(_ slot: Int) -> String { L("proj.colour." + PNProjectPalette.names[slot]) }

    /// Project colours are drawn in Daybook only, so the row is offered there only (team decision, PB-373).
    var body: some View { if t.style == .daybook { row } }

    @ViewBuilder private var row: some View {
        let chosen = day.colours.isChosen(key), now = day.colours.slot(key)
        LabeledContent(L("proj.colour")) {
            HStack(spacing: 8) {
                Button { day.setColour(key, to: nil) } label: {
                    HStack(spacing: 5) {
                        if chosen == false, let s = now, PNProjectPalette.fill.indices.contains(s) {
                            Image(systemName: "checkmark").font(.system(size: 10, weight: .bold))
                        }
                        Text(L("proj.colour.auto"))
                        if let s = now, PNProjectPalette.fill.indices.contains(s) {
                            Circle().fill(fill(s)).overlay(Circle().strokeBorder(edge(s), lineWidth: 1.5)).frame(width: 10, height: 10)
                        }
                    }
                }
                .buttonStyle(.pnTertiary)
                .accessibilityLabel(L("proj.colour.auto"))
                .accessibilityAddTraits(chosen ? [] : .isSelected)
                .help(L("proj.colour.auto.help"))
                ForEach(ProjectColours.automatic, id: \.self) { s in
                    let on = chosen && now == s
                    Button { day.setColour(key, to: s) } label: {
                        ZStack {
                            Circle().fill(fill(s)).overlay(Circle().strokeBorder(edge(s), lineWidth: 1.5)).frame(width: 20, height: 20)
                            if on { Image(systemName: "checkmark").font(.system(size: 10, weight: .bold)).foregroundStyle(.white) }
                        }
                        .overlay(Circle().strokeBorder(on ? PN.C.text : Color.clear, lineWidth: 2).frame(width: 26, height: 26))
                        .frame(width: 28, height: 28).contentShape(Circle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(name(s))
                    .accessibilityAddTraits(on ? .isSelected : [])
                    .help(name(s))
                }
            }
        }
        .help(L("proj.colour.help"))
        .onAppear { day.colour([key]) }
    }
}
