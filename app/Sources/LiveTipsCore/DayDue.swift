// The Tasks screen of the style Daybook: when a task is due, as the group it stands in.

import Foundation

public enum DayDue: String, CaseIterable {
    case overdue, today, week, later, none, done

    /// Overdue, today, up to Sunday of this week, later, no date. A finished task is never overdue: it has its own group.
    public static func of(_ due: Date?, done: Bool, now: Date, calendar cal: Calendar = .current) -> DayDue {
        if done { return .done }
        guard let due else { return .none }
        let today = cal.startOfDay(for: now), day = cal.startOfDay(for: due)
        if day < today { return .overdue }
        if day == today { return .today }
        let back = (cal.component(.weekday, from: today) + 5) % 7          // days since Monday, on any calendar setting
        guard let next = cal.date(byAdding: .day, value: 7 - back, to: today) else { return .later }
        return day < next ? .week : .later
    }
}
