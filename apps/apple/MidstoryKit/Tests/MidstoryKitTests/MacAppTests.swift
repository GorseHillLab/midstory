import XCTest
@testable import MidstoryKit

// The logic of the Mac app that lives in the package (brief 8): navigation policy, the window's cookie, the install location,
// runtime commands, the CLI's JSON and the `midstory` command link. No test touches the keychain, a shell or the network.

private final class FakeKeychain: TokenStore, @unchecked Sendable {
    var items: [String: String] = [:]
    func token(forAccount account: String) throws -> String? { items[account] }
    func saveToken(_ token: String, forAccount account: String) throws { items[account] = token }
    func deleteToken(forAccount account: String) throws { items[account] = nil }
}

final class NavigationPolicyTests: XCTestCase {
    let origin = Origin.loopback(port: 8765)

    func testExactOriginIsAllowed() {
        XCTAssertEqual(NavigationPolicy.decide(URL(string: "http://127.0.0.1:8765/"), allowed: origin), .allow)
        XCTAssertEqual(NavigationPolicy.decide(URL(string: "http://127.0.0.1:8765/asks?x=1#top"), allowed: origin), .allow)
        XCTAssertEqual(NavigationPolicy.decide(URL(string: "HTTP://127.0.0.1:8765/setup"), allowed: origin), .allow)
    }

    func testAnotherPortOnTheSameHostIsOutside() {
        XCTAssertEqual(NavigationPolicy.decide(URL(string: "http://127.0.0.1:8766/"), allowed: origin), .openInBrowser)
        XCTAssertEqual(NavigationPolicy.decide(URL(string: "http://127.0.0.1/"), allowed: origin), .openInBrowser)
        XCTAssertEqual(NavigationPolicy.decide(URL(string: "http://127.0.0.1:80/"), allowed: origin), .openInBrowser)
    }

    func testAnotherHostIsOutside() {
        for text in ["https://example.com/", "http://localhost:8765/", "http://[::1]:8765/", "http://127.0.0.2:8765/",
                     "https://127.0.0.1:8765/", "http://127.0.0.1.example.com:8765/", "http://evil@127.0.0.1:8765/",
                     "http://127.0.0.1:8765@example.com/"] {
            XCTAssertEqual(NavigationPolicy.decide(URL(string: text), allowed: origin), .openInBrowser, text)
        }
    }

    func testFileAndOtherSchemesAreNeverLoadedOrOpened() {
        for text in ["file:///etc/hosts", "file://127.0.0.1:8765/x", "javascript:alert(1)", "data:text/html,hi", "ftp://127.0.0.1:8765/",
                     "midstory://asks/1", "x-apple.systempreferences:"] {
            let decision = NavigationPolicy.decide(URL(string: text), allowed: origin)
            XCTAssertEqual(decision, .block, text)
            XCTAssertNotEqual(decision, .allow, text)
        }
        XCTAssertEqual(NavigationPolicy.decide(nil, allowed: origin), .block)
    }

    func testTheSetupPortIsItsOwnOrigin() {
        XCTAssertEqual(NavigationPolicy.decide(URL(string: "http://127.0.0.1:8765/"), allowed: .loopback(port: 51234)), .openInBrowser)
        XCTAssertEqual(NavigationPolicy.decide(URL(string: "http://127.0.0.1:51234/setup"), allowed: .loopback(port: 51234)), .allow)
    }

    func testOriginOfAURL() {
        XCTAssertEqual(Origin(URL(string: "https://Example.com/x")!), Origin(scheme: "https", host: "example.com", port: 443))
        XCTAssertNil(Origin(URL(string: "file:///x")!))
        XCTAssertNil(Origin(URL(string: "http://u:p@127.0.0.1:1/")!))
        XCTAssertEqual(Origin.loopback(port: 9).url?.absoluteString, "http://127.0.0.1:9")
    }
}

final class BrowserCookieTests: XCTestCase {
    let base = "http://127.0.0.1:8765"

    func testTheCookieHoldsABrowserToken() throws {
        let keychain = FakeKeychain()
        let vault = BrowserTokenVault(store: keychain)
        try vault.save(BrowserTokenVault.fresh(fromBrowserPairing: "window-secret"), base: base)
        let token = try XCTUnwrap(try vault.load(base: base))
        let cookie = try BrowserCookie.make(token, for: .loopback(port: 8765))
        XCTAssertEqual(cookie.name, "midstory_device")
        XCTAssertEqual(cookie.value, "window-secret")
        XCTAssertEqual(cookie.domain, "127.0.0.1")
        XCTAssertEqual(cookie.path, "/")
        XCTAssertTrue(cookie.isHTTPOnly)
        XCTAssertFalse(cookie.isSecure)
        XCTAssertEqual(cookie.sameSitePolicy, .sameSiteStrict)
        XCTAssertNil(cookie.expiresDate, "a session cookie in a non-persistent store")
    }

    func testTheAppsBearerTokenIsNeverGivenToTheWindow() throws {
        let keychain = FakeKeychain()
        let vault = BrowserTokenVault(store: keychain)
        // The app's own token sits under the base address with no prefix (design, section 2).
        try keychain.saveToken("app-bearer-secret", forAccount: base)
        XCTAssertNil(try vault.load(base: base), "the window's slot is not the app's slot")
        // Even if the app's token were written into the window's slot, it carries no browser mark and is refused.
        try keychain.saveToken("app-bearer-secret", forAccount: BrowserTokenVault.account(forBase: base))
        XCTAssertNil(try vault.load(base: base))
        XCTAssertNotEqual(BrowserTokenVault.account(forBase: base), base)
        // And an empty browser slot gives nothing.
        try keychain.saveToken("browser:", forAccount: BrowserTokenVault.account(forBase: base))
        XCTAssertNil(try vault.load(base: base))
    }

    func testTheWindowsTokenDoesNotComeBackAsTheAppsToken() throws {
        let keychain = FakeKeychain()
        try BrowserTokenVault(store: keychain).save(BrowserTokenVault.fresh(fromBrowserPairing: "w"), base: base)
        XCTAssertNil(try keychain.token(forAccount: base))
    }

    func testNoCookieForAnotherHostOrHTTPS() throws {
        let token = BrowserTokenVault.fresh(fromBrowserPairing: "w")
        XCTAssertThrowsError(try BrowserCookie.make(token, for: Origin(scheme: "https", host: "example." + "ts.net", port: 443)))
        XCTAssertThrowsError(try BrowserCookie.make(token, for: Origin(scheme: "http", host: "localhost", port: 8765)))
    }
}

final class InstallLocationTests: XCTestCase {
    func testApplicationsIsFine() {
        XCTAssertEqual(InstallLocation.check(bundlePath: "/Applications/Midstory.app"), .ok)
        XCTAssertEqual(InstallLocation.check(bundlePath: "/Users/user/Applications/Midstory.app"), .ok)
        XCTAssertEqual(InstallLocation.check(bundlePath: "/Users/user/Code/example/apps/apple/build/Midstory.app"), .ok)
        XCTAssertNil(InstallLocation.ok.explanation)
    }

    func testTranslocatedIsRefused() {
        let path = "/private/var/folders/ab/T/AppTranslocation/1A2B/d/Midstory.app"
        XCTAssertEqual(InstallLocation.check(bundlePath: path), .translocated)
        XCTAssertEqual(InstallLocation.check(bundlePath: "/Users/user/x/apptranslocation/y/Midstory.app"), .translocated)
        XCTAssertFalse(InstallLocation.translocated.isAllowed)
        XCTAssertTrue(InstallLocation.translocated.explanation?.contains("Applications") == true)
    }

    func testTemporaryAndDiskImagePathsAreRefused() {
        for path in ["/tmp/Midstory.app", "/private/tmp/x/Midstory.app", "/var/folders/ab/cd/T/Midstory.app",
                     "/private/var/folders/ab/cd/T/Midstory.app", "/Volumes/example/Midstory.app",
                     "/Applications/../tmp/Midstory.app", "/TMP/Midstory.app"] {
            XCTAssertEqual(InstallLocation.check(bundlePath: path), .temporary, path)
        }
        XCTAssertEqual(InstallLocation.check(bundlePath: "/Users/user/scratch/Midstory.app", extraTemporary: ["/Users/user/scratch/"]), .temporary)
        XCTAssertEqual(InstallLocation.check(bundlePath: "/Users/user/scratch2/Midstory.app", extraTemporary: ["/Users/user/scratch"]), .ok)
        XCTAssertFalse(InstallLocation.temporary.isAllowed)
    }
}

final class RuntimeCommandTests: XCTestCase {
    let commands = RuntimeCommands(
        runtimeRoot: "/Applications/Midstory.app/Contents/Resources/runtime/", home: "/Users/user/My Home;rm -rf",
        pathFolders: ["/opt/homebrew/bin", "/usr/bin"],
        environment: ["HOME": "/Users/user", "PYTHONPATH": "/evil", "PYTHONHOME": "/evil", "DYLD_INSERT_LIBRARIES": "/evil", "LANG": "en_US.UTF-8"])

    func testTheWindowsServicesCheckAsksForPlainWordsWithNoPaths() {
        let args = commands.scheduleCheck().arguments
        XCTAssertEqual(Array(args.dropFirst(4).prefix(3)), ["schedule", "check", "--plain"])
    }

    func testEveryCommandIsAnArgumentListOnTheBundledPython() {
        let all: [RuntimeCommand] = [commands.setupApp(), commands.setupApp(port: 8790), commands.pair(kind: "app", ttl: 120),
                                     commands.revoke(code: "abc_DEF-123"), commands.devices(), commands.forget(deviceId: "ab12cd34"),
                                     commands.scheduleCheck(), commands.scheduleRestart(), commands.scheduleUninstall(),
                                     commands.scheduleInstall(), commands.scheduleInstall(takeOver: true), commands.doctor()]
        for c in all {
            XCTAssertEqual(c.executable, "/Applications/Midstory.app/Contents/Resources/runtime/bin/python3")
            XCTAssertEqual(Array(c.arguments.prefix(4)), ["-I", "-B", "-m", "midstory"], "no shell, -I first")
            XCTAssertFalse(c.arguments.contains("-c"))
            XCTAssertFalse(c.arguments.contains("sh"))
            // The home is one argument after --home, with no quoting, however odd the folder name is.
            let i = try? XCTUnwrap(c.arguments.firstIndex(of: "--home"))
            XCTAssertEqual(i.map { c.arguments[$0 + 1] }, "/Users/user/My Home;rm -rf")
            XCTAssertEqual(c.arguments.last, "/Users/user/My Home;rm -rf")
        }
    }

    func testTheExactArgumentsOfEachCall() {
        let h = ["--home", "/Users/user/My Home;rm -rf"]
        let head = ["-I", "-B", "-m", "midstory"]
        XCTAssertEqual(commands.setupApp().arguments, head + ["setup", "--app"] + h)
        XCTAssertEqual(commands.setupApp(port: 8790).arguments, head + ["setup", "--app", "--port", "8790"] + h)
        XCTAssertEqual(commands.pair(kind: "app", ttl: 120).arguments, head + ["lookout", "pair", "--json", "--kind", "app", "--ttl", "120"] + h)
        XCTAssertEqual(commands.pair(kind: "browser", ttl: 30).arguments, head + ["lookout", "pair", "--json", "--kind", "browser", "--ttl", "30"] + h)
        XCTAssertEqual(commands.revoke(code: "c0de").arguments, head + ["lookout", "pair", "--json", "--revoke", "c0de"] + h)
        XCTAssertEqual(commands.devices().arguments, head + ["lookout", "devices", "--json"] + h)
        XCTAssertEqual(commands.scheduleUninstall().arguments, head + ["schedule", "uninstall"] + h)
        XCTAssertEqual(commands.scheduleRestart().arguments, head + ["schedule", "restart"] + h)
        XCTAssertEqual(commands.scheduleInstall().arguments, head + ["schedule", "install"] + h)
        XCTAssertEqual(commands.scheduleInstall(takeOver: true).arguments, head + ["schedule", "install", "--take-over"] + h)
    }

    func testTheEnvironmentIsTheLoginPathAndAShortAllowList() {
        let env = commands.devices().environment
        XCTAssertEqual(env["PATH"], "/opt/homebrew/bin:/usr/bin")
        XCTAssertEqual(env["HOME"], "/Users/user")
        XCTAssertEqual(env["LANG"], "en_US.UTF-8")
        XCTAssertNil(env["PYTHONPATH"])
        XCTAssertNil(env["PYTHONHOME"])
        XCTAssertNil(env["DYLD_INSERT_LIBRARIES"])
    }

    func testClaudesFolderJoinsThePath() {
        XCTAssertEqual(RuntimeCommands.pathFolders(login: ["/usr/bin"], claudePath: "/Users/user/.nvm/bin/claude"), ["/usr/bin", "/Users/user/.nvm/bin"])
        XCTAssertEqual(RuntimeCommands.pathFolders(login: ["/usr/bin"], claudePath: "/usr/bin/claude"), ["/usr/bin"])
        XCTAssertEqual(RuntimeCommands.pathFolders(login: ["/usr/bin"], claudePath: nil), ["/usr/bin"])
        XCTAssertEqual(RuntimeCommands.pathFolders(login: ["/usr/bin"], claudePath: "claude"), ["/usr/bin"])
    }
}

final class CLIOutputTests: XCTestCase {
    // Samples captured from `midstory lookout pair --json`, `lookout devices --json` and `setup --app` (invented home).
    let local = #"{"link": "http://127.0.0.1:8765/pair/oi_ArHoMPsI5Yp0_Gb807-Q0SoHl0gB_", "code": "oi_ArHoMPsI5Yp0_Gb807-Q0SoHl0gB_", "base_url": "http://127.0.0.1:8765", "kind": "app", "expires_at": "2026-12-02T09:25:15Z"}"#
    let tailnet = #"{"link": "https://pat-mac.example.ts.net/pair/AbCdEfGh12345678", "code": "AbCdEfGh12345678", "base_url": "https://pat-mac.example.ts.net", "kind": "app", "expires_at": "2026-12-02T09:25:15Z"}"#

    func testPairCodeDecodes() throws {
        let p = try CLIOutput.pairCode("note: something\n" + local + "\n")
        XCTAssertEqual(p.code, "oi_ArHoMPsI5Yp0_Gb807-Q0SoHl0gB_")
        XCTAssertEqual(p.kind, "app")
        XCTAssertEqual(p.localOrigin(defaultPort: 9999), .loopback(port: 8765))
        XCTAssertNil(p.qrPayload, "a loopback base can't be reached by a phone: explain Tailscale instead of drawing a code")
        XCTAssertThrowsError(try CLIOutput.pairCode("no json here"))
    }

    func testTailnetBaseGivesAQRAndALocalOriginOnTheDefaultPort() throws {
        let p = try CLIOutput.pairCode(tailnet)
        XCTAssertEqual(p.localOrigin(defaultPort: 8765), .loopback(port: 8765))
        let payload = try XCTUnwrap(p.qrPayload)
        XCTAssertEqual(payload, "midstory-pair:v1?url=https%3A%2F%2Fpat-mac.example.ts.net&code=AbCdEfGh12345678")
        let link = try PairingLink.parse(payload)
        XCTAssertEqual(link.host, "pat-mac.example.ts.net")
        XCTAssertEqual(link.code, "AbCdEfGh12345678")
        XCTAssertTrue(link.isTailscaleHost)
    }

    func testRevokeDecodes() throws {
        XCTAssertEqual(try CLIOutput.revoke(#"{"revoked": true}"#), RevokeResult(revoked: true))
        XCTAssertEqual(try CLIOutput.revoke(#"{"revoked": false}"#).revoked, false)
    }

    func testDevicesIsABareArraySpreadOverLines() throws {
        XCTAssertEqual(try CLIOutput.devices("[]\n"), [])
        let text = """
        [
          {
            "id": "ab12cd34",
            "label": "Midstory window",
            "name": "Midstory window",
            "kind": "browser",
            "platform": "mac",
            "paired": "2026-12-02T09:00:00Z",
            "last_seen": "2026-12-02T09:10:00Z"
          },
          {
            "id": "ef56ab78",
            "label": "Pat's phone",
            "name": "Pat's phone",
            "kind": "app",
            "platform": "iphone",
            "paired": "2026-12-02T09:20:00Z",
            "last_seen": ""
          }
        ]
        """
        let devices = try CLIOutput.devices(text)
        XCTAssertEqual(devices.map(\.id), ["ab12cd34", "ef56ab78"])
        XCTAssertEqual(devices[1].platform, "iphone")
        let fresh = CLIOutput.newDevices(before: [devices[0]], after: devices)
        XCTAssertEqual(fresh.map(\.name), ["Pat's phone"])
        XCTAssertThrowsError(try CLIOutput.devices("none"))
    }

    func testSetupLinkMustBeTheLoopbackItNames() throws {
        let ok = try CLIOutput.setupLink(#"{"link": "http://127.0.0.1:51234/setup/Zm9vYmFy", "port": 51234}"# + "\nSetup runs only on this computer.\n")
        XCTAssertEqual(ok.port, 51234)
        XCTAssertEqual(ok.url?.absoluteString, "http://127.0.0.1:51234/setup/Zm9vYmFy")
        for bad in [#"{"link": "http://127.0.0.1:9/setup/x", "port": 51234}"#,
                    #"{"link": "https://example.com/setup/x", "port": 443}"#,
                    #"{"link": "http://127.0.0.1:51234/other", "port": 51234}"#,
                    #"{"link": "file:///etc/hosts", "port": 0}"#] {
            XCTAssertNil(try CLIOutput.setupLink(bad).url, bad)
        }
    }
}

final class CommandLinkTests: XCTestCase {
    let launcher = "/Applications/Midstory.app/Contents/Resources/midstory"
    let link = "/Users/user/.local/bin/midstory"

    func testNothingThereMeansCreate() {
        XCTAssertEqual(CommandLink.decide(existing: .absent, launcher: launcher, linkPath: link), .create)
    }

    func testOurOwnLinkIsKeptOrMoved() {
        XCTAssertEqual(CommandLink.decide(existing: .symlink(target: launcher), launcher: launcher, linkPath: link), .alreadyInstalled)
        XCTAssertEqual(CommandLink.decide(existing: .symlink(target: "/Users/user/Downloads/Midstory.app/Contents/Resources/midstory"),
                                          launcher: launcher, linkPath: link), .replaceOurOwn)
    }

    func testAnotherMidstoryIsNeverOverwritten() {
        let uv = "/Users/user/.local/share/uv/tools/midstory/bin/midstory"
        for existing: CommandLinkState in [.symlink(target: uv), .symlink(target: "../share/midstory"), .regularFile, .directory,
                                           .symlink(target: "/opt/Midstory.app/Contents/MacOS/midstory"),
                                           .symlink(target: "/opt/Midstory/Contents/Resources/midstory"),
                                           .symlink(target: "Midstory.app/Contents/Resources/midstory")] {
            if case .refuse(let why) = CommandLink.decide(existing: existing, launcher: launcher, linkPath: link) {
                XCTAssertTrue(why.contains(link))
                XCTAssertTrue(why.contains("left it alone"))
            } else {
                XCTFail("should refuse \(existing)")
            }
        }
        if case .refuse(let why) = CommandLink.decide(existing: .symlink(target: uv), launcher: launcher, linkPath: link) {
            XCTAssertTrue(why.contains(uv), "it says where the other one points")
        }
    }

    func testTheLauncherConstantIsTheScriptBuildMacCopies() throws {
        // MacAppTests.swift is at apps/apple/MidstoryKit/Tests/MidstoryKitTests/; the script is at apps/apple/scripts/.
        let url = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("scripts/midstory-launcher.sh")
        let onDisk = try String(contentsOf: url, encoding: .utf8)
        XCTAssertEqual(onDisk, CommandLink.launcherScript)
    }

    func testTheLauncherScriptIsAnArgumentListWithTheFlags() {
        let s = CommandLink.launcherScript
        XCTAssertTrue(s.hasPrefix("#!/bin/sh\n"))
        XCTAssertTrue(s.contains(#"exec "$here/runtime/bin/python3" -I -B -m midstory "$@""#))
        XCTAssertTrue(s.contains("readlink"), "it finds the bundle through the link in ~/.local/bin")
    }
}
