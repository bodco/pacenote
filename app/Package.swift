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
    ],
    targets: [
        .target(name: "LiveTipsCore"),
        .executableTarget(name: "LiveTips", dependencies: ["LiveTipsCore", .product(name: "Sparkle", package: "Sparkle"),
                                                           .product(name: "PacenoteDesign", package: "PacenoteDesign")],
                          linkerSettings: [.unsafeFlags(["-Xlinker", "-rpath", "-Xlinker", "@executable_path/../Frameworks"])]),
        .executableTarget(name: "CoreChecks", dependencies: ["LiveTipsCore"]),
    ]
)
