import Foundation
import LiveTipsCore

// PB-329: the lead's page of a team call reads the notes on the server into the owner's blocks, never as raw Markdown.
private let pb329Notes = """
# Call notes: Orbit weekly
**Date and time:** 2026-12-22, 10:00:05 - 10:09:04 (length 9 min)
**Participants:** ours: Mike Johnson; theirs: Emily Clark, David Kim

## Meeting notes

### TL;DR
The pilot starts on January 12 with five users.

### Decisions
- [10:03:10] **Emily Clark**: Start the pilot with the reporting team

### Action items
- [10:05:00] **I**: Send the test account list (due: 2026-12-26)
- [10:06:20] **Emily Clark**: Share the security checklist

### Open questions
- [10:07:00] Who signs off the security review

### Risks
- [10:08:00] Only one QA engineer covers the pilot week

### Questions during the call
- [10:04:00] What did we promise last week? Answer: the export screen.

### Topics
#### Pilot scope [10:02:00]
**Outcome:** Five users from the reporting team.
- [10:02:30] Emily asked for a CSV download.

### Evidence
{"list": "decisions", "n": 1, "t": "10:03:10", "quote": "start with the reporting team"}

## Summary
- The team agreed the pilot scope.
- [10:06:00] Mike will send the accounts.

## Facts and numbers
1. 42 hours left in the budget

Coverage: transcript 10:00-10:09. Made 2026-12-22 10:20 by claude-sonnet-5-5 via api.
"""

/// Older notes with no "## Meeting notes" (the fallback: formatted text).
private let pb329Old = """
# Call notes: Orbit weekly
**Учасники:** наші: Mike Johnson; їхні: Emily Clark

## Summary
- [10:01:00] The team agreed the pilot scope.

### Promises
* **Emily Clark**: send the security checklist [10:06:00]

Plain closing line.
"""

private func pb329Detail(_ o: [String: Any]) -> TeamCalls.Detail? {
    TeamCalls.detail((try? JSONSerialization.data(withJSONObject: o)) ?? Data())
}

/// No raw Markdown mark a person would see: "#" headings, list hyphens or stars, bracketed times.
private func pb329Raw(_ s: String) -> Bool {
    let l = s.trimmingCharacters(in: .whitespaces)
    return l.hasPrefix("#") || l.hasPrefix("- ") || l.hasPrefix("* ") || l.range(of: "\\[[0-9]{1,2}:[0-9]{2}(:[0-9]{2})?\\]", options: .regularExpression) != nil
}

func teamCallPagePB329() {
    // the length: one rounded number (539 s is 9 min on the owner's page and in the notes header, never 8)
    expect(TeamCalls.length(539) == "9 min", "PB-329: 539 s is 9 min, not 8 (\(TeamCalls.length(539)))")
    expect(TeamCalls.length(5400) == "1 h 30 min" && TeamCalls.length(0) == "0 min" && TeamCalls.length(20) == "1 min",
           "PB-329: the length words stay")
    expect(TeamCallNotes.minutes(539) == 9 && TeamCallNotes.minutes(510) == 9 && TeamCallNotes.minutes(509) == 8 && TeamCallNotes.minutes(0) == 0,
           "PB-329: minutes to the nearest one")

    // 1) the server has only the notes text: parsed into the owner's blocks
    guard let d = pb329Detail(["id": "c1", "owner_id": "u-mike", "title": "Orbit weekly", "duration_s": 539,
                               "summary": ["body_md": pb329Notes]]) else { expect(false, "PB-329: the detail parses"); return }
    expect(d.ownerID == "u-mike", "PB-329: the detail keeps whose call it is")
    let p = TeamCallNotes.page(d, owner: "Mike Johnson")
    guard let m = p.notes else { expect(false, "PB-329: the Meeting notes are read"); return }
    expect(m.tldr == "The pilot starts on January 12 with five users.", "PB-329: In short (\(m.tldr))")
    expect(m.open.map(\.text) == ["Who signs off the security review"] && m.open.first?.t == "10:07:00", "PB-329: open questions with their time")
    expect(m.threads.count == 1 && m.threads[0].t == "10:04:00", "PB-329: questions during the call")
    expect(m.topics.first?.title == "Pilot scope" && m.topics.first?.t == "10:02:00", "PB-329: topics without the time mark")
    expect(p.lists.decisionItems.map(\.text) == ["Start the pilot with the reporting team"] && p.lists.decisionItems.first?.by == "Emily Clark",
           "PB-329: a decision with who made it (\(p.lists.decisionItems))")
    expect(p.lists.tasks.map(\.text) == ["Send the test account list", "Share the security checklist"], "PB-329: the tasks (\(p.lists.tasks.map(\.text)))")
    expect(p.lists.tasks.first?.due == "2026-12-26" && p.lists.tasks.last?.owner == "Emily Clark", "PB-329: tasks with owner and date")
    expect(p.lists.tasks.first?.owner == "Mike Johnson", "PB-329: \"I\" in the notes is the person whose call it is, not the lead (\(p.lists.tasks.first?.owner ?? ""))")
    expect(p.lists.riskItems.map(\.text) == ["Only one QA engineer covers the pilot week"], "PB-329: the risks")
    expect(p.people == TeamCallNotes.People(ours: ["Mike Johnson"], theirs: ["Emily Clark", "David Kim"]), "PB-329: both sides from the notes header (\(p.people))")
    expect(p.minutes == 9, "PB-329: the page's one length")

    // 2) no raw mark anywhere: the other sections are plain blocks; the header, Evidence and coverage are left out
    let texts = p.rest.map(\.text)
    expect(texts == ["Summary", "The team agreed the pilot scope.", "Mike will send the accounts.", "Facts and numbers", "42 hours left in the budget"],
           "PB-329: the rest of the notes as blocks (\(texts))")
    expect(p.rest.map(\.kind) == [.heading, .item, .item, .heading, .item] && p.rest[2].t == "10:06:00", "PB-329: kinds and the time")
    let shown = texts + m.open.map(\.text) + m.threads.map(\.text) + p.lists.decisions + p.lists.tasks.map(\.text) + p.lists.risks + [m.tldr]
        + m.topics.map(\.title) + m.topics.flatMap { $0.points.map(\.text) }
    expect(!shown.contains(where: pb329Raw), "PB-329: no #, list marker or [time] in what the page shows (\(shown.filter(pb329Raw)))")
    expect(!texts.contains { $0.contains("Meeting notes") || $0.contains("Participants") || $0.contains("quote") || $0.contains("Made 2026") },
           "PB-329: the header, Meeting notes, Evidence and coverage are not in the rest")

    // 3) one Analysis tab, and only one name per content
    let tabs = TeamCallNotes.tabs(d, p, analysisAllowed: true)
    expect(tabs == ["summary", "discussed", "decisions", "tasks", "risks", "sheet", "analysis"], "PB-329: the tabs (\(tabs))")
    expect(!tabs.contains("people") && tabs.filter { $0 == "analysis" }.count == 1, "PB-329: no People and analysis next to Analysis")
    expect(TeamCallNotes.tabs(d, p, analysisAllowed: false).last == "sheet", "PB-329: no Analysis tab with nothing to show")

    // 4) the server's rows win over the notes (they carry the PM's edits), with done kept
    guard let d2 = pb329Detail(["id": "c2", "summary": ["body_md": pb329Notes],
                                "decisions": [["id": "d1", "text": "**Go with plan B**", "made_by": "you"]],
                                "tasks": [["id": "t1", "text": "Send the deck", "assignee": "Emily Clark", "due_date": "2026-12-24", "status": "done"]],
                                "participants": [["display_name": "Mike Johnson", "is_internal": true, "speaker_seconds": 300],
                                                 ["display_name": "Emily Clark", "is_internal": false, "speaker_seconds": 200]],
                                "analysis": ["tips_shown": 3]]) else { expect(false, "PB-329: detail 2 parses"); return }
    let p2 = TeamCallNotes.page(d2, owner: "Mike Johnson")
    expect(p2.lists.decisions == ["Go with plan B"] && p2.lists.decisionItems.first?.by == "Mike Johnson", "PB-329: server decisions, plain, \"you\" is the owner")
    expect(p2.lists.tasks.map(\.text) == ["Send the deck"] && p2.taskDone == [true] && p2.lists.tasks.first?.due == "2026-12-24", "PB-329: server tasks with done")
    expect(p2.lists.risks == ["Only one QA engineer covers the pilot week"], "PB-329: risks from the notes when the server has none")
    expect(p2.people == TeamCallNotes.People(ours: ["Mike Johnson"], theirs: ["Emily Clark"]), "PB-329: the server's participants by side")
    expect(TeamCallNotes.tabs(d2, p2, analysisAllowed: false).last == "analysis", "PB-329: the call's numbers alone open the Analysis tab")

    // 5) notes without Meeting notes: formatted text is the fallback, Ukrainian header read too
    guard let d3 = pb329Detail(["id": "c3", "summary": ["body_md": pb329Old]]) else { expect(false, "PB-329: detail 3 parses"); return }
    let p3 = TeamCallNotes.page(d3, owner: "Mike Johnson")
    expect(p3.notes == nil, "PB-329: no Meeting notes, no blocks of them")
    expect(p3.rest == [.init(.heading, "Summary"), .init(.item, "The team agreed the pilot scope.", t: "10:01:00"), .init(.heading, "Promises"),
                       .init(.item, "**Emily Clark**: send the security checklist", t: "10:06:00"), .init(.text, "Plain closing line.")],
           "PB-329: the fallback blocks (\(p3.rest))")
    expect(p3.people == TeamCallNotes.People(ours: ["Mike Johnson"], theirs: ["Emily Clark"]), "PB-329: the Ukrainian participants line")
    expect(!TeamCallNotes.tabs(d3, p3, analysisAllowed: false).contains("discussed"), "PB-329: no What was discussed tab next to the fallback")
    expect(TeamCallNotes.people("**Participants:** Mike Johnson, Emily Clark") == TeamCallNotes.People(other: ["Mike Johnson", "Emily Clark"]),
           "PB-329: names without sides")
    expect(TeamCallNotes.page(pb329Detail(["id": "c4"])!).rest.isEmpty, "PB-329: no notes, nothing to show")

    // 6) the words, EN and UK together, no em dash; the page no longer prints the notes as one text
    let dir = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func i18n(_ lang: String) -> [String: String] {
        ((try? JSONSerialization.jsonObject(with: (try? Data(contentsOf: dir.appendingPathComponent("Resources/i18n/\(lang).json"))) ?? Data())) as? [String: String]) ?? [:]
    }
    let en = i18n("en"), uk = i18n("uk")
    for k in ["team.page.whose", "team.page.voice", "team.page.ours", "team.page.theirs", "team.page.people", "team.sec.discussed", "team.sec.analysis"] {
        expect(!(en[k] ?? "").isEmpty && !(uk[k] ?? "").isEmpty, "PB-329: \(k) in en and uk")
        expect(!(en[k] ?? "").contains("\u{2014}") && !(uk[k] ?? "").contains("\u{2014}"), "PB-329: \(k) has no em dash")
    }
    let tab = (try? String(contentsOf: dir.appendingPathComponent("Sources/LiveTips/TeamTab.swift"), encoding: .utf8)) ?? ""
    expect(!tab.contains("AttributedString(markdown: d.summary"), "PB-329: the summary is not printed as one Markdown text")
    expect(tab.contains("TeamCallNotes.page(") && tab.contains("CallNotesListBlocks(") && tab.contains("CallNotesSummaryBlocks("),
           "PB-329: the lead's page uses the parser and the owner's blocks")
    let page = (try? String(contentsOf: dir.appendingPathComponent("Sources/LiveTips/CallPage.swift"), encoding: .utf8)) ?? ""
    expect(page.contains("CallNotesListBlocks(") && page.contains("CallNotesSummaryBlocks("), "PB-329: the owner's page draws the same blocks (one copy)")
}
