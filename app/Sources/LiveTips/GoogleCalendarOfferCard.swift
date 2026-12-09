import LiveTipsCore
import SwiftUI

/// PB-210: the Google Calendar offer in the onboarding step "Connect your tools", for a person who signed in with
/// Google. Read only; says before the click what Google's "has not verified this app" screen is.
struct GoogleCalendarOfferCard: View {
    @ObservedObject var g = GoogleService.shared
    @ObservedObject var account = PacenoteAccount.shared

    private var state: GoogleCalendarOffer.State {
        GoogleCalendarOffer.state(signedInWithGoogle: account.me?.auth?.google == true, sessionEmail: account.session?.email,
                                  accounts: g.accounts)
    }

    var body: some View {
        let s = state
        if s != .hidden {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 10) {
                    Image(systemName: isConnected(s) ? "checkmark.circle.fill" : "calendar").font(PN.sys(16))
                        .foregroundStyle(isConnected(s) ? PN.C.turn : PN.C.text2).frame(width: 22).accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(L("gcal.offer.title")).font(PN.Font.body).foregroundStyle(PN.C.text)
                        Text(subtitle(s)).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                    }
                    Spacer()
                    action(s)
                }
                if !isConnected(s) { note(L("gcal.offer.unverified"), danger: false) }
                if case .failed(let e) = g.signIn { note(e, danger: true) }
                if g.signIn == .waiting { note(L("gcal.offer.blocked"), danger: false) }
                if case .connected(let mail) = s, let e = g.lastError[mail] { note(e, danger: true) }
                if !g.configured { note(L("google.err.noClient"), danger: false) }
            }
            .padding(12)
            .background(PN.C.surface, in: RoundedRectangle(cornerRadius: PN.Radius.m))
            .accessibilityElement(children: .contain)
        }
    }

    private func isConnected(_ s: GoogleCalendarOffer.State) -> Bool { if case .connected = s { return true }; return false }

    private func subtitle(_ s: GoogleCalendarOffer.State) -> String {
        switch s {
        case .connected(let mail): return L("gcal.offer.connected", ["email": mail])
        case .noCalendarScope: return L("gcal.offer.noScope")
        default: return L("gcal.offer.sub")
        }
    }

    @ViewBuilder private func action(_ s: GoogleCalendarOffer.State) -> some View {
        switch s {
        case .connected, .hidden: EmptyView()
        case .offer(let mail), .noCalendarScope(let mail):
            if g.signIn == .waiting {
                HStack(spacing: 6) {
                    PNSpinner(size: 14)
                    Button(L("common.cancel")) { g.cancelSignIn() }.buttonStyle(.pnTertiary)
                }
            } else {
                Button(L("gcal.offer.connect")) { g.addAccount(hint: mail, scopes: GoogleCalendarOffer.scopes) }
                    .buttonStyle(.pnPrimary).disabled(!g.configured)
            }
        }
    }

    private func note(_ t: String, danger: Bool) -> some View {
        Text(t).font(PN.Font.caption).foregroundStyle(danger ? PN.C.danger : PN.C.text3).fixedSize(horizontal: false, vertical: true)
    }
}
