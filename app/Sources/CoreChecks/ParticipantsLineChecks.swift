import Foundation
import LiveTipsCore

// PB-319: the Participants line of What matters names each person once, in the fullest spelling.
func participantsLinePB319() {
    // a full stop after the initial or none: one person
    let dots = PeopleSides.merge(["M. Carter"] + ["M Carter"])
    expect(dots.count == 1 && dots[0] == "M. Carter", "PB-319: M. Carter and M Carter are one (\(dots))")
    let dots2 = PeopleSides.merge(["M Carter"] + ["M. Carter"])
    expect(dots2 == ["M. Carter"], "PB-319: the same in the other order (\(dots2))")

    // a short and a full last name: the full one stays, wherever it came from
    let short = PeopleSides.merge(["Emily R."] + ["Emily Ross"])
    expect(short == ["Emily Ross"], "PB-319: Emily R. and Emily Ross are one, fullest spelling (\(short))")
    let full = PeopleSides.merge(["Emily Ross"] + ["Emily R."])
    expect(full == ["Emily Ross"], "PB-319: the full spelling typed first stays (\(full))")

    // two different people with the same first name stay two
    let two = PeopleSides.merge(["Emily Ross"] + ["Emily Reed", "Emily R."])
    expect(two.count == 2 && two.contains("Emily Reed"), "PB-319: Emily Ross and Emily Reed stay two (\(two))")
    let initials = PeopleSides.merge(["Mike C."] + ["Mike D."])
    expect(initials == ["Mike C.", "Mike D."], "PB-319: Mike C. and Mike D. stay two (\(initials))")

    // a hand-typed name is not lost: it stays when nothing in the calendar is the same person
    let hand = PeopleSides.merge(["Mike Brown", "M. Carter"] + ["Emily Ross", "M Carter"])
    expect(hand == ["Mike Brown", "M. Carter", "Emily Ross"], "PB-319: hand names kept, one Carter (\(hand))")

    // an exact repeat (last setup plus the calendar) is one entry, kept as first written
    let jd = PeopleSides.merge(["J. D."] + ["J. D."])
    expect(jd == ["J. D."], "PB-319: J. D. twice is one (\(jd))")
    let single = PeopleSides.merge(["M"] + ["M"])
    expect(single == ["M"], "PB-319: M twice is one (\(single))")
    let nodot = PeopleSides.merge(["J D"] + ["J D"])
    expect(nodot == ["J D"], "PB-319: J D twice is one and not respelled (\(nodot))")
    let caseOnly = PeopleSides.merge(["mike brown"] + ["Mike Brown"])
    expect(caseOnly == ["mike brown"], "PB-319: a case-only repeat keeps the first spelling (\(caseOnly))")
    let mail = PeopleSides.merge(["m.carter@orbit.com"] + ["m.carter@orbit.com"])
    expect(mail == ["m.carter@orbit.com"], "PB-319: an email twice is one, unchanged (\(mail))")
    let mailFirst = PeopleSides.merge(["m.carter@orbit.com"] + ["M. Carter"])
    expect(mailFirst == ["M. Carter"], "PB-319: an email then the name gives the name (\(mailFirst))")
    let nameFirst = PeopleSides.merge(["M. Carter"] + ["m.carter@orbit.com"])
    expect(nameFirst == ["M. Carter"], "PB-319: the name then the email keeps the name (\(nameFirst))")
    let jk = PeopleSides.merge(["J. D."] + ["J. K."])
    expect(jk == ["J. D.", "J. K."], "PB-319: J. D. and J. K. stay two (\(jk))")

    // Our side and Their side: both spellings once, the full one shown; a hand-added short name next to a full invitee
    let sides = CallSides.build(participants: ["M Carter", "M. Carter", "Emily R.", "Emily Ross", "Emily Reed"], team: [], internalCall: false, company: "Orbit")
    expect(sides.theirs.map(\.name) == ["M. Carter", "Emily Ross", "Emily Reed"],"PB-319: sides name each person once (\(sides.theirs.map(\.name)))")
    let team = CallSides.build(participants: ["Mike Brown", "Mike B."], team: ["Mike Brown"], internalCall: false)
    expect(team.ours == ["Mike Brown"] && team.theirs.isEmpty, "PB-319: our side, one Mike Brown (\(team.ours))")
    let withHand = CallSides.build(participants: ["Emily Ross"], team: [], internalCall: false, theirEdits: PeopleEdits(added: [HandPerson(name: "Emily R.")]))
    expect(withHand.theirs.map(\.name) == ["Emily Ross"], "PB-319: a hand-added short name next to the full invitee is one chip")

    // the line itself is built with merge, not with a case-insensitive compare
    let src = (try? String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips/HomeData.swift"), encoding: .utf8)) ?? ""
    expect(src.contains("PeopleSides.merge(participants + names)"), "PB-319: setParticipants merges the spellings")
}
