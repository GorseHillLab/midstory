import XCTest
@testable import MidstoryKit

final class HomeChoiceTests: XCTestCase {
    let home = "/Users/user"

    func start(_ args: [String] = [], saved: String? = nil, exists: Bool = true) -> HomeChoice.Start {
        HomeChoice.start(arguments: args, remembered: saved, userHome: home, folderExists: { _ in exists })
    }

    func testNothingRememberedAsksAndDoesNotUseTheOldDefault() {
        XCTAssertEqual(start(), .ask(forgotten: nil))
        XCTAssertEqual(start(saved: ""), .ask(forgotten: nil))
        XCTAssertEqual(start(saved: "relative/path"), .ask(forgotten: nil))
    }

    func testRememberedFolderIsUsedWhileItExists() {
        XCTAssertEqual(start(saved: "/Users/user/Notes-home"), .use(path: "/Users/user/Notes-home", remember: false))
        XCTAssertEqual(start(saved: "/mnt/gone/home", exists: false), .ask(forgotten: "/mnt/gone/home"))
    }

    func testHomeFlagWinsAndIsNotRemembered() {
        XCTAssertEqual(start(["Midstory", "--home", "/tmp/h"], saved: "/Users/user/a"), .use(path: "/tmp/h", remember: false))
        XCTAssertEqual(start(["Midstory", "--home", "~/h"]), .use(path: "/Users/user/h", remember: false))
        XCTAssertEqual(start(["Midstory", "--home"]), .ask(forgotten: nil), "a flag with no value is ignored")
    }

    func assess(_ kind: HomeChoice.Kind, _ folder: String, config: Bool = false, empty: Bool = true) -> HomeChoice.Verdict {
        HomeChoice.assess(kind: kind, folder: folder, userHome: home, bundlePath: "/Applications/Midstory.app", hasConfig: config, isMissingOrEmpty: empty)
    }

    func testExistingNeedsAConfig() {
        XCTAssertEqual(assess(.existing, "/Users/user/mh", config: true), .useExisting(path: "/Users/user/mh"))
        if case .refuse(let why) = assess(.existing, "/Users/user/other", config: false) { XCTAssertTrue(why.contains("config.toml")) } else { XCTFail() }
    }

    func testNewNeedsAnEmptyOrMissingFolder() {
        XCTAssertEqual(assess(.new, "/Users/user/midstory-home/"), .makeNew(path: "/Users/user/midstory-home"))
        if case .refuse = assess(.new, "/Users/user/Documents", empty: false) {} else { XCTFail("a folder of other things is refused") }
        XCTAssertEqual(assess(.new, "/Users/user/mh", config: true, empty: false), .useExisting(path: "/Users/user/mh"),
                       "a home that is already there is used, never overwritten")
    }

    func testOddFoldersAreRefused() {
        for folder in ["/", "", "relative", "/Users/user", "/Users/user/", "/users/USER", "/Applications/Midstory.app", "/Applications/Midstory.app/Contents", "/Applications"] {
            if case .refuse = assess(.new, folder) {} else { XCTFail("\(folder) should be refused") }
        }
    }
}

final class MoveToApplicationsTests: XCTestCase {
    let home = "/Users/user"

    func decide(_ path: String, writable: Bool = true, declined: Bool = false, withHome: Bool = false, existing: Set<String> = []) -> MoveToApplications.Decision {
        MoveToApplications.decide(bundlePath: path, userHome: home, systemApplicationsWritable: writable, declinedForever: declined, launchedWithHome: withHome, exists: { existing.contains($0) })
    }

    func testInApplicationsNothingIsOffered() {
        XCTAssertEqual(decide("/Applications/Midstory.app"), .none)
        XCTAssertEqual(decide("/Users/user/Applications/Midstory.app"), .none)
        XCTAssertEqual(decide("/Applications/Utilities/Midstory.app"), .none)
    }

    func testALaunchWithHomeIsNeverOfferedAMove() {
        XCTAssertEqual(decide("/Users/user/Downloads/Midstory.app", withHome: true), .none)
        XCTAssertEqual(decide("/private/tmp/x/Midstory.app", withHome: true), .none)  // a temporary place: the install check still blocks services
        XCTAssertNotEqual(decide("/Users/user/Downloads/Midstory.app", withHome: false), .none)
    }

    func testADeveloperBuildIsNeverOfferedAMove() {
        for path in ["/Users/user/Code/x/apps/apple/build/Midstory.app", "/Users/user/Library/Developer/Xcode/DerivedData/Midstory-abc/Build/Products/Debug/Midstory.app",
                     "/Users/user/Code/x/Build/Midstory.app"] {
            XCTAssertEqual(decide(path), .none, path)
            XCTAssertEqual(decide(path, declined: true), .none, path)
        }
        // a folder merely named like it is not a build folder
        XCTAssertNotEqual(decide("/Users/user/Downloads/rebuild/Midstory.app"), .none)
        XCTAssertNotEqual(decide("/Users/user/Downloads/Midstory.app"), .none)
    }

    func testDownloadsOffersApplications() {
        XCTAssertEqual(decide("/Users/user/Downloads/Midstory.app"),
                       .offer(destination: "/Applications/Midstory.app", replacesExisting: false, mustMove: false, canRemoveOriginal: true))
    }

    func testNotWritableFallsBackToUserApplications() {
        XCTAssertEqual(decide("/Users/user/Downloads/Midstory.app", writable: false),
                       .offer(destination: "/Users/user/Applications/Midstory.app", replacesExisting: false, mustMove: false, canRemoveOriginal: true))
    }

    func testAnOldCopyThereIsSaidToBeReplaced() {
        if case .offer(_, let replaces, _, _) = decide("/Users/user/Downloads/Midstory.app", existing: ["/Applications/Midstory.app"]) {
            XCTAssertTrue(replaces)
        } else { XCTFail() }
    }

    func testBlockedPlacesMustMoveAndAreAskedEvenAfterDeclining() {
        let t = "/private/var/AppTranslocation/1234/d/Midstory.app"
        for path in [t, "/Volumes/Example/Midstory.app", "/tmp/Midstory.app"] {
            XCTAssertEqual(decide(path, declined: true),
                           .offer(destination: "/Applications/Midstory.app", replacesExisting: false, mustMove: true, canRemoveOriginal: false), path)
        }
    }

    func testDeclinedForeverStopsTheOfferOnlyForAnOrdinaryPlace() {
        XCTAssertEqual(decide("/Users/user/Downloads/Midstory.app", declined: true), .none)
    }

    func testNotABundleIsNeverOffered() {
        XCTAssertEqual(decide("/Users/user/dev/.build/debug/xctest"), .none)
    }
}

final class DeviceListingTests: XCTestCase {
    func record(_ id: String, _ name: String, kind: String = "app", seen: String = "2026-12-01T10:00:00Z") -> DeviceRecord {
        let json = #"{"id":"\#(id)","label":"\#(name) (mac)","name":"\#(name)","kind":"\#(kind)","platform":"mac","paired":"2026-11-01T10:00:00Z","last_seen":"\#(seen)"}"#
        return try! JSONDecoder().decode(DeviceRecord.self, from: Data(json.utf8))
    }

    func testOwnDevicesAreMarkedAndCannotBeForgotten() {
        let own = DeviceListing.ownIds(appToken: "app-token-1", windowToken: "window-token-1")
        XCTAssertEqual(own.count, 2)
        let appId = Proof.deviceId(token: "app-token-1"), winId = Proof.deviceId(token: "window-token-1")
        let list = [record(appId, "Midstory Mac app"), record(winId, "Midstory window", kind: "browser"), record("deadbeef", "Example phone")]
        let rows = DeviceListing.rows(list, ownIds: own)
        XCTAssertEqual(rows.map(\.isOwn), [true, true, false])
        XCTAssertEqual(rows.map(\.canForget), [false, false, true])
        XCTAssertFalse(DeviceListing.mayForget(id: appId, devices: list, ownIds: own))
        XCTAssertFalse(DeviceListing.mayForget(id: winId, devices: list, ownIds: own))
        XCTAssertTrue(DeviceListing.mayForget(id: "deadbeef", devices: list, ownIds: own))
        XCTAssertFalse(DeviceListing.mayForget(id: "00000000", devices: list, ownIds: own), "an id not on the list is never forgotten")
    }

    func testTheConfirmationNamesTheDevice() {
        let r = DeviceListing.rows([record("deadbeef", "Example phone")], ownIds: [])[0]
        XCTAssertTrue(r.forgetQuestion.contains("Example phone"))
        XCTAssertTrue(r.forgetDetail.contains("Example phone"))
    }

    func testLastSeenText() {
        let now = ISO8601DateFormatter().date(from: "2026-12-01T12:00:00Z")!
        XCTAssertEqual(DeviceListing.lastSeenText("2026-12-01T11:59:50Z", now: now), "just now")
        XCTAssertEqual(DeviceListing.lastSeenText("2026-12-01T11:55:00Z", now: now), "5 minutes ago")
        XCTAssertEqual(DeviceListing.lastSeenText("2026-12-01T11:00:00Z", now: now), "1 hour ago")
        XCTAssertEqual(DeviceListing.lastSeenText("2026-11-29T12:00:00Z", now: now), "2 days ago")
        XCTAssertEqual(DeviceListing.lastSeenText("", now: now), "never")
        XCTAssertEqual(DeviceListing.lastSeenText("yesterday-ish", now: now), "yesterday-ish")
    }
}

final class PairingWatchTests: XCTestCase {
    func record(_ id: String, _ name: String, kind: String) -> DeviceRecord {
        try! JSONDecoder().decode(DeviceRecord.self, from: Data(
            #"{"id":"\#(id)","label":"\#(name)","name":"\#(name)","kind":"\#(kind)","platform":"ios","paired":"","last_seen":""}"#.utf8))
    }

    func testANewAppDeviceIsFound() {
        let old = record("aaaaaaaa", "Midstory Mac app", kind: "app")
        let phone = record("bbbbbbbb", "Example phone", kind: "app")
        XCTAssertEqual(PairingWatch.newPhone(before: [old], after: [old, phone], ownIds: ["aaaaaaaa"])?.name, "Example phone")
    }

    func testNothingNewOrOnlyABrowserIsNotAPhone() {
        let old = record("aaaaaaaa", "Midstory Mac app", kind: "app")
        let browser = record("cccccccc", "Some browser", kind: "browser")
        XCTAssertNil(PairingWatch.newPhone(before: [old], after: [old], ownIds: []))
        XCTAssertNil(PairingWatch.newPhone(before: [old], after: [old, browser], ownIds: []))
    }

    func testTheAppsOwnNewDeviceIsNotAPhone() {
        let mine = record("dddddddd", "Midstory Mac app", kind: "app")
        XCTAssertNil(PairingWatch.newPhone(before: [], after: [mine], ownIds: ["dddddddd"]))
    }
}

final class MenuStatusItemTests: XCTestCase {
    func testWaitingQuestionsMakeTheLineAButtonForTheWaitingPage() {
        let item = MenuStatusItem(waiting: 1, statusLine: "1 waiting")
        XCTAssertTrue(item.enabled)
        XCTAssertEqual(item.action, .openWaiting)
        XCTAssertEqual(item.title, "1 waiting")  // said once, not "1 waiting — 1 waiting"
        XCTAssertEqual(MenuStatusItem(waiting: 2, statusLine: "Can't reach the Lookout").title, "2 waiting — Can't reach the Lookout")
        XCTAssertEqual(LookoutPages.waitingPath, "/")
    }

    func testNothingWaitingIsPlainText() {
        let item = MenuStatusItem(waiting: 0, statusLine: "All well")
        XCTAssertFalse(item.enabled)
        XCTAssertEqual(item.action, .none)
        XCTAssertEqual(item.title, "All well")
    }

    func testTheMenuBarItemIsNamedForVoiceOver() {
        XCTAssertEqual(MenuStatusItem.menuBarLabel(waiting: 0), "Midstory")
        XCTAssertEqual(MenuStatusItem.menuBarLabel(waiting: 2), "Midstory, 2 waiting")
    }
}

final class NotificationPlanTests: XCTestCase {
    func testTheFirstBlockingQuestionPostsTheCount() {
        XCTAssertEqual(NotificationPlan.decide(previousBlocking: 0, blocking: 1, allWell: false, statusFirstLine: "", lastAlert: ""),
                       NotificationPlan.Note(id: "blocking", body: "1 question is waiting for you."))
        XCTAssertEqual(NotificationPlan.decide(previousBlocking: 1, blocking: 3, allWell: false, statusFirstLine: "", lastAlert: "")?.body,
                       "3 questions are waiting for you.")
    }

    func testNoRiseNoBanner() {
        XCTAssertNil(NotificationPlan.decide(previousBlocking: 2, blocking: 2, allWell: false, statusFirstLine: "x", lastAlert: ""))
        XCTAssertNil(NotificationPlan.decide(previousBlocking: 2, blocking: 1, allWell: false, statusFirstLine: "x", lastAlert: ""))
    }

    func testAStatusAlertPostsOnceUntilItChanges() {
        XCTAssertEqual(NotificationPlan.decide(previousBlocking: 0, blocking: 0, allWell: false, statusFirstLine: "A job failed", lastAlert: "")?.id, "status")
        XCTAssertNil(NotificationPlan.decide(previousBlocking: 0, blocking: 0, allWell: false, statusFirstLine: "A job failed", lastAlert: "A job failed"))
        XCTAssertNil(NotificationPlan.decide(previousBlocking: 0, blocking: 0, allWell: true, statusFirstLine: "", lastAlert: ""))
    }

    func testNothingIsPostedWhenMacOSDeniesIt() {
        XCTAssertTrue(NotificationPlan.canShow(authorized: true, alertsOn: true))
        XCTAssertFalse(NotificationPlan.canShow(authorized: false, alertsOn: true))
        XCTAssertFalse(NotificationPlan.canShow(authorized: true, alertsOn: false))
    }
}
