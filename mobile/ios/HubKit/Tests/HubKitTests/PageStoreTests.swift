import Foundation
import XCTest
@testable import HubKit

/// The page's document and strings kept on the phone: what is kept, for which language, what drops a copy. (The answer
/// from the store and the ask beside it run through the app's proxy: the simulator's e2e covers them.)
final class PageStoreTests: XCTestCase {
    private var dir: URL!

    override func setUp() {
        dir = FileManager.default.temporaryDirectory.appendingPathComponent("hub-page-" + UUID().uuidString)
    }

    override func tearDown() { try? FileManager.default.removeItem(at: dir) }

    private let headers: [Header] = [("Content-Type", "text/html; charset=utf-8"), ("ETag", "W/\"1\""), ("Cache-Control", "no-cache"),
                                     ("Set-Cookie", "s=1"), ("Date", "Fri, 11 Dec 2026 06:37:36 GMT"), ("X-Hub-Script-Hashes", "'sha256-x'")]

    func testOnlyTheDocumentAndTheStrings() {
        XCTAssertEqual(PageStore.name("/"), "doc")
        XCTAssertEqual(PageStore.name("/i18n.json"), "i18n")
        for t in ["/?x=1", "/api/stream", "/api/timeline?session=a", "/static/v/1/js/main.js", "/ext/a/main.js", "/i18n.json?x"] {
            XCTAssertNil(PageStore.name(t), t)
        }
    }

    func testACopyIsForItsLanguageWithoutCookieOrDate() {
        let s = PageStore(dir: dir)
        s.put("doc", headers: headers, body: Data("<html>one</html>".utf8), lang: "en")
        XCTAssertTrue(s.has("doc"))
        let e = s.get("doc", lang: "en")
        XCTAssertEqual(e?.body, Data("<html>one</html>".utf8))
        XCTAssertEqual(e?.etag, "W/\"1\"")
        XCTAssertEqual(e?.headers.map(\.name), ["Content-Type", "ETag", "Cache-Control", "X-Hub-Script-Hashes"])
        XCTAssertNil(s.get("doc", lang: "de"))
        XCTAssertEqual(PageStore(dir: dir).get("doc", lang: "en"), e)   // on disk: the next start finds it
    }

    func testNoValidatorNoStoreOrTooBigIsNoCopyAndDropsTheOldOne() {
        let s = PageStore(dir: dir)
        s.put("doc", headers: headers, body: Data("a".utf8), lang: "en")
        s.put("doc", headers: headers.filter { $0.name != "ETag" }, body: Data("b".utf8), lang: "en")
        XCTAssertFalse(s.has("doc"))
        s.put("doc", headers: headers, body: Data("a".utf8), lang: "en")
        s.put("doc", headers: headers + [("Cache-Control", "no-store")], body: Data("b".utf8), lang: "en")
        XCTAssertFalse(s.has("doc"))
        s.put("doc", headers: headers, body: Data(count: PageStore.most + 1), lang: "en")
        XCTAssertFalse(s.has("doc"))
    }

    func testAHalfWrittenCopyIsNone() throws {
        let s = PageStore(dir: dir)
        s.put("i18n", headers: headers, body: Data("{\"lang\":\"en\"}".utf8), lang: "en")
        try Data("{".utf8).write(to: dir.appendingPathComponent("i18n.body"))   // the body cut: its size no longer fits
        XCTAssertNil(s.get("i18n", lang: "en"))
    }
}
