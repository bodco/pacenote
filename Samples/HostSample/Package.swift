// swift-tools-version:5.9
// HostSample: the smallest host app built on the Pacenote packages, so the package boundary is built on every gate.
// In this repository it depends on the packages by path; a host app in its own repository uses a tagged version
// (see Packages/PacenoteCalls/README.md, Versions and tags).
import PackageDescription

let package = Package(
    name: "HostSample",
    platforms: [.macOS(.v14)],
    dependencies: [
        .package(path: "../../Packages/PacenoteCalls"),
        .package(path: "../../Packages/PacenoteDesign"),
    ],
    targets: [
        .executableTarget(name: "HostSample", dependencies: [
            .product(name: "PacenoteCallsCore", package: "PacenoteCalls"),
            .product(name: "PacenoteDesign", package: "PacenoteDesign"),
        ]),
    ]
)
