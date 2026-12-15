import Foundation
import LiveTipsCore

/// PB-208: why the testers had no projects folder. The onboarding folder step only took "~/work" when it already
/// existed and otherwise left the work folder empty; an empty work folder gives an empty parent, so the sample project
/// and "New project" had nowhere to go. DefaultProjectsFolder.resolve now fills an empty setting.
func defaultProjectsFolderPB208() {
    struct Boom: Error, LocalizedError { var errorDescription: String? { "Operation not permitted" } }
    let home = "/Users/example-mike"
    var made: [String] = []

    // the tester's Mac: no ~/work, nothing set -> the default folder is made and becomes the setting
    let a = DefaultProjectsFolder.resolve(current: "", home: home, exists: { _ in false }, create: { made.append($0) })
    expect(a.workRoot == "~/Pacenote Projects" && a.created && a.error == nil, "PB-208: no ~/work and no setting: Pacenote Projects is made and chosen")
    expect(made == [home + "/Pacenote Projects"], "PB-208: the folder is made in the home folder")
    // the old code left it empty here, and an empty root has no place for a project
    expect(ProjectWizardCore.parent(workRoot: "", workspaces: []) == "", "PB-208: with an empty work folder a new project had no parent (the cause)")
    expect(ProjectWizardCore.parent(workRoot: a.workRoot, workspaces: []).hasSuffix("/Pacenote Projects/My workspace"), "PB-208: with the default folder it has one")

    // an existing ~/work is kept as before; nothing is created
    made = []
    let b = DefaultProjectsFolder.resolve(current: "", home: home, exists: { $0 == home + "/work" }, create: { made.append($0) })
    expect(b.workRoot == "~/work" && !b.created && made.isEmpty, "PB-208: an existing ~/work stays the default")

    // an existing setting is never replaced, and nothing is created
    let c = DefaultProjectsFolder.resolve(current: "~/Clients", home: home, exists: { _ in false }, create: { made.append($0) })
    expect(c.workRoot == "~/Clients" && made.isEmpty, "PB-208: a work folder already set is left alone")

    // the folder is there from an earlier run: used, not made twice
    let d = DefaultProjectsFolder.resolve(current: "", home: home, exists: { $0 == home + "/Pacenote Projects" }, create: { made.append($0) })
    expect(d.workRoot == "~/Pacenote Projects" && !d.created && made.isEmpty, "PB-208: an existing Pacenote Projects is used as is")

    // a failure is reported, not swallowed, and the setting stays empty
    let e = DefaultProjectsFolder.resolve(current: "", home: home, exists: { _ in false }, create: { _ in throw Boom() })
    expect(e.workRoot == "" && e.error == "Operation not permitted" && !e.created, "PB-208: a folder that cannot be made gives the reason")
}
