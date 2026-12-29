import XCTest
@testable import HubKit

final class InLineTests: XCTestCase {
    private let line = InLine()
    private let lock = NSLock()
    private var done: [String] = []

    private func say(_ s: String) { lock.lock(); done.append(s); lock.unlock() }

    /// a message on its way until `end`, once it stands in its line
    private func begin(_ to: String?, _ name: String, _ end: DispatchSemaphore?, _ group: DispatchGroup, by: InLine? = nil, place: Int64 = 0) {
        group.enter()
        Thread.detachNewThread { [self] in
            (by ?? line).after(to, place: place, late: { say("\(name) late") }) {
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
        XCTAssertEqual(line.after("maps", place: 0, late: { 0 }) { 7 }, 7)
    }

    func testThoseThatWaitGoByTheirPlace() {
        let held = DispatchSemaphore(value: 0), all = DispatchGroup()
        begin("maps", "on its way", held, all, place: 9)   // (it left already: a lower one does not overtake it)
        for i: Int64 in [3, 5, 2, 4, 1] { begin("maps", "\(i)", nil, all, place: i) }
        held.signal()
        XCTAssertEqual(all.wait(timeout: .now() + 5), .success)
        XCTAssertEqual(done, ["on its way", "1", "2", "3", "4", "5"])
    }

    /// Two let go at once, the later one here first and nobody in the line: it lets the earlier one come.
    func testALaterOneThatCameFirstLetsTheEarlierOneCome() {
        let both = DispatchGroup()
        coming(2, before: 1, both, moment: 5)
        coming(1, before: 0, both)
        XCTAssertEqual(both.wait(timeout: .now() + 5), .success)
        XCTAssertEqual(done, ["1", "2"])
        let t0 = Date()
        line.hold(3, before: 1, moment: 5)   // it came already
        line.hold(0, before: 0, moment: 5)   // a page of before names none
        line.after(nil, place: 4, number: 4, late: {}) {}   // (one that belongs to no line)
        line.hold(5, before: 4, moment: 5)
        XCTAssertLessThan(Date().timeIntervalSince(t0), 1)
        line.hold(7, before: 6, moment: 0.05)   // it never comes: a moment, and the next goes
    }

    /// The second is here and waits for the first, which never comes: the third does not give the second up before that.
    func testOneThatIsHereAndWaitsItselfIsWaitedFor() {
        let both = DispatchGroup()
        coming(3, before: 2, both, moment: 0.5)
        coming(2, before: 1, both, moment: 1.2)
        XCTAssertEqual(both.wait(timeout: .now() + 5), .success)
        XCTAssertEqual(done, ["2", "3"])
    }

    /// a message of the page's `number`, once it waits
    private func coming(_ number: Int64, before: Int64, _ group: DispatchGroup, moment: TimeInterval = 1) {
        group.enter()
        Thread.detachNewThread { [self] in
            line.hold(number, before: before, moment: moment)
            line.after("maps", place: number, number: number, late: { say("late") }) { say("\(number)") }
            group.leave()
        }
        Thread.sleep(forTimeInterval: 0.1)
    }

    func testAFailureLetsTheNextOneGo() {
        struct Gone: Error {}
        XCTAssertThrowsError(try line.after("maps", place: 0, late: {}) { throw Gone() })
        XCTAssertEqual(line.after("maps", place: 0, late: { 0 }) { 7 }, 7)
    }

    /// Its turn did not come and it does its work late: the next one, let go meanwhile, does not overtake it.
    func testALateOneIsNotOvertakenByTheNext() {
        let short = InLine(most: 0.8), held = DispatchSemaphore(value: 0), first = DispatchGroup(), rest = DispatchGroup()
        begin("maps", "one", held, first, by: short)
        rest.enter()
        Thread.detachNewThread { [self] in
            short.after("maps", place: 2, late: {
                held.signal()   // the first one ends just now
                Thread.sleep(forTimeInterval: 0.2)
                say("2 late")
            }) { say("2") }
            rest.leave()
        }
        Thread.sleep(forTimeInterval: 0.5)
        begin("maps", "3", nil, rest, by: short, place: 3)
        XCTAssertEqual(rest.wait(timeout: .now() + 5), .success)
        XCTAssertEqual(first.wait(timeout: .now() + 5), .success)
        XCTAssertEqual(done, ["one", "2 late", "3"])
    }

    func testOneThatNeverEndsDoesNotHoldTheRestForGood() {
        let short = InLine(most: 0.4), held = DispatchSemaphore(value: 0), first = DispatchGroup(), rest = DispatchGroup()
        begin("maps", "one", held, first, by: short)
        for i in 2...3 { begin("maps", "\(i)", nil, rest, by: short) }
        XCTAssertEqual(rest.wait(timeout: .now() + 5), .success)
        lock.lock(); XCTAssertEqual(Set(done), ["2 late", "3 late"]); lock.unlock()
        held.signal()
        XCTAssertEqual(first.wait(timeout: .now() + 5), .success)
        XCTAssertEqual(short.after("maps", place: 0, late: { 0 }) { 7 }, 7)
    }
}
