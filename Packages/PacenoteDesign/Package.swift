// swift-tools-version:5.9
// PacenoteDesign: the Pacenote themes (Classic, Roadbook, Broadsheet, Volya; Light and Dark) and the shared SwiftUI
// components (cards, badges, buttons, section heads, the mark). The app depends on it by path; another Mac app depends
// on a released version (VERSION, CHANGELOG.md, tag scheme in README.md). The token values are generated from
// design/themes by scripts/gen-theme.py: do not edit PNTheme+Tokens.swift by hand.
import PackageDescription

let package = Package(
    name: "PacenoteDesign",
    platforms: [.macOS(.v14)],
    products: [
        .library(name: "PacenoteDesign", targets: ["PacenoteDesign"]),
    ],
    targets: [
        .target(name: "PacenoteDesign"),
    ]
)
