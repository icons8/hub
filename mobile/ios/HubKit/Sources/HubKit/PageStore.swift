import Foundation

/// The two files a hub's page cannot start without, kept on the phone: its document "/" and its strings "/i18n.json"
/// (every module of the page waits for them). The window's first request of each is answered from here at once and
/// asked of the hub beside (LoopbackProxy): an unchanged answer keeps the copy, a new one replaces it for the next start,
/// any other answer drops it. A copy is for the language it was asked in (both vary by Accept-Language). At most
/// `PageStore.most` bytes a file — two files a hub; the folder goes when the hub is forgotten. The same as Android's.
public final class PageStore {
    public struct Entry: Equatable {
        public let headers: [Header]
        public let body: Data
        public let lang: String
        public let etag: String

        public static func == (a: Entry, b: Entry) -> Bool {
            a.body == b.body && a.lang == b.lang && a.etag == b.etag && a.headers.map { "\($0.name):\($0.value)" } == b.headers.map { "\($0.name):\($0.value)" }
        }
    }

    /// A file a hub's copy may take: the document is some 35 KB, the strings some 220 KB (a big catalog fits).
    public static let most = 1_000_000
    /// What of the hub's answer is kept: what the page reads; no cookie, no date, no length (counted anew).
    static let keep: Set<String> = ["content-type", "content-encoding", "content-language", "etag", "cache-control", "vary",
                                    "content-security-policy", "x-frame-options", "x-content-type-options", "referrer-policy",
                                    ProxyRules.hashesHeader.lowercased()]

    let dir: URL

    public init(dir: URL) { self.dir = dir }

    /// Every kept file's name.
    public static let names = ["doc", "i18n"]

    /// The name of a kept file for a request target, or nil when the target is not one of the two.
    public static func name(_ target: String) -> String? {
        switch target {
        case "/": return "doc"
        case "/i18n.json": return "i18n"
        default: return nil
        }
    }

    private func meta(_ name: String) -> URL { dir.appendingPathComponent(name + ".json") }
    private func body(_ name: String) -> URL { dir.appendingPathComponent(name + ".body") }

    public func has(_ name: String) -> Bool { FileManager.default.fileExists(atPath: meta(name).path) }

    public func get(_ name: String, lang: String) -> Entry? {
        guard let m = try? Data(contentsOf: meta(name)),
              let o = try? JSONSerialization.jsonObject(with: m) as? [String: Any],
              let l = o["lang"] as? String, l == lang, let etag = o["etag"] as? String, let size = o["size"] as? Int,
              let hs = o["headers"] as? [[String]], let b = try? Data(contentsOf: body(name)), b.count == size else { return nil }
        return Entry(headers: hs.compactMap { $0.count == 2 ? ($0[0], $0[1]) : nil }, body: b, lang: l, etag: etag)
    }

    /// A copy of the hub's answer (200 with an ETag): the body first, then its description — a half-written one is no copy.
    public func put(_ name: String, headers: [Header], body data: Data, lang: String) {
        guard let etag = headers.first(where: { $0.name.lowercased() == "etag" })?.value, data.count <= Self.most,
              !headers.contains(where: { $0.name.lowercased() == "cache-control" && $0.value.lowercased().contains("no-store") }) else {
            return remove(name)
        }
        let kept = headers.filter { Self.keep.contains($0.name.lowercased()) }.map { [$0.name, $0.value] }
        do {
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            try data.write(to: body(name), options: .atomic)
            let m = try JSONSerialization.data(withJSONObject: ["lang": lang, "etag": etag, "size": data.count, "headers": kept] as [String: Any])
            try m.write(to: meta(name), options: .atomic)
        } catch {
            remove(name)
        }
    }

    public func remove(_ name: String) {
        try? FileManager.default.removeItem(at: meta(name))
        try? FileManager.default.removeItem(at: body(name))
    }

    /// Where a hub's copies live: the app's own support folder, out of backups.
    public static func of(route: String) -> PageStore {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        var dir = base.appendingPathComponent("hub-page", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        var v = URLResourceValues()
        v.isExcludedFromBackup = true
        try? dir.setResourceValues(v)
        return PageStore(dir: dir.appendingPathComponent(route, isDirectory: true))
    }

    /// The hub is forgotten: its copies go.
    public static func forget(route: String) {
        try? FileManager.default.removeItem(at: of(route: route).dir)
    }
}
