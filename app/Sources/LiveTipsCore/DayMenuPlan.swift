import Foundation

/// PB-379: the pure rules of the Daybook menu (DayMenu): which row a key moves to, and how the three-dot menu of a
/// call page is grouped. Kept here so CoreChecks can pin them without a window.
public enum DayMenuPlan {
    public enum Move { case up, down, home, end }

    /// The row a key lands on. `enabled` is the rows in order; a disabled row is skipped; nothing wraps (as in a system
    /// menu, Up on the first row stays on it). `from` is the row now under the pointer or the keys, nil for none.
    public static func move(_ enabled: [Bool], from: Int?, _ m: Move) -> Int? {
        let on = enabled.indices.filter { enabled[$0] }
        guard !on.isEmpty else { return nil }
        switch m {
        case .home: return on.first
        case .end: return on.last
        case .down:
            guard let f = from else { return on.first }
            return on.first { $0 > f } ?? (on.contains(f) ? f : on.last)
        case .up:
            guard let f = from else { return on.last }
            return on.last { $0 < f } ?? (on.contains(f) ? f : on.first)
        }
    }

    /// The panel's top left (screen coordinates, y up) so that it stays inside `screen`: under the button when it fits,
    /// above it when it fits better there, always inside the horizontal edges. `anchor` is the button's frame.
    public static func origin(size: CGSize, anchor: CGRect, screen: CGRect, gap: CGFloat = 6, rightOf: Bool = false) -> CGPoint {
        var x = rightOf ? anchor.maxX + 2 : anchor.minX
        if rightOf, x + size.width > screen.maxX { x = anchor.minX - size.width - 2 }       // a submenu flips to the left
        x = min(max(x, screen.minX + 4), max(screen.minX + 4, screen.maxX - size.width - 4))
        var top = rightOf ? anchor.maxY + 6 : anchor.minY - gap
        let below = top - size.height >= screen.minY + 4
        if !below {
            let above = anchor.maxY + gap + size.height <= screen.maxY - 4
            top = above && !rightOf ? anchor.maxY + gap + size.height : max(screen.minY + 4 + size.height, min(top, screen.maxY - 4))
        }
        // PB-447: a button below the screen (its window stands partly under the bottom edge) puts "above the button" under
        // the screen too: the list's bottom never goes below the screen's, and its top never above it
        top = max(top, screen.minY + 4 + size.height)
        top = min(top, screen.maxY - 4)
        return CGPoint(x: x, y: top)
    }

    /// The height of the list: its own, or the most the screen allows (then it scrolls).
    public static func height(content: CGFloat, screen: CGFloat) -> CGFloat { min(content, max(120, screen - 24)) }
}

/// The three-dot menu of the call page in Daybook: the same actions as before, in groups. A group with nothing in it is
/// not drawn, and a line goes only between groups that are.
public enum DayMorePlan {
    public enum Item: String, CaseIterable {
        case place              // go to a part of the notes (one row each)
        case ask, nth, seriesPick, callSeries
        case notion, notionNote, copyLink, finder, transcript, meet
        case reassign, syncSkip, crmUpdate
        case deleteCall, deleteServer
    }
    public enum Group: Int, CaseIterable { case goTo, ask, open, thisCall, danger }

    public static func group(_ i: Item) -> Group {
        switch i {
        case .place: return .goTo
        case .ask, .nth, .seriesPick, .callSeries: return .ask
        case .notion, .notionNote, .copyLink, .finder, .transcript, .meet: return .open
        case .reassign, .syncSkip, .crmUpdate: return .thisCall
        case .deleteCall, .deleteServer: return .danger
        }
    }

    /// The rows to draw, group by group. "Connect HubSpot" is not an item: without a CRM the menu has no such row.
    public static func layout(_ present: Set<Item>) -> [[Item]] {
        Group.allCases.map { g in Item.allCases.filter { group($0) == g && present.contains($0) } }.filter { !$0.isEmpty }
    }
}
