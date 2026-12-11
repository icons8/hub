import XCTest
@testable import HubKit

/// The colour of a hub from the shell: only "#rrggbb" is a colour — the same cases as the Android side's HubColorTest.
final class HubColorTests: XCTestCase {
    func testOnlyAHexColourIsTaken() {
        XCTAssertEqual(HubColor("#0a8a78"), HubColor("#0A8A78"))
        let c = HubColor("#d0489c")
        XCTAssertEqual([c?.red, c?.green, c?.blue], [0xd0, 0x48, 0x9c])
        XCTAssertEqual(c?.hex, "#d0489c")
        XCTAssertEqual(HubColor("#0A8A78")?.hex, "#0a8a78", "the page gets it in lower case")
        for bad in [nil, "", "#", "0a8a78", "#0a8a7", "#0a8a788", "#0a8a7g", "red", "#+a8a78", "#0a8a78 ", "url(//x.test/a)", "#\u{0661}a8a78"] as [String?] {
            XCTAssertNil(HubColor(bad), bad ?? "nil")
        }
    }
}
