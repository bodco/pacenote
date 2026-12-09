import Foundation
import LiveTipsCore

/// PB-208 QA: edge cases around DefaultProjectsFolder.resolve that the developer checks do not cover.
func defaultProjectsFolderQAPB208() {
    let home = "/Users/example-emily"
    var made: [String] = []
    var present = Set<String>()
    // the folder is made once even when resolve runs twice (step shown, then Continue)
    let a = DefaultProjectsFolder.resolve(current: "", home: home, exists: { present.contains($0) },
                                          create: { made.append($0); present.insert($0) })
    let b = DefaultProjectsFolder.resolve(current: a.workRoot, home: home, exists: { present.contains($0) },
                                          create: { made.append($0); present.insert($0) })
    expect(made.count == 1 && b.workRoot == a.workRoot && !b.created, "PB-208 QA: running the default twice makes the folder once")
    // ~/work wins over an existing Pacenote Projects
    let c = DefaultProjectsFolder.resolve(current: "", home: home,
                                          exists: { $0 == home + "/work" || $0 == home + "/Pacenote Projects" }, create: { _ in })
    expect(c.workRoot == "~/work", "PB-208 QA: ~/work wins over Pacenote Projects")
    // a denied folder is an error with an empty setting, not a success
    struct Denied: Error {}
    let d = DefaultProjectsFolder.resolve(current: "", home: home, exists: { _ in false }, create: { _ in throw Denied() })
    expect(d.workRoot.isEmpty && !d.created && d.error != nil, "PB-208 QA: a denied folder is an error with an empty setting")
}
