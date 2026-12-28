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

    func testTheHubsWordIsWaitedForAndASilentHubIsNot() {
        let word = HubsWord(limit: 5), t0 = Date()
        DispatchQueue.global().asyncAfter(deadline: .now() + 0.2) { word.done() }
        word.wait()
        let took = Date().timeIntervalSince(t0)
        XCTAssertGreaterThan(took, 0.15)
        XCTAssertLessThan(took, 4)
        word.wait()   // said once, no more waiting

        let silent = HubsWord(limit: 0.3), t1 = Date()
        Thread.sleep(forTimeInterval: 0.2)
        silent.wait()
        let whole = Date().timeIntervalSince(t1)
        XCTAssertGreaterThan(whole, 0.25)
        XCTAssertLessThan(whole, 3, "counted from the asking, not from the wait")
        silent.wait()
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
