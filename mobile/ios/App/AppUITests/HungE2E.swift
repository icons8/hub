import XCTest

/// A page that reloaded itself and does not get as far as its state: its process hangs, or the hub is slow.
extension HubE2E {
    private var springboard: XCUIApplication { XCUIApplication(bundleIdentifier: "com.apple.springboard") }
    private func mark(_ name: String) -> String { "\(env["HUB_E2E_DIR"] ?? "/nowhere")/\(name)" }
    private func set(_ name: String, _ text: String = "") throws { try text.write(toFile: mark(name), atomically: true, encoding: .utf8) }
    private func unset(_ name: String) { try? FileManager.default.removeItem(atPath: mark(name)) }
    private func isSet(_ name: String) -> Bool { FileManager.default.fileExists(atPath: mark(name)) }
    private var field: XCUIElement { app.textFields.matching(NSPredicate(format: "label BEGINSWITH %@", "Message to")).firstMatch }

    /// The hub at a chat, a draft in its field if asked for; nothing is kept: the hub as last seen would be a state of its own.
    private func atChat(_ place: String, draft: String? = nil) throws {
        app.launchEnvironment["HUB_E2E_RELOAD_LEAVING"] = "1"
        app.launchEnvironment["HUB_E2E_NOTHING_KEPT"] = "1"
        app.launchEnvironment["HUB_E2E_HANGS"] = env["HUB_E2E_DIR"] ?? ""
        launch()
        openHub()
        XCTAssertTrue(app.buttons["All sessions"].waitForExistence(timeout: 60), "the page drawn")
        Thread.sleep(forTimeInterval: 2)
        try chatAsked(place)
        XCTAssertTrue(waitAddress("#/" + place, 20), "at the chat: \(windowURL(2))")
        if let draft {
            XCTAssertTrue(field.waitForExistence(timeout: 20), "the chat's field")
            field.tap()
            field.typeText(draft)
            Thread.sleep(forTimeInterval: 2)
        }
    }

    /// The page reloads itself as the person leaves (HUB_E2E_RELOAD_LEAVING) and comes again on the return, the hub's state
    /// held (the stand's hold-stream); `hang` — so many of its pages in a row hang then (HUB_E2E_HANGS).
    private func reloaded(hang: Int = 0) throws {
        try set("hold-stream")
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(springboard.wait(for: .runningForeground, timeout: 10), "the home screen")
        Thread.sleep(forTimeInterval: 4)
        if hang > 0 { try set("hang-now", String(repeating: "x", count: hang)) }
        app.activate()
    }

    private func flows() {
        ["HUB_E2E_RELOAD_LEAVING", "HUB_E2E_NOTHING_KEPT", "HUB_E2E_HANGS"].forEach { app.launchEnvironment[$0] = nil }
        ["hold-stream", "hold-page", "hang-now", "reload-now", "try-again"].forEach(unset)
    }

    /// A link to a chat, as a push's tap gives it: the orchestrator opens it through the system at the mark (a test's own
    /// `open` starts the app anew).
    private func chatAsked(_ place: String) throws {
        try set("open-now", place)
        let yes = springboard.buttons["Open"]   // the system may ask whether to open the link in the app
        if yes.waitForExistence(timeout: 6) { yes.tap() }
        XCTAssertFalse(isSet("open-now"), "the link was opened")
    }

    /// The mark's signs are all taken: so many pages hang. The app answers no question of a test while a page of it hangs.
    private func allHang() {
        for _ in 0..<120 where (try? String(contentsOfFile: mark("hang-now"), encoding: .utf8)) != "" { Thread.sleep(forTimeInterval: 0.25) }
        XCTAssertEqual(try? String(contentsOfFile: mark("hang-now"), encoding: .utf8), "", "the page hangs")
    }

    /// The page's process hangs for good after its files came: the hub opens anew by itself in seconds, at the chat it was at,
    /// what was typed there kept.
    func test4sAReloadedPageThatHangsGoesAnew() throws {
        defer { flows() }
        try atChat("s/maps-01", draft: "half a phrase")
        try reloaded(hang: 1)
        allHang()
        unset("hold-stream")
        Thread.sleep(forTimeInterval: 9)   // nobody pressed anything
        XCTAssertFalse(isSet("try-again"), "nothing was said")
        XCTAssertTrue(waitAddress("#/s/maps-01", 5), "at the chat it was at: \(windowURL(2))")
        XCTAssertTrue(field.waitForExistence(timeout: 10), "the chat's field")
        XCTAssertEqual(field.value as? String, "half a phrase", "the draft")
        XCTAssertFalse(app.buttons["Try again"].exists)
        shot("hung-anew")
        app.terminate()
    }

    /// The page opened anew hangs too: not a third try by itself — the window says so, and "Try again" opens the hub.
    func test4xHungTwiceSaysSo() throws {
        defer { flows() }
        unset("try-again")
        try atChat("s/maps-02")
        try reloaded(hang: 2)
        allHang()
        let t0 = Date()
        while !isSet("try-again"), Date().timeIntervalSince(t0) < 20 { Thread.sleep(forTimeInterval: 0.25) }
        XCTAssertTrue(isSet("try-again"), "the window says so")
        print("HUBE2E said \(Int(Date().timeIntervalSince(t0))) s after the second page hung")
        let at = try String(contentsOfFile: mark("try-again"), encoding: .utf8).split(separator: " ").compactMap { Double($0) }
        unset("hold-stream")
        Thread.sleep(forTimeInterval: 6)   // no third try by itself
        try set("shoot-now", "hung-twice")
        Thread.sleep(forTimeInterval: 4)
        springboard.coordinate(withNormalizedOffset: .zero).withOffset(CGVector(dx: at[0], dy: at[1])).tap()
        Thread.sleep(forTimeInterval: 6)
        XCTAssertTrue(waitAddress("#/s/maps-02", 30), "Try again opened the hub at its chat: \(windowURL(2))")
        XCTAssertFalse(app.buttons["Try again"].exists, "the page is there")
        app.terminate()
    }

    /// The hub's state held: "Try again" stands on the loading screen in some 10 s, the loading goes on under it; pressed, it
    /// opens the chat asked for meanwhile.
    func test4tTryAgainBesideTheLoading() throws {
        defer { flows() }
        try atChat("s/maps-01")
        try reloaded()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 15), "the app in front again")
        let t0 = Date(), retry = app.buttons["Try again"]
        try chatAsked("s/maps-04")
        XCTAssertTrue(retry.waitForExistence(timeout: 20), "a long wait: Try again beside it")
        print("HUBE2E Try again beside the loading in \(Int(Date().timeIntervalSince(t0))) s")
        XCTAssertTrue(text("Loading the hub", 1), "still loading, not failed")
        XCTAssertTrue(app.buttons["Back to hubs"].exists)
        XCTAssertFalse(isSet("try-again"), "not failed")
        shot("slow-try-again")
        retry.tap()   // the state is held still: once it comes, the button goes
        unset("hold-stream")
        XCTAssertTrue(waitAddress("#/s/maps-04", 60), "Try again opened the hub at the chat asked for: \(windowURL(2))")
        Thread.sleep(forTimeInterval: 3)
        XCTAssertTrue(windowURL(5).hasSuffix("#/s/maps-04"), "and it stays there")
        XCTAssertFalse(retry.exists, "the page is there")
        app.terminate()
    }

    /// A chat asked for after the page began to reload itself, its new document not there yet: the new one goes to that chat.
    func test4wAskedBeforeTheNewDocument() throws {
        defer { flows() }
        try atChat("s/maps-01")
        try set("hold-page")
        try set("reload-now")
        for _ in 0..<40 where isSet("reload-now") { Thread.sleep(forTimeInterval: 0.25) }
        XCTAssertFalse(isSet("reload-now"), "the page reloads itself")
        Thread.sleep(forTimeInterval: 1)
        try chatAsked("s/maps-05")
        unset("hold-page")
        Thread.sleep(forTimeInterval: 8)   // the new document came at the address its load began with
        XCTAssertTrue(waitAddress("#/s/maps-05", 20), "the chat asked for: \(windowURL(2))")
        Thread.sleep(forTimeInterval: 2)
        XCTAssertTrue(windowURL(5).hasSuffix("#/s/maps-05"), "and it stays there")
        app.terminate()
    }

    /// A slow hub is no failure: its state in 20 s, the page comes by itself and nothing was said on the way. (That it is
    /// loaded once the Android step holds: there the page can be asked.)
    func test4uASlowStateIsWaitedFor() throws {
        defer { flows() }
        try atChat("s/maps-01")
        try reloaded()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 15), "the app in front again")
        Thread.sleep(forTimeInterval: 20)
        XCTAssertTrue(app.buttons["Try again"].exists, "beside the loading")
        unset("hold-stream")
        for _ in 0..<60 where app.buttons["Try again"].exists { Thread.sleep(forTimeInterval: 0.5) }
        XCTAssertFalse(app.buttons["Try again"].exists, "the screen went by itself")
        XCTAssertTrue(waitAddress("#/s/maps-01", 5), "the chat it was at: \(windowURL(2))")
        XCTAssertFalse(isSet("try-again"), "nothing was said")
        app.terminate()
    }
}
