import Foundation
import XCTest
@testable import HubKit

/// The servers of a hub: what of hello's list is taken, when the chosen one becomes the way, when the other one takes over —
/// the same cases as the Android side's.
final class ServerWayTests: XCTestCase {
    private let us = "s1.connect.example.com", eu = "e1.connect.example.com"
    private struct Err: Error, Equatable { let s: String }

    private func hello(_ servers: Any?) -> Data {
        var o: [String: Any] = ["v": 1, "name": "Hub"]
        if let servers { o["servers"] = servers }
        return try! JSONSerialization.data(withJSONObject: o)
    }

    private func moved() -> ServerWay {
        let w = ServerWay(paired: us)
        w.learned([eu, us])
        for f in [false, true] { XCTAssertEqual(w.toTry(files: f), eu); XCTAssertTrue(w.tried(eu, files: f, ok: true)) }
        return w
    }

    func testOnlyAddressesBesideThePairedOneAreTaken() {
        XCTAssertEqual(ServerWay.of(hello: hello([eu, us]), paired: us), [eu, us])
        XCTAssertEqual(ServerWay.of(hello: hello([us, eu]), paired: us), [us, eu])
        XCTAssertEqual(ServerWay.of(hello: hello([eu]), paired: us), [eu, us], "the paired one stays whatever the hub says")
        for bad in ["e1.connect.example.org", "e1.evil.example.com", "a.e1.connect.example.com", "connect.example.com",
                    ".connect.example.com", "e1.connect.example.com.", "E1.connect.example.com", "e1/x.connect.example.com",
                    "e1.connect.example.com:444", "-e.connect.example.com", "xconnect.example.com"] {
            XCTAssertNil(ServerWay.of(hello: hello([bad, us]), paired: us), bad)
        }
        XCTAssertEqual(ServerWay.of(hello: hello(["e1.evil.example", eu, us]), paired: us), [eu, us])
        for none in [nil, [], [us], [us, us], "e1", [1, 2]] as [Any?] { XCTAssertNil(ServerWay.of(hello: hello(none), paired: us)) }
        XCTAssertNil(ServerWay.parse(["other.com", "host.com"], paired: "host.com"), "a whole zone is no domain of a service")
    }

    func testTheChosenOneIsTheWayOnlyAfterItAnswered() {
        let w = ServerWay(paired: us)
        XCTAssertEqual(w.plan(files: false).now, us)
        XCTAssertNil(w.plan(files: false).other)
        XCTAssertNil(w.toTry(files: false))
        XCTAssertTrue(w.learned([eu, us]))
        XCTAssertEqual(w.plan(files: false), .init(now: us, other: eu, gen: w.plan(files: true).gen), "at once a second way, not the first")
        XCTAssertEqual(w.toTry(files: false), eu)
        XCTAssertNil(w.toTry(files: false), "one ask at a time")
        XCTAssertFalse(w.tried(eu, files: false, ok: false))
        XCTAssertNil(w.toTry(files: false), "not again by itself")
        XCTAssertFalse(w.learned([eu, us]))
        XCTAssertEqual(w.toTry(files: false), eu, "the next hello tries again")
        XCTAssertTrue(w.tried(eu, files: false, ok: true))
        XCTAssertEqual(w.plan(files: false).now, eu)
        XCTAssertEqual(w.plan(files: true).now, us, "Files on its own")
    }

    func testTheWayIsKeptAndForgottenWithTheHubsWord() {
        let w = moved()
        XCTAssertEqual(ServerWay(paired: us, saved: w.json).plan(files: false).now, eu)
        XCTAssertEqual(ServerWay(paired: us, saved: w.json).plan(files: true).other, us)
        XCTAssertEqual(ServerWay(paired: "s1.other.example.com", saved: w.json).plan(files: false).now, "s1.other.example.com")
        XCTAssertTrue(w.learned(nil), "the hub went back to a version that names none")
        XCTAssertEqual(w.plan(files: false).now, us)
        XCTAssertNil(w.plan(files: false).other)
        XCTAssertTrue(w.json.isEmpty)
        XCTAssertEqual(ServerWay(paired: us, saved: Data()).plan(files: false).now, us)
        XCTAssertEqual(ServerWay(paired: us, saved: Data("{".utf8)).plan(files: false).now, us)
    }

    func testTheOwnerChoseTheFirstOneAgain() {
        let w = moved()
        XCTAssertTrue(w.learned([us, eu]))
        XCTAssertEqual(w.plan(files: false).now, eu, "stays until the other one answered")
        XCTAssertEqual(w.toTry(files: false), us)
        XCTAssertTrue(w.tried(us, files: false, ok: true))
        XCTAssertEqual(w.plan(files: false).now, us)
    }

    func testAChoiceThatChangedDuringTheAskDecidesNothing() {
        let w = ServerWay(paired: us)
        w.learned([eu, us])
        XCTAssertEqual(w.toTry(files: false), eu)
        w.learned([us, eu])
        XCTAssertFalse(w.tried(eu, files: false, ok: true))
        XCTAssertEqual(w.plan(files: false).now, us)
    }

    func testAServerIsOutUntilTheHubIsShownAgain() {
        let w = moved()
        let g = w.plan(files: false).gen
        XCTAssertTrue(w.out(eu, files: false, gen: g, stalled: false))
        XCTAssertFalse(w.out(eu, files: false, gen: g, stalled: false), "said once")
        XCTAssertEqual(w.plan(files: false).now, us)
        XCTAssertEqual(w.plan(files: false).other, eu, "still the last resort")
        XCTAssertEqual(w.plan(files: true).now, eu, "Files goes on")
        XCTAssertEqual(ServerWay(paired: us, saved: w.json).plan(files: false).now, eu, "a mark is not kept")
        w.shown()
        XCTAssertEqual(w.plan(files: false).now, eu)
        XCTAssertFalse(w.out(eu, files: false, gen: g, stalled: false), "a look begun before says nothing now")
        XCTAssertEqual(w.plan(files: false).now, eu)
    }

    func testAStalledServerTakesOverForNoSilentOne() {
        let w = moved()
        let g = w.plan(files: false).gen
        XCTAssertEqual(w.relief(of: eu, files: false), us)
        w.out(eu, files: false, gen: g, stalled: true)
        XCTAssertNil(w.relief(of: us, files: false), "no ping-pong")
        XCTAssertTrue(w.out(us, files: false, gen: g, stalled: false), "one that does not open at all gives way still")
        XCTAssertEqual(w.plan(files: false).now, eu)
        XCTAssertEqual(w.relief(of: eu, files: false), us, "it never stalled")
    }

    func testAnAnswerThatWentOnSaysNothingAgainstItsServer() {
        let w = moved(), g = w.plan(files: false).gen
        XCTAssertFalse(w.out(eu, files: false, gen: g, stalled: true, still: false), "it spoke while the other one was asked")
        XCTAssertEqual(w.plan(files: false).now, eu)
        w.out(eu, files: false, gen: g, stalled: false)
        XCTAssertEqual(w.relief(of: us, files: false), eu, "nor is it one that stops in the middle")
    }

    func testANewChoiceKeepsWhatIsKnownOfASilentServer() {
        let w = moved()
        w.out(eu, files: false, gen: w.plan(files: false).gen, stalled: false)
        XCTAssertTrue(w.learned([us, eu]))
        XCTAssertEqual(w.plan(files: false).now, us, "not back to the silent one while the new choice is asked")
    }

    func testAnotherSecondServerIsNotTakenBeforeItAnswered() {
        let w = moved(), g = w.plan(files: false).gen
        w.learned([us, eu])
        w.tried(us, files: false, ok: true)
        w.out(us, files: false, gen: g, stalled: false)
        XCTAssertEqual(w.plan(files: false).now, eu)
        XCTAssertTrue(w.learned(["a1.connect.example.com", us]))
        XCTAssertEqual(w.plan(files: false).now, us, "the new one never answered")
        XCTAssertFalse(w.out(us, files: false, gen: g, stalled: false), "a look at the earlier two says nothing of these")
        XCTAssertEqual(w.plan(files: false).now, us)
    }

    // ---- the silence of a connection

    private func looks(_ s: inout Silence, _ n: Int) -> [Silence.Word] { (0..<n).map { _ in s.look(after: 1) }.filter { $0 != .nothing } }

    func testABigFirstStateOnASlowNetworkIsNoSilence() {
        var s = Silence()
        s.limit = ServerTimes.streamFor
        s.streams = true
        s.asked()
        for i in 0..<60 {   // ten minutes of it, a piece every nine seconds
            s.waits()
            XCTAssertEqual(looks(&s, 9), [], "piece \(i)")
            s.heard(Data("event: snapshot\ndata: {\"a\": \(i)".utf8))
        }
        s.waits()
        XCTAssertEqual(looks(&s, 10), [.ask], "stopped inside the event")
        XCTAssertEqual(looks(&s, 10), [.ask], "and asked about again")
    }

    func testAStreamMayBeSilentBetweenItsEvents() {
        for end in [Data("data: 1\n\n".utf8), Data([7, 0, 0, 0xff, 0xff]), Data("data: 1\n\n\r\n".utf8), Data("HTTP/1.1 200 OK\r\n\r\n".utf8)] {
            var s = Silence()
            s.streams = true
            s.asked()
            s.heard(end)
            s.waits()
            XCTAssertEqual(looks(&s, 300), [], "a module's stream says nothing as long as it likes")
            s.limit = ServerTimes.streamFor
            s.waits()
            XCTAssertEqual(looks(&s, 44), [])
            XCTAssertEqual(s.look(after: 1), .dead, "the hub's own says something every 15 s")
        }
        var s = Silence()
        s.streams = true
        s.asked()
        s.waits()
        XCTAssertEqual(looks(&s, 10), [.ask], "not begun: as any request")
        s.heard(Data("data: 1\n".utf8)); s.heard(Data("\n".utf8))
        s.waits()
        XCTAssertEqual(looks(&s, 30), [], "the blank line came in two pieces")
    }

    func testAStreamCutInsideAnEventIsTold() {
        var s = Silence()
        s.asked()
        s.heard(Data("data: half".utf8))
        XCTAssertFalse(s.inside, "no stream: its length tells")
        s.streams = true
        XCTAssertTrue(s.inside)
        s.heard(Data(" of it\n\n".utf8))
        XCTAssertFalse(s.inside, "closed between two events: the hub's own way")
        s.asked()
        XCTAssertFalse(s.inside, "nothing came yet")
    }

    /// The page asked for its stream and got a refusal with a body: whole, not a stream cut inside an event.
    func testARefusedStreamIsNoCutOne() {
        var s = Silence()
        s.streams = true
        s.asked()
        s.heard(Data("HTTP/1.1 401 Unauthorized\r\n\r\n{\"error\":\"sign_in\"}".utf8))
        s.answered([("Content-Type", "application/json")])
        XCTAssertFalse(s.inside)
        s.waits()
        XCTAssertEqual(looks(&s, 10), [.ask], "one that stops halfway is asked about, as any answer")
        s.answered([("content-type", "text/event-stream; charset=utf-8")])
        XCTAssertTrue(s.inside)
    }

    func testAModuleThinksHalfwayForAsLongAsTheHubWaitsForIt() {
        var s = Silence()
        s.asked()
        s.waits()
        s.heard(Data("half".utf8))
        s.module = true
        XCTAssertEqual(looks(&s, 60), [])
        XCTAssertEqual(looks(&s, 10), [.ask])
        s.asked()   // the next answer on the same connection is the hub's own
        s.waits()
        s.heard(Data("half".utf8))
        XCTAssertEqual(looks(&s, 12), [.ask])
    }

    func testAnAnswerThatStoppedIsAskedAboutAndAFrozenAppIsNoSilence() {
        var s = Silence()
        s.asked()
        s.waits()
        XCTAssertEqual(looks(&s, 9), [])
        XCTAssertEqual(s.look(after: 3600), .ask, "a second at most for a look")
        s.heard(Data("half\n\n".utf8))
        XCTAssertTrue(s.begun)
        s.waits()
        XCTAssertEqual(looks(&s, 10), [.ask], "no stream: a blank line means nothing")
    }

    // ---- two tries

    private let pick: (Error, Error) -> Error = { a, _ in a }

    func testTheSecondComesBesideASlowFirstAndOneIsUsed() throws {
        let late = expectation(description: "the loser is given back")
        let r = try FirstOf.run(after: 0.1, first: { b in b(); Thread.sleep(forTimeInterval: 0.6); return "a" }, second: { "b" },
                                late: { XCTAssertEqual($0, "a"); late.fulfill() }, why: pick)
        XCTAssertEqual(r.value, "b")
        XCTAssertTrue(r.bySecond)
        wait(for: [late], timeout: 5)
    }

    func testAFirstSlowerThanTheLimitStillWins() throws {
        let late = expectation(description: "the second is given back")
        let r = try FirstOf.run(after: 0.1, first: { b in b(); Thread.sleep(forTimeInterval: 0.3); return "a" },
                                second: { Thread.sleep(forTimeInterval: 0.6); return "b" },
                                late: { XCTAssertEqual($0, "b"); late.fulfill() }, why: pick)
        XCTAssertEqual(r.value, "a")
        XCTAssertFalse(r.bySecond)
        wait(for: [late], timeout: 5)
    }

    func testAQuickFirstNeedsNoSecondAndAFailedOneDoesNotWait() throws {
        XCTAssertEqual(try FirstOf.run(after: 0.05, first: { b in b(); return 1 }, second: { XCTFail("no need"); return 2 },
                                       late: { _ in }, why: pick).value, 1)
        let t0 = Date()
        let r = try FirstOf.run(after: 30, first: { _ in throw Err(s: "a") }, second: { 2 }, late: { _ in }, why: pick)
        XCTAssertEqual(r.value, 2)
        XCTAssertLessThan(Date().timeIntervalSince(t0), 5)
        XCTAssertThrowsError(try FirstOf.run(after: 30, first: { _ in throw Err(s: "a") }, second: { () -> Int in throw Err(s: "b") },
                                             late: { _ in }, why: { _, b in b })) { XCTAssertEqual($0 as? Err, Err(s: "b")) }
    }

    func testTheCountBeginsWhenTheFirstSaysSo() throws {
        let r = try FirstOf.run(after: 0.05, first: { b in Thread.sleep(forTimeInterval: 0.4); b(); return "a" }, second: { "b" },
                                late: { _ in }, why: pick)
        XCTAssertEqual(r.value, "a")
    }

    func testASilentServerIsOutOnlyWhileTheOtherAnswers() {
        let slow = { (t: TimeInterval, ok: Bool) in { () -> Bool in Thread.sleep(forTimeInterval: t); return ok } }
        XCTAssertTrue(FirstOf.isOut(grace: 0.1, other: slow(0, true), same: slow(1.5, true)))
        XCTAssertTrue(FirstOf.isOut(grace: 5, other: slow(0, true), same: slow(0, false)), "refused: no need to wait")
        XCTAssertFalse(FirstOf.isOut(grace: 5, other: slow(0, true), same: slow(0.3, true)), "slow is not out")
        XCTAssertFalse(FirstOf.isOut(grace: 0.1, other: slow(0, false), same: slow(0.5, false)), "both silent")
        XCTAssertFalse(FirstOf.isOut(grace: 0.1, other: slow(0.6, true), same: slow(0.1, true)))
    }

    func testWhatMayGoOnceMore() {
        XCTAssertTrue(Resend.may("GET", numbered: false, bodyLeft: false))
        XCTAssertTrue(Resend.may("HEAD", numbered: false, bodyLeft: false))
        for m in ["POST", "PUT", "PATCH", "DELETE"] {
            XCTAssertFalse(Resend.may(m, numbered: false, bodyLeft: false), "it may have been done, its answer lost")
            XCTAssertTrue(Resend.may(m, numbered: true, bodyLeft: false))
            XCTAssertTrue(Resend.may(m, numbered: false, bodyLeft: true))
        }
    }
}
