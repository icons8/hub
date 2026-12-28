import XCTest
@testable import HubKit

final class InLineTests: XCTestCase {
    private let line = InLine()
    private let lock = NSLock()
    private var done: [String] = []

    private func say(_ s: String) { lock.lock(); done.append(s); lock.unlock() }

    /// a message on its way until `end`, once it stands in its line
    private func begin(_ to: String?, _ name: String, _ end: DispatchSemaphore?, _ group: DispatchGroup, by: InLine? = nil) {
        group.enter()
        Thread.detachNewThread { [self] in
            (by ?? line).after(to, late: { say("\(name) late") }) {
                if let end { end.wait() }
                say(name)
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
        XCTAssertEqual(line.after("maps", late: { 0 }) { 7 }, 7)
    }

    func testAFailureLetsTheNextOneGo() {
        struct Gone: Error {}
        XCTAssertThrowsError(try line.after("maps", late: {}) { throw Gone() })
        XCTAssertEqual(line.after("maps", late: { 0 }) { 7 }, 7)
    }

    func testOneThatNeverEndsDoesNotHoldTheRestForGood() {
        let short = InLine(most: 0.4), held = DispatchSemaphore(value: 0), first = DispatchGroup(), rest = DispatchGroup()
        begin("maps", "one", held, first, by: short)
        for i in 2...3 { begin("maps", "\(i)", nil, rest, by: short) }
        XCTAssertEqual(rest.wait(timeout: .now() + 5), .success)
        lock.lock(); XCTAssertEqual(Set(done), ["2 late", "3 late"]); lock.unlock()
        held.signal()
        XCTAssertEqual(first.wait(timeout: .now() + 5), .success)
        XCTAssertEqual(short.after("maps", late: { 0 }) { 7 }, 7)
    }
}
