import XCTest
@testable import HubKit

final class FirstAsksTests: XCTestCase {
    /// A start whose document the phone gave: the strings twice (loaded ahead, then the page's own ask), and no more.
    func testAStartFromThePhoneHasItsStringsFromThePhoneToo() {
        var a = FirstAsks()
        XCTAssertTrue(a.take("doc"))
        a.given("doc")
        XCTAssertTrue(a.take("i18n"))
        a.given("i18n")
        XCTAssertTrue(a.take("i18n"), "the page's own ask after its preload: a silent hub does not hold the page")
        XCTAssertFalse(a.take("i18n"))
    }

    func testAReloadGoesToTheHubForBoth() {
        var a = FirstAsks()
        XCTAssertTrue(a.take("doc"))
        a.given("doc")
        XCTAssertTrue(a.take("i18n"))
        XCTAssertFalse(a.take("doc"), "the page reloads itself: a new version of the hub")
        XCTAssertFalse(a.take("i18n"), "never old strings under a new document")
        XCTAssertFalse(a.take("i18n"))
    }

    func testADocumentThePhoneDidNotHaveGivesNoSecondAsk() {
        var a = FirstAsks()
        XCTAssertTrue(a.take("doc"))   // no copy: the hub's own document
        XCTAssertTrue(a.take("i18n"))
        XCTAssertFalse(a.take("i18n"))
    }

    func testStartedAnewItIsAsAtTheOpenUnlessTheHubWantsTheSignIn() {
        var a = FirstAsks()
        for _ in 0..<2 {
            XCTAssertTrue(a.take("doc"))
            a.given("doc")
            XCTAssertTrue(a.take("i18n"))
            a.anew()
        }
        XCTAssertTrue(a.take("doc"))
        a.given("doc")
        a.fromHub()
        a.anew()
        XCTAssertFalse(a.take("i18n"))
        XCTAssertFalse(a.take("i18n"))
        XCTAssertFalse(a.take("doc"))
    }
}
