import Foundation
import LiveTipsCore

/// PB-196: removing a project whose folder is already gone (deleted in Finder) crashed Settings > Projects: the
/// card section read registry.projects[index] after the list had shrunk (EXC_BREAKPOINT in ProjectCardSection.body).
func projectRemoveMissingFolderPB196() {
    var reg = ProjectRegistry()
    let gone = "/nonexistent-pb196/Northwind"
    reg.projects = [Project(name: "Alpha", slug: "alpha", root: "/nonexistent-pb196/Alpha"),
                    Project(name: "Northwind", slug: "northwind", root: gone)]
    let staleIndex = 1
    expect(reg.project(at: staleIndex)?.slug == "northwind", "PB-196: the index reads the project while it exists")
    expect(ProjectRegistry.folderMissing(reg.projects[1]), "PB-196: a folder that is not on disk reads as missing")
    expect(!ProjectRegistry.folderMissing(Project(name: "Sample", slug: "s", root: NSTemporaryDirectory())), "PB-196: an existing folder is not missing")

    expect(reg.exclude(slug: "northwind"), "PB-196: a project with a missing folder is removed")
    expect(reg.projects.map { $0.slug } == ["alpha"], "PB-196: it is gone from the list")
    expect(reg.excluded.contains(gone), "PB-196: its folder stays excluded from the scan")
    // the stale view body reads the old index: it must be nil, not a trap
    expect(reg.project(at: staleIndex) == nil, "PB-196: a stale index after removal gives nil, no trap")
    expect(reg.project(at: -1) == nil, "PB-196: a negative index gives nil")
    expect(!reg.exclude(slug: "northwind"), "PB-196: removing it twice is a no-op")
}
