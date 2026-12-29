import Foundation

/// The paths the window's proxy answers itself, never the hub (spec d3626933 §2.1): /__app/… on the page's own origin,
/// behind the same launch secret as every request of the window. What it answers is decided here, apart from moving the
/// bytes (the proxy calls answer() for a target under `prefix` and writes what it gets):
///
///     GET    /__app/kv?keys=a,b,feeds.*   200 {"values": {name: text}} — the kept ones of these (a missing one is absent)
///     PUT    /__app/kv/<name>             204 once on the disk; 400 a bad name, 413 {"error": "too_big" | "full"}
///     DELETE /__app/kv/<name>             204
///     GET    /__app/outbox                200 {"entries": [{id, at, target, state, status, body, answer}]} (Outbox)
///     POST   /__app/outbox/<id>/again     200 {"entry": …} — sent again (a refused, stale or paused one)
///     DELETE /__app/outbox/<id>           204 — the page has its outcome, or the person took the words back
///
/// A change (anything but GET) without the X-Hub header: 403, as the hub answers.
/// No store (a window whose hub keeps nothing, the Files port): 404, as a hub without these paths would say. The same as
/// Android's AppRoutes; the cases both check are mobile/test/app-routes.json and outbox.json.
public enum AppRoutes {
    public static let prefix = "/__app/"
    /// The names one GET may ask for.
    public static let mostNames = 200

    public struct Answer {
        public let status: Int
        public let body: Data
        public var headers: [(String, String)] = []
        public var type: String? { body.isEmpty ? nil : "application/json" }

        public init(status: Int, body: Data, headers: [(String, String)] = []) {
            self.status = status
            self.body = body
            self.headers = headers
        }
    }

    public static func mine(_ target: String) -> Bool { target.hasPrefix(prefix) }

    /// The page's number of a change (appdata.js): the older of two writes of a name never lands over the newer.
    public static let orderHeader = "X-Hub-Order"
    /// The number of the message written before this one to the same session, while it has no answer (api.js).
    public static let afterHeader = "X-Hub-After"

    /// A request's order (its X-Hub-Order or X-Hub-After), 0 when it has none or it is not a number.
    public static func order(_ header: String?) -> Int64 {
        guard let h = header?.trimmingCharacters(in: .whitespaces), let n = Int64(h), n > 0 else { return 0 }
        return n
    }

    /// What the page gets for a send the outbox keeps while the hub did not answer it: "on the phone, it goes when it
    /// can" — the status of "no answer" (the page's own retry rules stay right), marked so the page can tell.
    public static func kept(_ e: Outbox.Entry) -> Answer {
        var a = json(503, ["error": "kept", "id": e.id])
        a.headers = [(Outbox.keptHeader, "kept")]
        return a
    }

    /// `marked`: the request carries X-Hub, as the hub wants of every change (a form or a link of another origin cannot
    /// set it): a change without it is refused, 403. `order` — X-Hub-Order of a change of /__app/kv (DataStore.put), 0
    /// when there is none.
    public static func answer(_ store: DataStore?, _ outbox: Outbox?, method: String, target: String, body: Data?,
                              marked: Bool, order: Int64 = 0) -> Answer {
        if method != "GET" && !marked { return refuse(403, "x_hub") }
        let path = target.split(separator: "?", maxSplits: 1, omittingEmptySubsequences: false).first.map(String.init) ?? target
        if path == "/__app/kv" || path.hasPrefix("/__app/kv/") {
            guard let store else { return refuse(404, "not_found") }
            return kv(store, method: method, path: path, target: target, body: body, order: order)
        }
        if path == "/__app/outbox" || path.hasPrefix("/__app/outbox/") {
            guard let outbox else { return refuse(404, "not_found") }
            return box(outbox, method: method, path: path)
        }
        return refuse(404, "not_found")
    }

    private static func kv(_ store: DataStore, method: String, path: String, target: String, body: Data?, order: Int64) -> Answer {
        if path == "/__app/kv" {
            guard method == "GET" else { return refuse(405, "method") }
            guard let q = keys(target).removingPercentEncoding else { return refuse(400, "bad_name") }
            let names = q.split(separator: ",").map(String.init).filter { !$0.isEmpty }
            guard names.count <= mostNames,
                  names.allSatisfy({ pageName($0.hasSuffix(".*") ? String($0.dropLast(2)) : $0) }) else {
                return refuse(400, "bad_name")
            }
            var values: [String: String] = [:]
            for (k, v) in store.get(names) { values[k] = String(decoding: v, as: UTF8.self) }
            return json(200, ["values": values])
        }
        guard let name = String(path.dropFirst("/__app/kv/".count)).removingPercentEncoding else { return refuse(400, "bad_name") }
        if ["PUT", "DELETE"].contains(method), !pageName(name) { return refuse(400, "bad_name") }
        do {
            switch method {
            case "PUT": try store.put(name, body ?? Data(), order: order)
            case "DELETE": try store.delete(name, order: order)
            default: return refuse(405, "method")
            }
            return Answer(status: 204, body: Data())
        } catch DataStore.Failure.badName {
            return refuse(400, "bad_name")
        } catch DataStore.Failure.tooBig {
            return refuse(413, "too_big")
        } catch DataStore.Failure.full {
            return refuse(413, "full")
        } catch {
            return refuse(507, "disk")
        }
    }

    /// A name the page may keep under: the store's, but none of the outbox's (outbox.<id>: the app's own, written only by
    /// the outbox — a page's value there would be sent to the hub as the owner's words).
    static func pageName(_ name: String) -> Bool {
        DataStore.valid(name) && name != Outbox.prefix && !name.hasPrefix(Outbox.prefix + ".")
    }

    /// The words of a status the proxy answers itself.
    public static func reason(_ status: Int) -> String {
        switch status {
        case 200: return "OK"
        case 204: return "No Content"
        case 400: return "Bad Request"
        case 403: return "Forbidden"
        case 404: return "Not Found"
        case 405: return "Method Not Allowed"
        case 413: return "Payload Too Large"
        case 503: return "Service Unavailable"
        case 507: return "Insufficient Storage"
        default: return "Error"
        }
    }

    private static func box(_ o: Outbox, method: String, path: String) -> Answer {
        if path == "/__app/outbox" {
            guard method == "GET" else { return refuse(405, "method") }
            return json(200, ["entries": o.list().map(entry)])
        }
        guard let rest = String(path.dropFirst("/__app/outbox/".count)).removingPercentEncoding else { return refuse(400, "bad_name") }
        let again = rest.hasSuffix("/again")
        let id = again ? String(rest.dropLast("/again".count)) : rest
        guard Outbox.validId(id) else { return refuse(400, "bad_name") }
        if again, method == "POST" {
            guard let e = o.again(id) else { return o.get(id) == nil ? refuse(404, "not_found") : refuse(507, "disk") }
            return json(200, ["entry": entry(e)])
        }
        if !again, method == "DELETE" {
            return o.drop(id) ? Answer(status: 204, body: Data()) : refuse(507, "disk")
        }
        return refuse(405, "method")
    }

    private static func entry(_ e: Outbox.Entry) -> [String: Any] {
        ["id": e.id, "at": e.at, "target": e.target, "state": e.state, "status": e.status,
         "body": String(decoding: e.body, as: UTF8.self), "answer": String(decoding: e.answer, as: UTF8.self)]
    }

    /// The query's `keys` as it came (percent-encoded), "" when there is none.
    private static func keys(_ target: String) -> String {
        guard let q = target.firstIndex(of: "?") else { return "" }
        for part in target[target.index(after: q)...].split(separator: "&") {
            let kv = part.split(separator: "=", maxSplits: 1, omittingEmptySubsequences: false)
            if kv.count == 2, kv[0] == "keys" { return String(kv[1]) }
        }
        return ""
    }

    private static func json(_ status: Int, _ o: [String: Any]) -> Answer {
        Answer(status: status, body: (try? JSONSerialization.data(withJSONObject: o)) ?? Data())
    }

    private static func refuse(_ status: Int, _ code: String) -> Answer { json(status, ["error": code]) }
}
