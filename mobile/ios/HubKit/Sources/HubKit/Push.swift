import CryptoKit
import Foundation

/// A push of a paired hub (§3.7), opened on the phone: HPKE base mode, DHKEM(X25519, HKDF-SHA256) + HKDF-SHA256 +
/// ChaCha20-Poly1305, info "hub-connect-v1 push|<route>|<device>", the blob enc || ciphertext. Only the phone and its
/// hub know the push key, so the service in between can neither read nor forge the text.
public enum PushOpen {
    public static func info(route: String, device: String) -> Data { Data("hub-connect-v1 push|\(route)|\(device)".utf8) }

    /// The plain object, or nil when the blob is not this phone's (another key, another hub, broken).
    public static func open(_ h: String, privateKey: Data, route: String, device: String) -> [String: Any]? {
        guard let blob = Der.fromBase64url(h), blob.count > 32,
              let key = try? Curve25519.KeyAgreement.PrivateKey(rawRepresentation: privateKey) else { return nil }
        let enc = blob.prefix(32)
        let ct = blob.dropFirst(32)
        guard var r = try? HPKE.Recipient(privateKey: key, ciphersuite: .Curve25519_SHA256_ChachaPoly,
                                          info: info(route: route, device: device), encapsulatedKey: Data(enc)),
              let plain = try? r.open(Data(ct)),
              let obj = try? JSONSerialization.jsonObject(with: plain) as? [String: Any] else { return nil }
        return obj
    }
}

/// Which pushes the phone shows (§3.7, §7): not older than 24 h by the hub's clock against the phone's, not one it has
/// seen, and a "closed" takes away only the banners older than its own time — the same rules as the Android PushRules.
public final class PushRules {
    public static let day: Int64 = 24 * 3600
    public static let skew: Int64 = 10 * 60   // a phone's clock a little behind the hub's still takes a fresh push
    static let url = #"^#/s/[A-Za-z0-9._-]{1,80}(/q\d{1,9})?$"#

    public struct Clear: Equatable {
        public let keys: [String]
        public let open: [String]?
        public let before: Int64
        /// The hub's own count of the questions waiting for an answer (an older hub does not send it).
        public let waits: Int?
        public init(keys: [String], open: [String]?, before: Int64, waits: Int? = nil) {
            self.keys = keys
            self.open = open
            self.before = before
            self.waits = waits
        }

        /// The number this push puts on the icon for its hub: the questions waiting for an answer. `open` is the
        /// banners to keep — a notification and a batch banner are in it too, a banner of the push itself already — so
        /// only an older hub, which tells nothing else, is counted by it (each key once). Nil: the push says nothing.
        public var badge: Int? { waits ?? open.map { Set($0).count } }
    }

    public enum Verdict: Equatable {
        case drop
        case show(id: String, ts: Int64, key: String, title: String, body: String, url: String, hub: String, clear: Clear)
        case clear(Clear)
    }

    public private(set) var seen: [String]
    let now: () -> Int64

    public init(seen: [String], now: @escaping () -> Int64 = { Int64(Date().timeIntervalSince1970) }) {
        self.seen = seen
        self.now = now
    }

    static func int(_ v: Any?) -> Int64? {
        if let n = v as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() { return n.int64Value }
        return nil
    }

    /// p — the opened plain JSON ({v, id, ts, name, hub: {…}, title, body, url}); kind — the envelope's "alert"|"clear".
    public func judge(_ p: [String: Any], kind: String? = nil) -> Verdict {
        let id = p["id"] as? String ?? ""
        // the id only tells a replay apart: hex (§3.7) or base64url (the hub's connect module writes 12 random bytes so)
        guard Self.int(p["v"]) == 1, LinkPolicy.matches(id, "^[A-Za-z0-9_-]{16,64}$"), let ts = Self.int(p["ts"]), ts >= 0
        else { return .drop }
        if ts < now() - Self.day || ts > now() + Self.skew { return .drop }
        guard let hub = p["hub"] as? [String: Any] else { return .drop }
        if seen.contains(id) { return .drop }
        seen.append(id)
        func list(_ name: String) -> [String]? { (hub[name] as? [Any])?.map { $0 as? String ?? "" } }
        let waits = Self.int(hub["waits"]).flatMap { (0...99_999).contains($0) ? Int($0) : nil }
        let clear = Clear(keys: list("closed") ?? [], open: list("open"), before: ts, waits: waits)
        let key = hub["key"] as? String ?? ""
        let body = p["body"] as? String ?? ""
        if kind == "clear" || key.isEmpty || body.isEmpty { return .clear(clear) }
        let u = p["url"] as? String ?? ""
        return .show(id: id, ts: ts, key: key, title: String((p["title"] as? String ?? "").prefix(80)),
                     body: String(body.prefix(160)), url: LinkPolicy.matches(u, Self.url) ? u : "",
                     hub: String((p["name"] as? String ?? "").prefix(64)), clear: clear)
    }
}

/// The hub's hello answer (§3.5), read: a hub without it is older than the app needs.
public enum Hello {
    public enum Answer: Equatable {
        case ok(name: String, version: String, updateApp: Bool)
        case hubTooOld
        case revoked
        /// The hub's page has a password and this phone is not signed in (401 {code: "signin"}): the window shows the
        /// hub's own sign-in form — its page "/" — and hello is asked again once it is passed.
        case signIn
    }

    public struct Failed: Error { public let status: Int }

    public static func read(status: Int, body: Data, appVersion: String) throws -> Answer {
        let text = String(decoding: body, as: UTF8.self)
        if status == 403 && text.contains("\"device_revoked\"") { return .revoked }
        if status == 404 { return .hubTooOld }
        if status == 401, (try? JSONSerialization.jsonObject(with: body) as? [String: Any])?["code"] as? String == "signin" {
            return .signIn
        }
        if status != 200 { throw Failed(status: status) }
        guard let j = try? JSONSerialization.jsonObject(with: body) as? [String: Any], PushRules.int(j["v"]) == 1
        else { return .hubTooOld }
        let min = j["mobile_min"] as? String
        return .ok(name: j["name"] as? String ?? "", version: j["version"] as? String ?? "",
                   updateApp: min.map { older(appVersion, $0) } ?? false)
    }

    /// The questions waiting for an answer in the hub now, as its hello says (an older hub: nil).
    public static func waits(_ body: Data) -> Int? {
        guard let j = try? JSONSerialization.jsonObject(with: body) as? [String: Any], PushRules.int(j["v"]) == 1,
              let n = PushRules.int(j["waits"]), (0...99_999).contains(n) else { return nil }
        return Int(n)
    }

    /// "0.1.0" < "0.2" by numbers; anything not a number counts as 0.
    public static func older(_ a: String, _ b: String) -> Bool {
        let x = a.split(separator: ".", omittingEmptySubsequences: false).map { Int($0) ?? 0 }
        let y = b.split(separator: ".", omittingEmptySubsequences: false).map { Int($0) ?? 0 }
        for i in 0..<max(x.count, y.count) {
            let p = i < x.count ? x[i] : 0
            let q = i < y.count ? y[i] : 0
            if p != q { return p < q }
        }
        return false
    }
}
