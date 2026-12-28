import HubKit
import UIKit
import UserNotifications

/// The app's side of "waiting for you" on iOS (§6.1): the APNs token to every paired hub, the background "clear"
/// pushes, the banners of a hub taken away when its window opens, and a tap on a banner opening the hub at the question.
/// The banner itself is written by the notification extension, which opens the push before it is shown.
final class Pushes: NSObject, UNUserNotificationCenterDelegate {
    static let shared = Pushes()

    /// After a pairing (not on the first start): the permission with the reason the shell just showed, then the token.
    static func afterPairing() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .badge, .sound]) { ok, _ in
            guard ok else { return }
            DispatchQueue.main.async { UIApplication.shared.registerForRemoteNotifications() }
        }
    }

    /// A start with paired hubs: a question about notifications the person never answered (the app was closed
    /// before it showed) is asked again; one answered either way is not.
    static func askIfNeverAnswered() {
        UNUserNotificationCenter.current().getNotificationSettings { s in
            if s.authorizationStatus == .notDetermined { DispatchQueue.main.async { afterPairing() } }
        }
    }

    /// The token this start of the app got (none yet: notifications not allowed, or the system has not answered).
    private static var token: Data?
    private static let tokenLock = NSLock()

    /// The token to one hub again: one that refused it until this phone signed in to its page (401) takes it now. No
    /// token yet in this start (the system's answer late, or failed): asked of the system again, when notifications are
    /// allowed — it comes to `register`, for every hub.
    static func again(_ route: String) {
        tokenLock.lock()
        let t = token
        tokenLock.unlock()
        if let t { return register(t, only: route) }
        UNUserNotificationCenter.current().getNotificationSettings { s in
            guard s.authorizationStatus == .authorized || s.authorizationStatus == .provisional else { return }
            DispatchQueue.main.async { UIApplication.shared.registerForRemoteNotifications() }
        }
    }

    /// The token to each paired hub (or to `only`) over its channel: the same /api/push/register the page's push module
    /// has. With the hub's cookies as its window keeps them: a hub whose page has a password takes it only from a
    /// signed-in phone.
    static func register(_ token: Data, only: String? = nil) {
        tokenLock.lock()
        Self.token = token
        tokenLock.unlock()
        let hex = token.map { String(format: "%02x", $0) }.joined()
        #if DEBUG
        let env = "sandbox"
        #else
        let env = "production"
        #endif
        DispatchQueue.global(qos: .utility).async {
            for route in Vault.routes() where only == nil || route == only {
                guard let ch = Vault.channel(route) else { continue }
                let body: [String: Any] = ["token": hex, "platform": "apns", "env": env, "mode": "asks", "caps": ["clear"]]
                let client = HubViewPlugin.client(ch)
                // a hub on two servers: once more, by the one that answers then (the same token twice is the same)
                for _ in 0..<(client.servers.plan(files: false).other == nil ? 1 : 2) {
                    do {
                        let (status, _) = try client.request(
                            "POST", "/api/push/register", json: try JSONSerialization.data(withJSONObject: body))
                        NSLog("HubPush register \(route.prefix(6)): \(status)")
                        break
                    } catch {
                        NSLog("HubPush register \(route.prefix(6)): \(error)")
                    }
                }
                refresh(route)   // a hub that took no token may still answer: the number is its word either way
            }
        }
    }

    /// A background push ("clear"): banners of questions closed elsewhere, or no longer open, go — only older ones.
    static func background(_ info: [AnyHashable: Any], done: @escaping () -> Void) {
        guard let o = PushBox.open(kind: info["kind"] as? String, h: info["h"] as? String) else { return done() }
        switch o.verdict {
        case .clear(let c): clear(o.route, c, done: done)
        case .show(_, _, let key, _, _, _, _, let c):
            clear(o.route, PushRules.Clear(keys: c.keys, open: c.open.map { $0 + [key] }, before: c.before, waits: c.waits),
                  done: done)
        case .drop: done()
        }
    }

    static func clear(_ route: String, _ c: PushRules.Clear, done: @escaping () -> Void = {}) {
        let center = UNUserNotificationCenter.current()
        center.getDeliveredNotifications { list in
            let gone = list.filter { n in
                let u = n.request.content.userInfo
                guard u["hub_route"] as? String == route, let key = u["hub_key"] as? String else { return false }
                let out = c.keys.contains(key) || (c.open.map { !$0.contains(key) } ?? false)
                return out && n.date.timeIntervalSince1970 <= Double(c.before) + 1
            }
            center.removeDeliveredNotifications(withIdentifiers: gone.map(\.request.identifier))
            badge(route, open: c.badge)
            done()
        }
    }

    /// The hub's window opened: none of its banners is news any more. `counted` — a hello on its way brings the number.
    static func clearHub(_ route: String, counted: Bool = false) {
        let center = UNUserNotificationCenter.current()
        center.getDeliveredNotifications { list in
            center.removeDeliveredNotifications(withIdentifiers: list.filter {
                $0.request.content.userInfo["hub_route"] as? String == route || $0.request.content.threadIdentifier == route
            }.map(\.request.identifier))
            badge()
        }
        if !counted { refresh(route) }
    }

    /// The number of questions waiting in this hub now, from the hub itself (its hello). A push that never came — the
    /// app was closed, iOS held a silent one back — leaves an old number on the icon, and nothing else would put it
    /// right: the hub's own word does, whenever its window opens and at every start. Offline: the number stays.
    static func refresh(_ route: String) {
        guard let ch = Vault.channel(route) else { return }
        DispatchQueue.global(qos: .utility).async {
            if let r = try? HubViewPlugin.client(ch).hello() { count(route, r) }
        }
    }

    /// The number a hello brought.
    static func count(_ route: String, _ hello: (Int, Data)) {
        if hello.0 == 200, let n = Hello.waits(hello.1) { badge(route, open: n) }
    }

    /// The number on the icon: the questions open in all paired hubs, as their latest pushes counted them.
    static func badge(_ route: String = "", open: Int? = nil) {
        UNUserNotificationCenter.current().setBadgeCount(PushBox.badge(route: route, open: open))
    }

    // a banner while the app is open: shown as well (the person may be in another hub's window)
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void) {
        done([.banner, .list, .sound])
    }

    // a tap: the hub at its question, through the same link the shell reads (icons8-hub://open)
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler done: @escaping () -> Void) {
        let u = response.notification.request.content.userInfo
        // the extension wrote where it leads; a banner it did not open (no time for it) is opened here
        var route = u["hub_route"] as? String
        var url = u["hub_url"] as? String ?? ""
        if route == nil, let t = PushBox.target(h: u["h"] as? String) {
            route = t.route
            url = t.url
        }
        if let route, LinkPolicy.matches(route, "^[a-z2-7]{26}$") {
            var link = "icons8-hub://open?hub=\(route)"
            let to = url.replacingOccurrences(of: "#/", with: "")
            if !to.isEmpty { link += "&to=\(to)" }
            if let url = URL(string: link) {
                DispatchQueue.main.async { HubLinks.open(url) }
            }
        }
        done()
    }
}
