import CryptoKit
import Foundation
import XCTest
@testable import HubKit

/// The outbox's words sent again (OutboxSend): the same bytes and client_id, in order, one at a time; a try the hub does
/// not take ends the pass and the next answer of the hub starts another; nothing goes when nothing may wait. The same
/// cases as Android's OutboxSendTest.
final class OutboxSendTests: XCTestCase {
    struct NoNetwork: Error {}

    var dir: URL!
    let key = SymmetricKey(size: .bits256)
    var clock: Int64 = 1000
    var outbox: Outbox!
    var sent: [String] = []
    var answer: (Data) -> Int = { _ in 202 }
    var down = false
    var send: OutboxSend!
    var planned: [(Int64, () -> Void)] = []

    override func setUp() {
        dir = FileManager.default.temporaryDirectory.appendingPathComponent("hub-outbox-send-\(UUID().uuidString)")
        clock = 1000
        sent = []
        answer = { _ in 202 }
        down = false
        outbox = Outbox(store: DataStore(dir: dir, key: key)) { [unowned self] in self.clock }
        send = OutboxSend(outbox: outbox, execute: { [unowned self] target, headers, body in
            if self.down { throw NoNetwork() }
            let h = Dictionary(headers, uniquingKeysWith: { a, _ in a })
            self.sent.append("POST \(target) \(h[Outbox.header] ?? "") \(h["X-Hub"] ?? "") \(String(decoding: body, as: UTF8.self))")
            return (self.answer(body), Data(#"{"ok":true,"receipt":"accepted","seq":7}"#.utf8))
        }, run: { $0() }, after: { [unowned self] ms, work in self.planned.append((ms, work)) }, clock: { [unowned self] in self.clock })
    }

    override func tearDown() { try? FileManager.default.removeItem(at: dir) }

    @discardableResult
    func admit(_ cid: String, _ text: String) -> Outbox.Entry? {
        outbox.admit(method: "POST", target: "/api/send", headers: [(Outbox.header, cid)],
                     body: Data(#"{"session":"maps","text":"\#(text)","client_id":"\#(cid)"}"#.utf8))
    }

    func testWhatWaitsGoesInOrderWithItsOwnBytesAndClientId() {
        admit("aaaaaaaa01", "first"); clock += 1
        admit("aaaaaaaa02", "second")
        send.kick()
        XCTAssertEqual(sent, [
            #"POST /api/send aaaaaaaa01 1 {"session":"maps","text":"first","client_id":"aaaaaaaa01"}"#,
            #"POST /api/send aaaaaaaa02 1 {"session":"maps","text":"second","client_id":"aaaaaaaa02"}"#])
        XCTAssertEqual(outbox.list().map(\.state), ["answered", "answered"])
        XCTAssertEqual(String(decoding: outbox.list()[0].answer, as: UTF8.self), #"{"ok":true,"receipt":"accepted","seq":7}"#)
        send.kick()   // nothing may wait now: no pass
        XCTAssertEqual(sent.count, 2)
    }

    /// The one written before "third" comes to the app while the pass is at "first": it goes before "third". The one written
    /// after "third" goes by its own request.
    func testOneWrittenEarlierThatCameDuringThePassKeepsItsPlace() {
        func numbered(_ cid: String, _ order: Int) {
            _ = outbox.admit(method: "POST", target: "/api/send", headers: [(Outbox.header, cid), (AppRoutes.orderHeader, "\(order)")],
                             body: Data(#"{"session":"maps","text":"t","client_id":"\#(cid)"}"#.utf8))
        }
        numbered("first00001", 5_000_001)
        numbered("third00003", 5_000_003)
        answer = { body in
            if String(decoding: body, as: UTF8.self).contains("first00001") { numbered("fourth0004", 5_000_004); numbered("second0002", 5_000_002) }
            return 202
        }
        send.kick()
        XCTAssertEqual(sent.map { $0.split(separator: " ")[2] }, ["first00001", "second0002", "third00003"])
    }

    func testNoNetworkOrABusyHubEndsThePassAndTheNextAnswerGoesOn() {
        admit("bbbbbbbb01", "first"); clock += 1
        admit("bbbbbbbb02", "second")
        down = true
        XCTAssertFalse(send.pass())
        XCTAssertEqual(outbox.list().map(\.state), ["waiting", "waiting"])
        down = false
        answer = { _ in 503 }
        XCTAssertFalse(send.pass())
        XCTAssertEqual(sent.count, 1)   // the second waits behind the first: the order holds
        answer = { _ in 202 }
        send.kick()   // the hub answered again at once: the pause holds it
        send.kick()
        XCTAssertEqual(sent.count, 1)
        XCTAssertEqual(planned.count, 1, "one kick set for the pause's end, however many came")
        XCTAssertEqual(planned.first?.0, OutboxSend.pauseMs)
        // the second untaken pass in a row doubled the pause: the kick at the first one's end sets the rest
        clock += OutboxSend.pauseMs
        planned.removeFirst().1()
        XCTAssertEqual(sent.count, 1)
        XCTAssertEqual(planned.count, 1)
        clock += planned[0].0
        planned.removeFirst().1()   // the pause ends: it goes with no other answer of the hub
        XCTAssertEqual(outbox.list().map(\.state), ["answered", "answered"])
    }

    func testAQuietPageGetsItsWordsSentByThemselvesWithAPauseThatGrows() {
        // review of the layer: an untaken try waited for some other answer of the hub — a quiet page, its stream kept by
        // the app's keeper, asks none, and the words went stale with the hub there all along
        admit("ffffffff01", "quiet")
        down = true
        send.waiting()   // the page's try failed: kept, waiting
        XCTAssertEqual(planned.map(\.0), [OutboxSend.pauseMs])
        for want: Int64 in [6000, 12000, 24000, 48000, 60000, 60000] {
            let (ms, work) = planned.removeFirst()
            clock += ms
            work()   // by itself: no other request to the hub
            XCTAssertEqual(planned.map(\.0), [want])
        }
        down = false
        let (ms, work) = planned.removeFirst()
        clock += ms
        work()
        XCTAssertEqual(outbox.list().map(\.state), ["answered"])
        XCTAssertTrue(planned.isEmpty)
    }

    func testTheBackgroundTimeOfAKickDuringAPassEndsWithThatPass() {
        admit("eeeeeeee01", "first")
        var ends: [String] = []
        var resume: (() -> Void)?
        let slow = OutboxSend(outbox: outbox, execute: { _, _, _ in (202, Data()) }, run: { work in resume = work },
                              after: { _, _ in }, clock: { [unowned self] in self.clock })
        slow.kick { ends.append("first") }
        slow.kick { ends.append("second") }   // the pass is on its way: its end is this one's too
        XCTAssertEqual(ends, [])
        resume?()
        XCTAssertEqual(ends, ["first", "second"])
    }

    func testARefusalIsKeptForThePageAndTheRestGoOn() {
        admit("cccccccc01", "first"); clock += 1
        admit("cccccccc02", "second")
        answer = { String(decoding: $0, as: UTF8.self).contains("first") ? 409 : 202 }
        XCTAssertTrue(send.pass())
        XCTAssertEqual(outbox.list().map(\.state), ["refused", "answered"])
    }

    func testPastTenMinutesNothingGoesByItself() {
        admit("dddddddd01", "old")
        clock += Outbox.retryFor + 1
        var ended = false
        send.kick { ended = true }
        XCTAssertEqual(sent, [])
        XCTAssertEqual(outbox.list().map(\.state), ["stale"])
        XCTAssertTrue(ended, "the background time ends with the pass")
    }
}
