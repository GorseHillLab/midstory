// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "MidstoryKit",
    platforms: [.macOS(.v14), .iOS(.v17), .watchOS(.v10)],
    products: [
        .library(name: "MidstoryKit", targets: ["MidstoryKit"]),
    ],
    targets: [
        .target(name: "MidstoryKit"),
        .testTarget(name: "MidstoryKitTests", dependencies: ["MidstoryKit"]),
    ]
)
