import XCTest
@testable import HubKit

/// The hello's limit beside a page from the phone — the same cases as the Android side's HelloLimitTest.
final class HelloLimitTests: XCTestCase {
    func testAHubThatNeverAnswersIsSaidOutOfReach() {
        XCTAssertEqual(HelloLimit().due(covering: true, failed: false, seen: false), "unreachable")
    }

    func testAnEarlyFailureIsSaidWithItsReason() {
        let l = HelloLimit()
        l.failedEarly("offline")
        XCTAssertEqual(l.due(covering: true, failed: false, seen: false), "offline")
    }

    func testAFailureSaidAlreadyOrAPageShownStays() {
        XCTAssertNil(HelloLimit().due(covering: true, failed: true, seen: false))
        XCTAssertNil(HelloLimit().due(covering: false, failed: false, seen: true))
        XCTAssertNil(HelloLimit().due(covering: false, failed: false, seen: false), "a screen on its way out")
    }

    /// The limit came while the hello was still out: one that fails after it is over (the window asks its own again later).
    func testAHelloThatFailsAfterTheLimitIsOver() {
        let l = HelloLimit()
        XCTAssertFalse(l.passed)
        XCTAssertNil(l.due(covering: false, failed: false, seen: true))
        l.failedEarly("channel")
        XCTAssertTrue(l.passed)
    }

    /// "Try again" before the hello was in: the page's new wait is not cut by the first hello's limit.
    func testAPageStartedAgainIsNotCut() {
        let l = HelloLimit()
        l.retried()
        XCTAssertNil(l.due(covering: true, failed: false, seen: false))
    }

    /// A blip failed the hello, the hello asked again was answered: a big hub's state takes its own longer limit.
    func testAHubThatAnsweredAHelloAskedAgainIsNotCut() {
        let l = HelloLimit()
        l.failedEarly("channel")
        l.heard()
        XCTAssertNil(l.due(covering: true, failed: false, seen: false))
    }

    /// The page was on the screen, then covered again (its process brought back): its own wait, not the hello's.
    func testAPageSeenOnceAndCoveredAgainIsNotCut() {
        XCTAssertNil(HelloLimit().due(covering: true, failed: false, seen: true))
    }
}
