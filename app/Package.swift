// swift-tools-version:5.9
// LiveTips.app M0 skeleton: menu bar app, permission probe, helper supervision with heartbeat.
// Builds with the Command Line Tools (no Xcode): `swift build -c release`.
// 0.16.0 (D3, updates): Sparkle 2 from SwiftPM; bundle.sh copies Sparkle.framework into Contents/Frameworks.
import PackageDescription

let package = Package(
    name: "LiveTips",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "LiveTips", targets: ["LiveTips"]),
    ],
    dependencies: [
        .package(url: "https://github.com/sparkle-project/Sparkle", from: "2.6.0"),
        // PB-144: the themes and the shared SwiftUI components (Packages/PacenoteDesign), by path from this repo
        .package(path: "../Packages/PacenoteDesign"),
        // PB-145: the call parts another Mac app uses too (host protocol, meeting call lock, start plan, calendar, brief
        // freshness, call end and sync, AI routes), by path
        .package(path: "../Packages/PacenoteCalls"),
    ],
    targets: [
        // PB-145 stage 2: the core uses the package's brief freshness and AI route order (AIRouteAdapter)
        .target(name: "LiveTipsCore", dependencies: [.product(name: "PacenoteCallsCore", package: "PacenoteCalls")]),
        .executableTarget(name: "LiveTips", dependencies: ["LiveTipsCore", .product(name: "Sparkle", package: "Sparkle"),
                                                           .product(name: "PacenoteDesign", package: "PacenoteDesign"),
                                                           .product(name: "PacenoteCallsCore", package: "PacenoteCalls")],
                          linkerSettings: [.unsafeFlags(["-Xlinker", "-rpath", "-Xlinker", "@executable_path/../Frameworks"])]),
        .executableTarget(name: "CoreChecks", dependencies: ["LiveTipsCore", .product(name: "PacenoteCallsCore", package: "PacenoteCalls")]),
    ]
)
