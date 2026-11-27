import AppKit
import LiveTipsCore
import SwiftUI

/// PB-132 (owner 26.11): an AI with no credit or quota left (the key is valid, so PB-97's rejected-key alert says
/// nothing). Settings > AI shows a row per such AI on top with a link to its billing page; Get ready and the menu bar
/// panel warn before the call when the notes or the tips would use it, naming the AI that takes over or saying the
/// notes will not be made. The rows follow the state (AIStatusModel.noCredit, creditWarnings): a check or a request
/// that passes after the PM tops up clears them.
enum NoCreditAlert {
    /// "Gemini API: no credit or quota."
    static func text(_ r: String) -> String { L("ai.credit.alert", ["route": AIRoute.name(r)]) }

    /// The warning before a call for one job.
    static func warning(_ w: AICredit.Warning) -> String {
        let job = w.job == "tips" ? "tips" : "after"
        if let f = w.fallback {
            return L("ai.credit.warn.\(job).fallback", ["route": AIRoute.name(w.route), "fallback": AIRoute.name(f)])
        }
        return L("ai.credit.warn.\(job).none", ["route": AIRoute.name(w.route)])
    }

    @MainActor static func openBilling(_ r: String) {
        if let u = AICredit.billingURL(r) { NSWorkspace.shared.open(u) }
    }
}

/// "Open billing page" for one AI.
struct NoCreditBillingLink: View {
    var route: String
    var body: some View {
        if AICredit.billingURL(route) != nil {
            Button(L("ai.credit.billing")) { NoCreditAlert.openBilling(route) }
                .buttonStyle(.link).font(PN.Font.caption)
                .help(AICredit.billingURLs[route] ?? "")
        }
    }
}

/// Settings > AI (on top): a row per AI with no credit or quota, with its billing page.
struct NoCreditSection: View {
    @ObservedObject private var m = AIStatusModel.shared
    var body: some View {
        if !m.noCredit.isEmpty { Section { NoCreditRows() } }
    }
}

struct NoCreditRows: View {
    @ObservedObject private var m = AIStatusModel.shared
    var compact = false
    var body: some View {
        ForEach(m.noCredit, id: \.self) { r in
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: "exclamationmark.octagon.fill").foregroundStyle(PN.C.recText)
                    .accessibilityLabel(L("notice.level.error"))
                Text(NoCreditAlert.text(r))
                    .font(compact ? PN.Font.caption : PN.Font.body).foregroundStyle(PN.C.recText)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                NoCreditBillingLink(route: r)
            }
            .padding(.vertical, 2)
            .accessibilityElement(children: .contain)
        }
    }
}

/// Get ready and the menu bar panel: before the call, what happens to the notes and the tips.
struct NoCreditWarnings: View {
    @ObservedObject private var m = AIStatusModel.shared
    var compact = false
    var relayout: () -> Void = {}
    /// Get ready: the outer padding, applied only while there is a warning (no shift of the window otherwise).
    var inset = EdgeInsets()
    var body: some View {
        Group { if !m.creditWarnings.isEmpty { list.padding(inset) } }
            .onChange(of: m.creditWarnings) { _, _ in DispatchQueue.main.async { relayout() } }
    }

    private var list: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(m.creditWarnings, id: \.job) { w in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(w.fallback == nil ? PN.C.recText : PN.C.pending)
                        .accessibilityLabel(L(w.fallback == nil ? "notice.level.error" : "notice.level.warning"))
                    Text(NoCreditAlert.warning(w))
                        .font(compact ? PN.Font.caption : PN.Font.body)
                        .foregroundStyle(w.fallback == nil ? PN.C.recText : PN.C.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    NoCreditBillingLink(route: w.route)
                }
                .padding(.horizontal, compact ? 10 : 0).padding(.vertical, compact ? 7 : 4)
                .background(compact ? PN.C.recText.opacity(0.08) : .clear, in: RoundedRectangle(cornerRadius: PN.Radius.s))
                .accessibilityElement(children: .contain)
            }
        }
        .padding(.bottom, compact ? 10 : 0)
    }
}
