import Foundation
import LiveTipsCore

// PB-186: the system window picker. The clicked window is the recorded one (by window ID), a cancel changes nothing,
// and a picker that cannot say which window it meant opens the list instead of guessing.
func windowPickPB186() {
    typealias W = WindowPick.Window
    let mine: Int32 = 100
    let a = W(id: 11, pid: 200, x: 0, y: 0, width: 900, height: 600)
    let b = W(id: 12, pid: 200, x: 0, y: 0, width: 900, height: 600)      // another window of the same app, same size and place
    let c = W(id: 13, pid: 300, x: 50, y: 40, width: 800, height: 500)
    let own = W(id: 14, pid: mine, x: 50, y: 40, width: 800, height: 500)
    let all = [a, b, c, own]
    let none: [UInt32] = []

    // 1. the picker names the window ID (macOS 15.2 and later): that exact window, not its twin
    expect(WindowPick.resolve(ids: [12], rect: nil, windows: all, ownPid: mine) == .window(12), "pick: the clicked ID is the recorded one")
    expect(WindowPick.resolve(ids: [11], rect: nil, windows: all, ownPid: mine) == .window(11), "pick: the other twin")
    expect(WindowPick.resolve(ids: [14], rect: nil, windows: all, ownPid: mine) == .list, "pick: Pacenote's own window is never taken")
    expect(WindowPick.resolve(ids: [99], rect: nil, windows: all, ownPid: mine) == .window(99), "pick: an ID the list does not have is still the ID")
    // 2. no ID (macOS 14 to 15.1): the one window with that rectangle, else the list
    expect(WindowPick.resolve(ids: none, rect: .init(x: 50, y: 40, width: 800, height: 500), windows: all, ownPid: mine) == .window(13), "pick: unique rectangle")
    expect(WindowPick.resolve(ids: none, rect: .init(x: 0.4, y: 0, width: 900, height: 599.6), windows: [a, c], ownPid: mine) == .window(11), "pick: rectangle within a point")
    expect(WindowPick.resolve(ids: none, rect: .init(x: 0, y: 0, width: 900, height: 600), windows: all, ownPid: mine) == .list, "pick: two windows fit, never guess")
    expect(WindowPick.resolve(ids: none, rect: .init(x: 7, y: 7, width: 10, height: 10), windows: all, ownPid: mine) == .list, "pick: no window fits")
    expect(WindowPick.resolve(ids: none, rect: nil, windows: all, ownPid: mine) == .list, "pick: nothing to go by")
    // 3. cancel and failure
    let prev: UInt32? = 13
    expect(WindowPick.apply(.cancelled, previous: prev) == .init(selection: 13, openList: false), "pick: cancel keeps the old window")
    expect(WindowPick.apply(.cancelled, previous: nil) == .init(selection: nil, openList: false), "pick: cancel with nothing before keeps nothing")
    expect(WindowPick.apply(.failed, previous: prev) == .init(selection: 13, openList: true), "pick: a failed picker opens the list, keeps the old window")
    expect(WindowPick.apply(.picked(12), previous: prev) == .init(selection: 12, openList: false), "pick: the click replaces the old window")
    expect(WindowPick.apply(.unresolved, previous: prev) == .init(selection: 13, openList: true), "pick: an unclear click opens the list")
}
