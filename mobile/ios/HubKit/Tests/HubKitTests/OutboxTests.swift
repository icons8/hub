import CryptoKit
import Foundation
import XCTest
@testable import HubKit

/// The owner's words kept on the phone until the hub answers (spec d3626933 §2.4): which requests the outbox takes, what
/// the hub's status makes of an entry, what is sent again and when it stops — by the cases Android checks too — and the
/// page's /__app/outbox answers.
final class OutboxTests: XCTestCase {
    var dir: URL!
    let key = SymmetricKey(size: .bits256)
    var clock: Int64 = 1000
    var outbox: Outbox!

    override func setUp() {
        dir = FileManager.default.temporaryDirectory.appendingPathComponent("hub-outbox-\(UUID().uuidString)")
        clock = 1000
        outbox = Outbox(store: DataStore(dir: dir, key: key)) { [unowned self] in self.clock }
    }

    override func tearDown() { try? FileManager.default.removeItem(at: dir) }

    func testBySharedCases() throws {
        let steps = try json("outbox.json")["steps"] as! [[String: Any]]
        for (i, st) in steps.enumerated() {
            let what = "step \(i): \(st)"
            switch st["do"] as! String {
            case "admit":
                let headers = [(Outbox.header, "header"), ("x-hub-order", "order")].compactMap { h in (st[h.1] as? String).map { (h.0, $0) } }
                let e = outbox.admit(method: st["method"] as! String, target: st["target"] as! String, headers: headers,
                                     body: Data((st["body"] as! String).utf8))
                XCTAssertEqual(e?.state, st["want"] as? String, what)
            case "settle":
                XCTAssertEqual(outbox.settle(st["id"] as! String, status: st["status"] as! Int, answer: Data("{}".utf8))?.state,
                               st["want"] as? String, what)
            case "due": XCTAssertEqual(outbox.due().map(\.id), st["want"] as! [String], what)
            case "list": XCTAssertEqual(outbox.list().map(\.id), st["want"] as! [String], what)
            case "state": XCTAssertEqual(outbox.get(st["id"] as! String)?.state, st["want"] as? String, what)
            case "again": XCTAssertEqual(outbox.again(st["id"] as! String)?.state, st["want"] as? String, what)
            case "drop": outbox.drop(st["id"] as! String)
            case "clock": clock += Int64(st["ms"] as! Int)
            default: XCTFail(what)
            }
        }
    }

    func testAnEntryKeepsItsBytesAndTheHubsAnswer() throws {
        let body = Data(#"{"session":"maps","text":"half a phrase","client_id":"0123456789abcdef"}"#.utf8)
        let e = try XCTUnwrap(outbox.admit(method: "POST", target: "/api/send",
                                           headers: [("x-hub-client-id", "0123456789abcdef"), ("Content-Type", "application/json")], body: body))
        XCTAssertEqual(e.body, body)
        outbox.settle(e.id, status: 202, answer: Data(#"{"ok":true,"receipt":"queued"}"#.utf8))
        let again = try XCTUnwrap(Outbox(store: DataStore(dir: dir, key: key)) { [unowned self] in self.clock }.get(e.id))
        XCTAssertEqual(again.state, "answered")
        XCTAssertEqual(again.status, 202)
        XCTAssertEqual(String(decoding: again.answer, as: UTF8.self), #"{"ok":true,"receipt":"queued"}"#)
        XCTAssertEqual(again.body, body)
        let f = try XCTUnwrap(outbox.admit(method: "POST", target: "/api/send", headers: [(Outbox.header, "fedcba9876543210")],
                                           body: Data(#"{"client_id":"fedcba9876543210"}"#.utf8)))
        outbox.settle(f.id, status: 0, answer: Data("ignored".utf8))
        XCTAssertEqual(outbox.get(f.id)?.answer.count, 0)
    }

    func testADiskThatTakesNothingThrowsNothing() throws {
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let blocked = dir.appendingPathComponent("a-file")
        try Data("x".utf8).write(to: blocked)   // its folder cannot be made: every write fails
        let o = Outbox(store: DataStore(dir: blocked.appendingPathComponent("outbox"), key: key)) { [unowned self] in self.clock }
        XCTAssertNil(o.admit(method: "POST", target: "/api/send", headers: [(Outbox.header, "0123456789abcdef")],
                             body: Data(#"{"client_id":"0123456789abcdef"}"#.utf8)))
        XCTAssertNil(o.settle("outbox.0123456789abcdef", status: 200, answer: Data()))
        XCTAssertEqual(AppRoutes.answer(nil, o, method: "POST", target: "/__app/outbox/outbox.0123456789abcdef/again", body: nil,
                                        marked: true).status, 404)
        o.drop("outbox.0123456789abcdef")
        XCTAssertTrue(o.due().isEmpty)
    }

    func testAnEntryKeptOnADiskThatStoppedTakingWritesIs507NotGone() throws {
        let box = dir.appendingPathComponent("outbox")
        let o = Outbox(store: DataStore(dir: box, key: key)) { [unowned self] in self.clock }
        let e = try XCTUnwrap(o.admit(method: "POST", target: "/api/send", headers: [(Outbox.header, "0123456789abcdef")],
                                      body: Data(#"{"client_id":"0123456789abcdef"}"#.utf8)))
        o.settle(e.id, status: 409, answer: Data())
        try FileManager.default.setAttributes([.posixPermissions: 0o500], ofItemAtPath: box.path)   // no write, no removal
        defer { try? FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: box.path) }
        XCTAssertEqual(AppRoutes.answer(nil, o, method: "POST", target: "/__app/outbox/\(e.id)/again", body: nil, marked: true).status, 507)
        XCTAssertEqual(AppRoutes.answer(nil, o, method: "DELETE", target: "/__app/outbox/\(e.id)", body: nil, marked: true).status, 507)
        XCTAssertEqual(o.get(e.id)?.state, "refused")   // as it was: nothing said otherwise
        try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: box.path)
        XCTAssertEqual(AppRoutes.answer(nil, o, method: "DELETE", target: "/__app/outbox/\(e.id)", body: nil, marked: true).status, 204)
        XCTAssertNil(o.get(e.id))
    }

    func testNothingOfTheWordsOnTheDisk() throws {
        _ = outbox.admit(method: "POST", target: "/api/send", headers: [(Outbox.header, "0123456789abcdef")],
                         body: Data(#"{"text":"the words of the owner","client_id":"0123456789abcdef"}"#.utf8))
        for f in try FileManager.default.contentsOfDirectory(atPath: dir.path) {
            XCTAssertNil(try Data(contentsOf: dir.appendingPathComponent(f)).range(of: Data("the words".utf8)))
        }
    }

    func testPageRoutes() throws {
        let e = try XCTUnwrap(outbox.admit(method: "POST", target: "/api/send", headers: [(Outbox.header, "0123456789abcdef")],
                                           body: Data(#"{"text":"hi","client_id":"0123456789abcdef"}"#.utf8)))
        let kept = AppRoutes.kept(e)
        XCTAssertEqual(kept.status, 503)
        XCTAssertEqual(kept.headers.map { "\($0.0)=\($0.1)" }, ["\(Outbox.keptHeader)=kept"])
        outbox.settle(e.id, status: 409, answer: Data(#"{"error":"answered_other"}"#.utf8))
        func entries() throws -> [[String: Any]] {
            let a = AppRoutes.answer(nil, outbox, method: "GET", target: "/__app/outbox", body: nil, marked: true)
            return try XCTUnwrap((try JSONSerialization.jsonObject(with: a.body) as? [String: Any])?["entries"] as? [[String: Any]])
        }
        let one = try XCTUnwrap(try entries().first)
        XCTAssertEqual(one["id"] as? String, e.id)
        XCTAssertEqual(one["state"] as? String, "refused")
        XCTAssertEqual(one["body"] as? String, #"{"text":"hi","client_id":"0123456789abcdef"}"#)
        XCTAssertEqual(one["answer"] as? String, #"{"error":"answered_other"}"#)
        let again = AppRoutes.answer(nil, outbox, method: "POST", target: "/__app/outbox/\(e.id)/again", body: nil, marked: true)
        XCTAssertEqual(again.status, 200)
        XCTAssertEqual(((try JSONSerialization.jsonObject(with: again.body) as? [String: Any])?["entry"] as? [String: Any])?["state"] as? String, "waiting")
        XCTAssertEqual(AppRoutes.answer(nil, outbox, method: "DELETE", target: "/__app/outbox/..%2Fkv", body: nil, marked: true).status, 400)
        XCTAssertEqual(AppRoutes.answer(nil, outbox, method: "POST", target: "/__app/outbox/outbox.0000000000000000/again", body: nil, marked: true).status, 404)
        XCTAssertEqual(AppRoutes.answer(nil, outbox, method: "PUT", target: "/__app/outbox", body: nil, marked: true).status, 405)
        XCTAssertEqual(AppRoutes.answer(nil, outbox, method: "DELETE", target: "/__app/outbox/\(e.id)", body: nil, marked: true).status, 204)
        XCTAssertEqual(try entries().count, 0)
        XCTAssertEqual(AppRoutes.answer(nil, nil, method: "GET", target: "/__app/outbox", body: nil, marked: true).status, 404)
    }

    private func send(_ id: String, _ session: String, _ target: String = "/api/send", order: Int64 = 0) -> Outbox.Entry {
        clock += 1
        let cid = id.padding(toLength: 32, withPad: "0", startingAt: 0)
        return outbox.admit(method: "POST", target: target, headers: [(Outbox.header, cid), (AppRoutes.orderHeader, "\(order)")],
                            body: Data(#"{"session":"\#(session)","text":"t","client_id":"\#(cid)"}"#.utf8))!
    }

    func testTwoThatCameTheOtherWayRoundGoAsWritten() {
        let second = send("a1", "maps", order: 5_000_002), first = send("a2", "maps", order: 5_000_001)
        XCTAssertEqual([second, first].map { outbox.behind($0) }, [true, false])
        let read = Outbox(store: DataStore(dir: dir, key: key)) { [unowned self] in self.clock }
        XCTAssertEqual(read.due().map(\.id), [first.id, second.id], "read back from the disk")
    }

    /// One whose earlier one is still on its way is on the disk, but not sent again before it; the app ended meanwhile — the
    /// next start's outbox sends it.
    func testOneThatWaitsForTheOneBeforeItIsKeptAndNotDue() throws {
        let e = try XCTUnwrap(outbox.admit(method: "POST", target: "/api/send",
            headers: [(Outbox.header, "b200000000"), (AppRoutes.orderHeader, "5000002"), (AppRoutes.afterHeader, "5000001")],
            body: Data(#"{"session":"maps","text":"t","client_id":"b200000000"}"#.utf8)))
        XCTAssertEqual(outbox.get(e.id)?.state, "waiting")
        XCTAssertTrue(outbox.due().isEmpty)
        XCTAssertEqual(Outbox(store: DataStore(dir: dir, key: key)) { [unowned self] in self.clock }.due().map(\.id), [e.id])
        outbox.joins(e.id)
        XCTAssertEqual(outbox.due().map(\.id), [e.id])
    }

    /// An app of before wrote no order:its entry stands by its time among the numbered ones.
    func testAnEntryOfAnAppOfBefore() throws {
        let body = Data(#"{"session":"maps","text":"t","client_id":"b200000000"}"#.utf8).base64EncodedString()
        let old: [String: Any] = ["at": clock + 1, "target": "/api/send", "type": "application/json", "body": body,
                                  "state": "waiting", "status": 0, "answer": ""]
        try DataStore(dir: dir, key: key).put("outbox.b200000000", try JSONSerialization.data(withJSONObject: old))
        clock += 5
        let later = send("a1", "maps", order: clock * 1000), earlier = send("a2", "maps", order: 1_000_000)
        XCTAssertEqual(outbox.due().map(\.id), [earlier.id, "outbox.b200000000", later.id])
    }

    func testAMessageWaitsBehindAnEarlierOneOfItsSession() {
        let one = send("a1", "maps"), other = send("a2", "tiles"), two = send("a3", "maps")
        XCTAssertEqual([one, other, two].map { outbox.behind($0) }, [false, false, true])
        XCTAssertFalse(outbox.behind(send("a4", "maps", "/api/answer")), "a card's answer stands for itself")
        outbox.settle(one.id, status: 503, answer: Data())
        XCTAssertTrue(outbox.behind(two), "the hub did not take it: still before")
        outbox.settle(one.id, status: 200, answer: Data())
        XCTAssertFalse(outbox.behind(two))
    }
}
