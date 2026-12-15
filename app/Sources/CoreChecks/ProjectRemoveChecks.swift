import Foundation
import LiveTipsCore

/// PB-196: removing a project whose folder is already gone (deleted in Finder) crashed Settings > Projects: the
/// project page and its card sections held an index into registry.projects and read projects[index] after the list
/// had shrunk (EXC_BREAKPOINT in ProjectCardSection.body). The views now find their project by slug and write through
/// update(slug:); this is what they read and write after the removal.
func projectRemoveMissingFolderPB196() {
    var reg = ProjectRegistry()
    let gone = "/nonexistent-pb196/Northwind"
    reg.projects = [Project(name: "Alpha", slug: "alpha", root: "/nonexistent-pb196/Alpha"),
                    Project(name: "Northwind", slug: "northwind", root: gone),
                    Project(name: "Zenith", slug: "zenith", root: "/nonexistent-pb196/Zenith")]
    expect(reg.project(slug: "northwind")?.root == gone, "PB-196: the page reads its project by slug while it exists")
    expect(ProjectRegistry.folderMissing(reg.projects[1]), "PB-196: a folder that is not on disk reads as missing")
    expect(!ProjectRegistry.folderMissing(Project(name: "Sample", slug: "s", root: NSTemporaryDirectory())), "PB-196: an existing folder is not missing")
    expect(!ProjectRegistry.folderMissing(Project(name: "Sample", slug: "s", root: "")), "PB-196: a project without a folder is not 'missing'")

    expect(reg.exclude(slug: "northwind"), "PB-196: a project with a missing folder is removed")
    expect(reg.projects.map { $0.slug } == ["alpha", "zenith"], "PB-196: it is gone from the list")
    expect(reg.excluded.contains(gone), "PB-196: its folder stays excluded from the scan")

    // the old page body is still alive after the removal: its reads give nil and its writes do nothing
    expect(reg.project(slug: "northwind") == nil, "PB-196: the removed project reads as nil, no trap")
    let before = reg.projects
    expect(!reg.update(slug: "northwind") { $0.name = "Edited"; $0.privateByDefault = true },
           "PB-196: a write to the removed project reports false")
    expect(reg.projects == before, "PB-196: a late write to the removed project does not touch the neighbour that took its index")
    expect(reg.projects[1].name == "Zenith", "PB-196: the project now at the old index keeps its own name")

    expect(reg.update(slug: "zenith") { $0.goal = "Ship it" }, "PB-196: a write to a project that is still there succeeds")
    expect(reg.project(slug: "zenith")?.goal == "Ship it", "PB-196: and lands on that project")
    expect(!reg.exclude(slug: "northwind"), "PB-196: removing it twice is a no-op")
}
