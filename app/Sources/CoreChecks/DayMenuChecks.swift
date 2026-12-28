import Foundation
import LiveTipsCore

/// PB-379: the keys of the Daybook menu, where its panel stands, and the groups of the call page's three-dot menu.
func dayMenuChecks() {
    typealias P = DayMenuPlan
    let rows = [true, false, true, true, false]
    expect(P.move(rows, from: nil, .down) == 0, "DayMenu: Down from nothing lands on the first row")
    expect(P.move(rows, from: 0, .down) == 2, "DayMenu: Down skips a disabled row")
    expect(P.move(rows, from: 3, .down) == 3, "DayMenu: Down on the last enabled row stays")
    expect(P.move(rows, from: nil, .up) == 3, "DayMenu: Up from nothing lands on the last enabled row")
    expect(P.move(rows, from: 2, .up) == 0, "DayMenu: Up skips a disabled row")
    expect(P.move(rows, from: 0, .up) == 0, "DayMenu: Up on the first row stays")
    expect(P.move(rows, from: 3, .home) == 0 && P.move(rows, from: 0, .end) == 3, "DayMenu: Home and End skip disabled rows")
    expect(P.move([false, false], from: nil, .down) == nil && P.move([], from: nil, .home) == nil, "DayMenu: no enabled row, no move")

    let screen = CGRect(x: 0, y: 0, width: 1440, height: 900)
    let size = CGSize(width: 220, height: 300)
    let under = P.origin(size: size, anchor: CGRect(x: 100, y: 700, width: 40, height: 40), screen: screen)
    expect(under.x == 100 && under.y == 694, "DayMenu: opens under its button")
    let edge = P.origin(size: size, anchor: CGRect(x: 1400, y: 700, width: 40, height: 40), screen: screen)
    expect(edge.x + size.width <= screen.maxX - 4, "DayMenu: at the right edge it moves left")
    let low = P.origin(size: size, anchor: CGRect(x: 100, y: 100, width: 40, height: 40), screen: screen)
    expect(low.y - size.height >= 0 && low.y == 140 + 6 + 300, "DayMenu: with no room below it opens above the button")
    // PB-447: a window can stand partly or wholly below the screen's bottom edge; its button is then below the screen too,
    // and the list still has to open inside the visible screen
    for (name, y) in [("a button just under the bottom edge", -10.0), ("a button wholly below the screen", -300.0), ("a button far below the screen", -2000.0)] {
        let o = P.origin(size: size, anchor: CGRect(x: 100, y: y, width: 24, height: 24), screen: screen)
        expect(o.y - size.height >= screen.minY + 4 && o.y <= screen.maxY - 4, "DayMenu (PB-447): \(name): the list stays inside the screen (top \(o.y))")
    }
    let above = P.origin(size: size, anchor: CGRect(x: 100, y: 2000, width: 24, height: 24), screen: screen)
    expect(above.y - size.height >= screen.minY + 4 && above.y <= screen.maxY - 4, "DayMenu (PB-447): a button above the screen: the list stays inside it")
    let tall = P.origin(size: CGSize(width: 220, height: 876), anchor: CGRect(x: 100, y: -300, width: 24, height: 24), screen: screen)
    expect(tall.y - 876 >= screen.minY + 4 && tall.y <= screen.maxY - 4, "DayMenu (PB-447): the longest list stays inside the screen too")
    let side = P.origin(size: size, anchor: CGRect(x: 1300, y: 500, width: 140, height: 32), screen: screen, rightOf: true)
    expect(side.x + size.width <= screen.maxX && side.x < 1300, "DayMenu: a submenu with no room on the right opens on the left")
    expect(P.height(content: 5000, screen: 900) == 876 && P.height(content: 200, screen: 900) == 200, "DayMenu: a long list scrolls, a short one does not")

    typealias M = DayMorePlan
    let all = Set(M.Item.allCases)
    let full = M.layout(all)
    expect(full.count == 5, "DayMore: five groups")
    expect(full.first == [.place] && full.last == [.deleteCall, .deleteServer], "DayMore: places first, the deletes last")
    expect(full[3] == [.reassign, .syncSkip, .crmUpdate], "DayMore: this call holds the project and the sync")
    expect(full.flatMap { $0 }.count == M.Item.allCases.count, "DayMore: every action is in a group once")
    let bare = M.layout([.ask, .copyLink, .finder, .transcript, .reassign, .deleteCall])
    expect(bare == [[.ask], [.copyLink, .finder, .transcript], [.reassign], [.deleteCall]], "DayMore: an empty group leaves no line")
    expect(M.layout([]).isEmpty, "DayMore: nothing, no groups")
    expect(!M.Item.allCases.contains { $0.rawValue.lowercased().contains("connect") }, "DayMore: no Connect HubSpot row")
}
