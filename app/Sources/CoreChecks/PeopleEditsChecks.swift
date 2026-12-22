import Foundation
import LiveTipsCore

// PB-314: a name added to the other side in Expert preparation (or taken off, or moved) is kept with the call.
func peopleEditsPB314() {
    let invited = [HandPerson(name: "Emily Carter", company: "Orbit"), HandPerson(name: "Mike Reed", company: "Orbit")]

    // no edits: the invitees as they are
    expect(PeopleEdits.apply(invited: invited, edits: nil) == invited, "PB-314: no edits, the invitees")

    // a name added by hand: gone on main (the list was rebuilt from the invitees), kept now
    let hand = HandPerson(name: "Emily Parker", company: "Orbit")
    let shown = invited + [hand]
    let edits = PeopleEdits.diff(current: shown, invited: invited)
    expect(edits.added == [hand] && edits.removed.isEmpty, "PB-314: the added name is the edit")
    expect(PeopleEdits.apply(invited: invited, edits: edits) == shown, "PB-314: the added name is still there after a rebuild")

    // the invitees still fill the list: a new invitee comes in, the hand-added name stays
    let more = invited + [HandPerson(name: "Mike Johnson", company: "Orbit")]
    let names = PeopleEdits.apply(invited: more, edits: edits).map(\.name)
    expect(names == ["Emily Carter", "Mike Reed", "Mike Johnson", "Emily Parker"], "PB-314: new invitees and the added name (\(names))")

    // a name taken off stays off, also under another spelling of the invitee
    let off = PeopleEdits.diff(current: [invited[1]], invited: invited)
    expect(off.removed == ["Emily Carter"] && off.added.isEmpty, "PB-314: the removed name is the edit")
    expect(PeopleEdits.apply(invited: invited, edits: off).map(\.name) == ["Mike Reed"], "PB-314: the removed name stays off")
    expect(PeopleEdits.apply(invited: [HandPerson(name: "Emily C.")], edits: off).isEmpty, "PB-314: removed under a short spelling too")

    // one person written two ways is one chip
    let two = PeopleEdits(added: [HandPerson(name: "Emily Carter")], removed: [])
    expect(PeopleEdits.apply(invited: [HandPerson(name: "Emily C.", company: "Orbit")], edits: two).count == 1, "PB-314: one person, one chip")

    // back to the invitees: no edit left
    expect(PeopleEdits.diff(current: invited, invited: invited).isEmpty, "PB-314: back to the invitees, no edit")
    expect(PeopleEdits.apply(invited: invited, edits: PeopleEdits.diff(current: invited, invited: invited)) == invited, "PB-314: no edit, same list")

    // a move between the sides: the person is on the new side only, after a rebuild too (not on both, not on neither)
    let ourInvited = [HandPerson(name: "Mike Johnson")]
    let theirsAfter = [invited[1]]                                   // Emily Carter moved to our side
    let oursAfter = ourInvited + [HandPerson(name: "Emily Carter", company: "Orbit")]
    let theirEdits = PeopleEdits.diff(current: theirsAfter, invited: invited)
    let ourEdits = PeopleEdits.diff(current: oursAfter, invited: ourInvited)
    expect(PeopleEdits.apply(invited: invited, edits: theirEdits).map(\.name) == ["Mike Reed"], "PB-314: the moved person left their side")
    expect(PeopleEdits.apply(invited: ourInvited, edits: ourEdits).map(\.name) == ["Mike Johnson", "Emily Carter"], "PB-314: and is on our side")
    // fix round 1: after a restart the saved sheet brings the hand-added name back (the edits lived in memory only)
    let known = ["Emily Carter", "Mike Reed", "Mike Johnson"]                // the call's participants and the team
    let saved = invited + [hand, HandPerson(name: "Mike Johnson")]            // a raw list may hold a team member
    let back = PeopleEdits.seed(saved: saved, known: known)
    expect(back.added == [hand] && back.removed.isEmpty, "PB-314: restart, only the hand-added name is read back (\(back.added.map(\.name)))")
    expect(PeopleEdits.apply(invited: invited, edits: back) == shown, "PB-314: restart, the added name is in the list again")
    // an invitee added to the event after the sheet was saved still fills the list (nothing is read back as removed)
    let later = invited + [HandPerson(name: "Mike Turner")]
    expect(PeopleEdits.apply(invited: later, edits: back).map(\.name) == ["Emily Carter", "Mike Reed", "Mike Turner", "Emily Parker"],
           "PB-314: restart, a later invitee is not hidden")
    // one person written two ways is one chip, also when read back
    expect(PeopleEdits.seed(saved: [HandPerson(name: "Emily C.")], known: ["Emily Carter"]).isEmpty, "PB-314: restart, a short spelling is the invitee")
    expect(PeopleEdits.seed(saved: [hand, HandPerson(name: "emily parker")], known: known).added.count == 1, "PB-314: restart, one chip per person")
    expect(PeopleEdits.seed(saved: invited, known: known).isEmpty, "PB-314: restart, no hand edit, nothing read back")
    // the PM under another alias in an older raw list is not put on the other side
    expect(PeopleEdits.seed(saved: [HandPerson(name: "mike.brown@example.com")], known: known + ["Mike Brown", "mike.brown@example.com"]).isEmpty,
           "PB-314: restart, the PM's own alias is not read back")

    // and a team member moved to the other side
    let teamTheirs = PeopleEdits.diff(current: invited + [HandPerson(name: "Mike Johnson")], invited: invited)
    let teamOurs = PeopleEdits.diff(current: [], invited: ourInvited)
    expect(PeopleEdits.apply(invited: invited, edits: teamTheirs).map(\.name).contains("Mike Johnson")
           && PeopleEdits.apply(invited: ourInvited, edits: teamOurs).isEmpty, "PB-314: a team member moved over is on one side only")

    // fix round 2 (AC5): the draft's hand edit, through the request's participants, survives a restart. The sides are
    // built from the participants, the team, the audience, the PM's own names and the edits (CallSides.build), the one
    // function the sheet, Start call and the preparation's request read.
    let parts = ["Emily Carter", "Mike Reed", "Mike Johnson", "Mike Brown", "mike@orbit.com"]
    let team = ["Mike Johnson"], own = ["Mike Brown"]
    let base = CallSides.build(participants: parts, team: team, internalCall: false, own: own, company: "Orbit")
    expect(base.ours == ["Mike Johnson"], "PB-314 r2: the team is on our side (\(base.ours))")
    expect(base.theirs.map(\.name) == ["Emily Carter", "Mike Reed", "mike@orbit.com"], "PB-314 r2: the invitees are on theirs, the PM on neither (\(base.theirs.map(\.name)))")
    // the PM adds Emily Parker and takes Mike Reed off in the draft
    let onScreen = [HandPerson(name: "Emily Carter", company: "Orbit"), HandPerson(name: "mike@orbit.com", company: "Orbit"), hand]
    let draftEdits = PeopleEdits.diff(current: onScreen, invited: base.theirs)
    let req = CallSides.build(participants: parts, team: team, internalCall: false, own: own, company: "Orbit", theirEdits: draftEdits).request(me: "Mike Brown")
    let reqTheirs = req["theirs"] ?? [], reqOurs = req["ours"] ?? []
    expect(reqTheirs.map { $0["name"] ?? "" } == ["Emily Carter", "mike@orbit.com", "Emily Parker"], "PB-314 r2: the request has the hand-added name, not the removed one (\(reqTheirs))")
    expect(reqOurs.map { $0["name"] ?? "" } == ["Mike Brown", "Mike Johnson"], "PB-314 r2: our side of the request is the PM and the team (\(reqOurs))")
    expect(reqTheirs.first?["company"] == "Orbit" && reqTheirs.count > 1 && reqTheirs[1]["domain"] == "orbit.com", "PB-314 r2: company and domain go with their side")
    // restart: no edits in memory; the saved sheet (the request's list) brings the hand-added name back
    let savedList = reqTheirs.map { HandPerson(name: $0["name"] ?? "", company: $0["company"] ?? "") } + [HandPerson(name: "Mike Johnson")]
    let reseeded = PeopleEdits.seedFromSheet(saved: savedList, participants: parts, team: team, own: own)
    expect(reseeded.added == [hand], "PB-314 r2: restart reads back only the hand-added name (\(reseeded.added.map(\.name)))")
    let after = CallSides.build(participants: parts, team: team, internalCall: false, own: own, company: "Orbit", theirEdits: reseeded).request(me: "Mike Brown")
    let afterNames = (after["theirs"] ?? []).map { $0["name"] ?? "" }
    expect(afterNames.contains("Emily Parker") && afterNames.contains("Emily Carter"), "PB-314 r2: after a restart the request keeps the hand-added name (\(afterNames))")
    expect(!afterNames.contains("Mike Johnson") && !afterNames.contains("Mike Brown"), "PB-314 r2: no team member and not the PM on their side after a restart")
    expect((after["ours"] ?? []).map { $0["name"] ?? "" } == ["Mike Brown", "Mike Johnson"], "PB-314 r2: our side unchanged after a restart")
    // an internal call: nobody on their side, unless the PM added someone by hand
    let inner = CallSides.build(participants: parts, team: team, internalCall: true, own: own)
    expect(inner.theirs.isEmpty && inner.ours == ["Emily Carter", "Mike Reed", "Mike Johnson", "mike@orbit.com"], "PB-314 r2: internal call, all on our side (\(inner.ours))")
    let innerHand = CallSides.build(participants: parts, team: team, internalCall: true, own: own, theirEdits: PeopleEdits(added: [hand]))
    expect(innerHand.theirs == [hand], "PB-314 r2: internal call, a hand-added outsider stays")
    // a person moved from their side to ours is on ours only
    let moved = CallSides.build(participants: parts, team: team, internalCall: false, own: own,
                                theirEdits: PeopleEdits(removed: ["Emily Carter"]), ourEdits: PeopleEdits(added: [HandPerson(name: "Emily Carter")]))
    expect(moved.ours == ["Mike Johnson", "Emily Carter"] && !moved.theirs.contains { $0.name == "Emily Carter" }, "PB-314 r2: a moved person is on one side only")

    // the call's own request: empty participants and a hand-added name gave a call with no names at all
    expect(PeopleEdits.names([], theirs: PeopleEdits(added: [hand]), ours: nil) == ["Emily Parker"], "PB-314 r3: a hand-added name reaches the call")
    expect(PeopleEdits.names(["Emily Carter", "Mike Reed"], theirs: nil, ours: nil) == ["Emily Carter", "Mike Reed"], "PB-314 r3: no edits, the same people")
    expect(PeopleEdits.names(["Emily Carter", "Mike Reed"], theirs: PeopleEdits(removed: ["Emily Carter"]), ours: PeopleEdits(added: [HandPerson(name: "Emily Carter")])) == ["Mike Reed", "Emily Carter"],
           "PB-314 r3: a person moved to our side stays in the call's people")
    expect(PeopleEdits.names(["Emily Carter", "Mike Reed"], theirs: PeopleEdits(removed: ["Mike Reed"]), ours: nil) == ["Emily Carter"], "PB-314 r3: a person taken off is not offered")
    let start = (try? String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips/MenuBar.swift"), encoding: .utf8)) ?? ""
    expect(start.contains("PeopleEdits.names(found.participants, theirs: SheetPeopleStore.edits[model.id]") && start.contains("model.requestJSON(participants: people, found: found)"),
           "PB-314 r3: Start sends the edited people")
}
