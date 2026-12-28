import XCTest
@testable import HubKit

final class InLineTests: XCTestCase {
    private let line = InLine()
    private let lock = NSLock()
    private var done: [String] = []

    /// a message on its way until `end`, once it stands in its line
    private func begin(_ to: String?, _ name: String, _ end: DispatchSemaphore?, _ group: DispatchGroup) {
        group.enter()
        Thread.detachNewThread { [self] in
            line.after(to) {
                if let end { end.wait() }
                lock.lock(); done.append(name); lock.unlock()
            }
            group.leave()
        }
        Thread.sleep(forTimeInterval: 0.1)
    }

    func testOneSessionInTheOrderWrittenOthersAtOnce() {
        let held = DispatchSemaphore(value: 0), all = DispatchGroup(), others = DispatchGroup()
        begin("maps", "one", held, all)
        for i in 2...5 { begin("maps", "\(i)", nil, all) }
        begin("tiles", "tiles", nil, others)
        begin(nil, "answer", nil, others)
        XCTAssertEqual(others.wait(timeout: .now() + 5), .success)
        lock.lock(); XCTAssertEqual(done, ["tiles", "answer"]); lock.unlock()
        held.signal()
        XCTAssertEqual(all.wait(timeout: .now() + 5), .success)
        XCTAssertEqual(done, ["tiles", "answer", "one", "2", "3", "4", "5"])
        XCTAssertEqual(line.after("maps") { 7 }, 7)
    }

    func testAFailureLetsTheNextOneGo() {
        struct Gone: Error {}
        XCTAssertThrowsError(try line.after("maps") { throw Gone() })
        XCTAssertEqual(line.after("maps") { 7 }, 7)
    }
}
