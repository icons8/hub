import XCTest

/// A hub on two hub-connect servers (hub spec d4690251 §2): the phone goes over to the chosen one by itself, and to the other
/// one when a server does not answer. The stand (mobile/test/fakehub.py) tells them apart by the name asked for: its log
/// marks the second one's requests with " e1", its marks break either (down-, hang-, mute-, stall-, break-, lose-).
/// ios_servers.py runs them in this order: a step begins on the server the one before it ended on.
extension HubE2E {
    private var dir: String { env["HUB_E2E_DIR"] ?? "/nowhere" }
    private func set(_ name: String, _ text: String = "") { try? text.write(toFile: "\(dir)/\(name)", atomically: true, encoding: .utf8) }
    private func unset(_ names: String...) { for n in names { try? FileManager.default.removeItem(atPath: "\(dir)/\(n)") } }
    private func log() -> [String] {
        ((try? String(contentsOfFile: "\(dir)/requests.log", encoding: .utf8)) ?? "").split(separator: "\n").map(String.init)
    }
    private func eu(_ l: String) -> Bool { l.hasSuffix(" e1") }
    /// A line of the log from `from` on, awaited.
    private func seen(_ what: String, from: Int, _ secs: TimeInterval, _ ok: (String) -> Bool) {
        let t0 = Date()
        while Date().timeIntervalSince(t0) < secs {
            if log().dropFirst(from).contains(where: ok) {
                return print("HUBE2E \(what): \(String(format: "%.1f", Date().timeIntervalSince(t0))) s")
            }
            Thread.sleep(forTimeInterval: 0.25)
        }
        XCTFail("\(what): not in \(Int(secs)) s; the log ends with \(log().dropFirst(from).suffix(8))")
    }
    private func hello(_ l: String) -> Bool { l.hasPrefix("200 GET /api/app/hello") }
    private func stream(_ l: String) -> Bool { l.hasPrefix("200 GET /api/stream") }
    private func document(_ l: String) -> Bool { l.range(of: #"^\S+ GET /(\?\S*)? HTTP"#, options: .regularExpression) != nil }
    private func home() {
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(XCUIApplication(bundleIdentifier: "com.apple.springboard").wait(for: .runningForeground, timeout: 10), "the home screen")
        Thread.sleep(forTimeInterval: 4)
    }
    private func drawn(_ secs: TimeInterval) {
        let t0 = Date()
        XCTAssertTrue(app.buttons["All sessions"].waitForExistence(timeout: secs), "the page drawn in \(Int(secs)) s")
        print("HUBE2E the page: \(String(format: "%.1f", Date().timeIntervalSince(t0))) s")
    }

    /// The hub open on its first server; the owner chooses the second one; back in the list and into the hub: the window as it was
    /// left, its connections over there — the page not loaded again.
    func test60GoesOverWithTheWindowAlive() {
        unset("servers")
        launch()
        openHub()
        drawn(60)
        Thread.sleep(forTimeInterval: 3)
        XCTAssertFalse(log().contains(where: eu), "one server: nothing goes elsewhere")
        back()
        set("servers", #"["e1.example.test", "s1.example.test"]"#)
        let n = log().count
        openHub()
        seen("a hello through the chosen one", from: n, 20) { hello($0) && eu($0) }
        seen("the page's stream over there", from: n, 20) { stream($0) && eu($0) }
        XCTAssertFalse(log().dropFirst(n).contains(where: document), "the page as it was, not loaded again")
        shot("servers-over")
        back()
    }

    /// Kept over a start; chosen the first one again while the app is away: back on it by itself.
    func test61BackFromTheBackground() {
        let n = log().count
        launch()
        openHub()
        drawn(60)
        XCTAssertEqual(log().dropFirst(n).first(where: hello).map(eu), true, "the start's first hello through the chosen one")
        home()
        set("servers", #"["s1.example.test", "e1.example.test"]"#)
        let away = log().count
        app.activate()
        seen("a hello through the first one", from: away, 20) { hello($0) && !eu($0) }
        seen("the page's stream back there", from: away, 20) { stream($0) && !eu($0) }
        XCTAssertFalse(log().dropFirst(away).contains(where: document), "the page as it was")
        home()
        set("servers", #"["e1.example.test", "s1.example.test"]"#)
        let again = log().count
        app.activate()
        seen("over again", from: again, 20) { stream($0) && eu($0) }
        app.terminate()
    }

    /// The chosen server does not take the phone, `how` it does: the hub opens through the other one, from nothing kept.
    private func opensAnyway(_ how: String, _ text: String = "", in secs: TimeInterval, over: Bool = false) {
        anew()
        set("whole-page")
        set(how, text)
        let n = log().count
        launch()
        openHub()
        drawn(secs)
        seen("the stream through the other one", from: n, 20) { stream($0) && eu($0) == over }
        XCTAssertFalse(app.buttons["Try again"].exists)
        app.terminate()
        unset(how, "whole-page")
    }

    func test62TheChosenOneIsDown() { opensAnyway("down-e1", in: 30) }
    func test63TheChosenOneIsSilentInTls() { opensAnyway("hang-e1", in: 40) }
    func test64TheChosenOneAnswersNothing() { opensAnyway("mute-e1", in: 40) }

    /// A server where every long answer stops (1500 bytes: less than the document packed): the document is asked again whole, and nothing of a script is put together of two.
    func test65TheChosenOneStallsInTheMiddle() {
        let n = log().count
        opensAnyway("stall-e1", "1500", in: 60)
        XCTAssertTrue(log().dropFirst(n).contains { document($0) && !eu($0) }, "the document through the other one")
    }

    /// The same with a server that closes the connection there — the document's, a script's, the stream's: no half of the page is
    /// shown, no error in its place, and what is asked again goes by the other one.
    func test65bTheChosenOneBreaksOff() {
        let n = log().count
        opensAnyway("break-e1", "1500", in: 40)
        XCTAssertTrue(log().dropFirst(n).contains { document($0) && !eu($0) }, "the document through the other one")
    }

    /// The first server down: a phone that has the list goes on through the second one.
    func test66TheFirstOneIsDown() {
        anew()
        set("down-s1")
        let n = log().count
        launch()
        openHub()
        drawn(60)
        XCTAssertFalse(log().dropFirst(n).contains { !eu($0) }, "all of it over there")
        app.terminate()
        unset("down-s1")
    }

    /// The first server is the chosen one, the phone goes by it — and it falls silent, in each of the ways.
    func test66bTheFirstOneIsChosenAndSilent() {
        set("servers", #"["s1.example.test", "e1.example.test"]"#)
        let n = log().count
        launch()
        openHub()
        seen("the first one is the way", from: n, 30) { stream($0) && !eu($0) }
        app.terminate()
        for (how, text) in [("hang-s1", ""), ("mute-s1", ""), ("stall-s1", "1500")] { opensAnyway(how, text, in: 60, over: true) }
        set("servers", #"["e1.example.test", "s1.example.test"]"#)
        let m = log().count
        launch()
        openHub()
        seen("over again", from: m, 30) { stream($0) && eu($0) }
        app.terminate()
    }

    /// The chosen server carries the page and not Files: Files goes by the other one, the page stays.
    func test67OnlyFilesIsRefused() { filesThroughTheOther("down-e1-f") }
    func test67bOnlyFilesBreaksOff() { filesThroughTheOther("break-e1-f", "200") }

    private func filesThroughTheOther(_ how: String, _ bytes: String = "") {
        app.launchEnvironment["HUB_E2E_FILES_LINK"] = "1"
        set("whole-page")
        set(how, bytes)
        launch()
        openHub()
        drawn(60)
        let link = app.links["Open Files (e2e)"]
        XCTAssertTrue(link.waitForExistence(timeout: 20), "a link into Files")
        let n = log().count
        link.tap()
        XCTAssertTrue(app.navigationBars["Files"].waitForExistence(timeout: 20), "Files over the page")
        // (the page is there already and asks for no document of its own)
        seen("Files through the other one", from: n, 20) { $0.hasPrefix("200 ") && document($0) && !eu($0) }
        XCTAssertTrue(text("Files", 5))
        shot("servers-files")
        app.buttons["files-close"].tap()
        let after = log().count
        home()
        app.activate()
        seen("the page's stream where it was", from: after, 20) { stream($0) && eu($0) }
        app.terminate()
        unset(how, "whole-page")
    }

    /// The hub does a request and its answer is lost: a change goes once, whatever the servers do; a read is asked again.
    func test68AChangeGoesOnce() {
        app.launchEnvironment["HUB_E2E_POST_ONCE"] = "1"
        anew()
        launch()
        openHub()
        drawn(60)
        let n = log().count
        set("lose-e1")
        seen("the change, its answer lost", from: n, 40) { $0.contains("once=") }
        Thread.sleep(forTimeInterval: 12)
        let posts = log().dropFirst(n).filter { $0.contains("once=") }
        let ids = posts.compactMap { l in l.range(of: #"once=\d+"#, options: .regularExpression).map { String(l[$0]) } }
        XCTAssertEqual(ids.count, Set(ids).count, "each change once: \(posts)")
        app.terminate()
        unset("lose-e1")
    }

    /// These words typed in a chat, ready to go. -> its field
    private func typed(_ words: String) -> XCUIElement {
        launch()
        openHub()
        let all = app.buttons["All sessions"]
        XCTAssertTrue(all.waitForExistence(timeout: 60), "the page")
        all.tap()
        let row = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", " long ")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 30), "a session in the list")
        row.tap()
        XCTAssertTrue(waitAddress("#/s/long", 15), "the chat")
        let field = app.textFields.matching(NSPredicate(format: "label BEGINSWITH %@", "Message to")).firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 10), "the field")
        field.tap()
        field.typeText(words)
        return field
    }

    private func send() { app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Send")).firstMatch.tap() }

    /// The words of the outbox may come twice, by both servers: the hub takes their number once (ios_servers.py counts them).
    func test69WordsThroughBothServers() {
        _ = typed("words by two ways")
        let n = log().count
        set("lose-e1")
        send()
        seen("taken, the answer lost", from: n, 20) { $0.contains("POST /api/send ") && $0.contains(" lost") }
        set("down-e1")
        unset("lose-e1")
        seen("sent again by the other one", from: n, 60) { $0.hasPrefix("2") && $0.contains("POST /api/send ") && !eu($0) }
        app.terminate()
        unset("down-e1")
    }

    /// The answer to the words stops after its head: they are kept and go by the other one, not given back to the field (sent from
    /// there they would come as another message).
    func test69bWordsWhoseAnswerBroke() {
        let field = typed("words cut short")
        let n = log().count
        set("stall-e1", "1")
        send()
        seen("sent again by the other one", from: n, 60) { $0.hasPrefix("2") && $0.contains("POST /api/send ") && !eu($0) }
        XCTAssertFalse((field.value as? String ?? "").contains("words cut short"), "the words are not back in the field")
        app.terminate()
        unset("stall-e1")
    }

    /// The hub went back to a version that names no servers: the phone hears it and goes by the first one only.
    func test70TheHubWentBack() {
        unset("servers")
        set("down-e1")
        launch()
        openHub()
        drawn(60)
        Thread.sleep(forTimeInterval: 3)
        app.terminate()
        unset("down-e1")
        let n = log().count
        launch()
        openHub()
        drawn(60)
        Thread.sleep(forTimeInterval: 5)
        XCTAssertFalse(log().dropFirst(n).contains(where: eu), "the list is forgotten")
        app.terminate()
    }

    /// Signed in through one server, the phone is signed in through the other: the hub's names are the same on both.
    func test71SignedInOnBoth() {
        let n = log().count
        launch()
        openHub()
        drawn(60)
        XCTAssertFalse(app.secureTextFields.firstMatch.exists, "no form")
        XCTAssertTrue(log().dropFirst(n).contains { stream($0) && !eu($0) })
        XCTAssertFalse(log().dropFirst(n).contains { $0.hasPrefix("401") }, "never asked to sign in")
        app.terminate()
    }

    // ---- a server gone silent, the app in use

    /// The first words are taken and never answered, the ones after them would be at once: they reach the hub as they were
    /// written (ios_servers.py reads the order).
    func test72WordsInTheOrderWritten() {
        var field = typed("in order 1")
        let n = log().count
        set("mute-e1", "POST /api/send")
        send()
        for i in 2...5 {
            Thread.sleep(forTimeInterval: 2)
            field = app.textFields.matching(NSPredicate(format: "label BEGINSWITH %@", "Message to")).firstMatch
            field.tap()
            field.typeText("in order \(i)")
            send()
        }
        let t0 = Date()
        func came() -> Int { log().dropFirst(n).filter { $0.hasPrefix("2") && $0.contains("POST /api/send ") }.count }
        while came() < 5, Date().timeIntervalSince(t0) < 90 { Thread.sleep(forTimeInterval: 0.5) }
        print("HUBE2E words in order: \(came()) at the hub \(String(format: "%.1f", Date().timeIntervalSince(t0))) s after the last one")
        XCTAssertGreaterThanOrEqual(came(), 5, "all of them at the hub")
        app.terminate()
        unset("mute-e1")
    }

    /// The app started anew with both servers silent inside TLS: the hub as last seen does not wait for them (the plugins'
    /// styles stand before the page's first line of code, its strings before the first drawing), and is live once they answer.
    /// (Without that it never comes: the window says "does not answer" after 30 s. A simulator alone takes six.)
    func test73AsLastSeenWithBothSilent() {
        launch()
        openHub()
        drawn(60)
        Thread.sleep(forTimeInterval: 5)   // its state and its files are on the phone
        app.terminate()
        set("hang-e1")
        set("hang-s1")
        launch()
        openHub()
        // (WebKit names nothing of a page whose load is not over: the loading screen says it, the shot shows the page)
        let t0 = Date()
        let loading = app.otherElements["hub-skeleton"]
        while loading.exists, Date().timeIntervalSince(t0) < 20 { Thread.sleep(forTimeInterval: 0.25) }
        print("HUBE2E as last seen: \(String(format: "%.1f", Date().timeIntervalSince(t0))) s")
        XCTAssertFalse(loading.exists, "the hub as last seen, not the loading screen")
        XCTAssertFalse(app.buttons["Try again"].exists, "nor a failure")
        XCTAssertTrue(windowURL(5).hasPrefix("http://127.0.0.1:"), "in the hub's window")
        Thread.sleep(forTimeInterval: 1)
        shot("servers-last-seen")
        let n = log().count
        unset("hang-e1", "hang-s1")
        seen("live again", from: n, 60, stream)
        drawn(30)
        app.terminate()
    }

    /// The owner chose the first server while the app was away, and the phone found its network only after the app was back: the
    /// hello is asked again, and the hub goes by the chosen one with no second showing.
    func test74ChosenBeforeTheNetworkCame() {
        launch()
        openHub()
        drawn(60)
        home()
        set("servers", #"["s1.example.test", "e1.example.test"]"#)
        set("down-e1")
        set("down-s1")
        app.activate()
        Thread.sleep(forTimeInterval: 2.5)
        let n = log().count
        unset("down-e1", "down-s1")
        seen("the page's stream by the chosen one", from: n, 20) { stream($0) && !eu($0) }
        set("servers", #"["e1.example.test", "s1.example.test"]"#)
        app.terminate()
    }

    /// Neither server answers and nothing is kept: the window says so in time, "Try again" opens the hub once they do.
    func test75NeitherAnswers() {
        anew()
        set("mute-e1")
        set("mute-s1")
        launch()
        openHub()
        let t0 = Date()
        XCTAssertTrue(text("does not answer", 60), "does not answer, by the hello's limit")
        print("HUBE2E neither answers: said \(String(format: "%.1f", Date().timeIntervalSince(t0))) s")
        unset("mute-e1", "mute-s1")
        app.buttons["Try again"].tap()
        drawn(60)
        app.terminate()
    }
}
