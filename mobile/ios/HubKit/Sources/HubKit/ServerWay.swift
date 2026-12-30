import Foundation

/// The limits of the way through hub-connect's servers, all in one place. A slow hub loses nothing to them: none of them
/// ends a request by itself, each only starts a second try or a question beside it.
public enum ServerTimes {
    /// a connection to open, the second one beside it included
    public static let openMost: TimeInterval = 20
    /// a connection not open (TLS with the hub) this long: another is opened through the other server beside it
    public static let openFor: TimeInterval = 5
    /// hello asked and not answered this long: the same hello through the other server
    public static let helloFor: TimeInterval = 5
    /// a request with no byte of its answer, or an answer that stopped, this long: the servers are asked beside
    public static let silentFor: TimeInterval = 10
    /// the same inside a module's answer: the hub waits for its module a minute (modules/web/modproxy.py), a little over it
    public static let moduleFor: TimeInterval = 65
    /// the hub's page stream between two events (it says something every 15 s): dead. Inside an event it is silentFor
    public static let streamFor: TimeInterval = 45
    /// a hello nobody answers ends (the window says the hub is out of reach by then)
    public static let helloMost: TimeInterval = 30
    /// how long a server asked beside has to open and to answer, each
    public static let askFor: TimeInterval = 10
    /// ... and what the server in doubt still has once the other one answered
    public static let graceFor: TimeInterval = 5
}

/// The hub-connect servers of one hub as this phone goes to them: the paired one (its address is in the QR, for good) and
/// a second one the hub names in its hello (`servers`, the one chosen in the hub's settings first). Each destination (the
/// page, Files) has its own state:
/// - `at` — the server it goes through, the paired one until the chosen one answered a hello of its own; kept on the phone;
/// - `out` — the server that did not answer while the other one did: the other one takes over until the hub is shown again or
///   the network changes (shown()). At most one is out: with both silent it is the hub or the network, the order stays.
/// The hub's names, cookies and key stay the paired ones; only where the connection goes changes. The same as Android's.
public final class ServerWay {
    public struct Plan: Equatable {
        public let now: String
        public let other: String?
        /// marks made by a look begun before shown() are not taken after it
        public let gen: Int
    }

    private struct Way {
        var at: String
        var out: String?
        var stalled = Set<String>()   // stopped in the middle of an answer, short ones pass: its hello says nothing (no ping-pong)
        var trying = false
        var failed: String?           // the chosen one did not answer its hello: not again until the next hello
    }

    public let paired: String
    private let lock = NSLock()
    private var pair: [String]?       // the chosen one, the other one
    private var ways: [Bool: Way]
    private var gen = 0

    public init(paired: String, saved: Data? = nil) {
        self.paired = paired
        ways = [false: Way(at: paired), true: Way(at: paired)]
        guard let saved, let j = try? JSONSerialization.jsonObject(with: saved) as? [String: Any],
              j["main"] as? String == paired, let p = Self.parse(j["list"], paired: paired) else { return }
        pair = p
        for (files, name) in [(false, "web"), (true, "files")] {
            if let at = j[name] as? String, p.contains(at) { ways[files]?.at = at }
        }
    }

    /// hello's `servers`: the chosen one and the other one, the paired one always among them. nil — no choice: no field, or
    /// fewer than two addresses beside the paired one's (one name in the same domain, nothing else is ever dialled).
    public static func parse(_ j: Any?, paired: String) -> [String]? {
        guard let list = j as? [Any], let dot = paired.firstIndex(of: ".") else { return nil }
        let domain = String(paired[dot...])
        guard domain.dropFirst().contains(".") else { return nil }
        var good: [String] = []
        for s in list.prefix(8).compactMap({ $0 as? String }) where s.hasSuffix(domain) && !good.contains(s) {
            if LinkPolicy.matches(String(s.dropLast(domain.count)), "^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$") { good.append(s) }
        }
        guard let first = good.first else { return nil }
        if first != paired { return [first, paired] }
        return good.count > 1 ? [paired, good[1]] : nil
    }

    /// The servers of a hello's body.
    public static func of(hello body: Data, paired: String) -> [String]? {
        guard let j = try? JSONSerialization.jsonObject(with: body) as? [String: Any] else { return nil }
        return parse(j["servers"], paired: paired)
    }

    /// What the phone keeps of it; empty — nothing (no choice).
    public var json: Data {
        lock.lock(); defer { lock.unlock() }
        guard let pair, let web = ways[false]?.at, let files = ways[true]?.at else { return Data() }
        return (try? JSONSerialization.data(withJSONObject: ["main": paired, "list": pair, "web": web, "files": files], options: [.sortedKeys])) ?? Data()
    }

    private func now(_ w: Way) -> String { w.out == w.at ? other(w.at) ?? w.at : w.at }
    private func other(_ s: String) -> String? { pair.flatMap { p in p.contains(s) ? p.first { $0 != s } : nil } }

    /// The server the next connection goes through, and the other one.
    public func plan(files: Bool) -> Plan {
        lock.lock(); defer { lock.unlock() }
        let s = now(ways[files]!)
        return Plan(now: s, other: other(s), gen: gen)
    }

    public func other(of s: String) -> String? {
        lock.lock(); defer { lock.unlock() }
        return other(s)
    }

    /// The server that may take over for a silent `s`: not one that itself stopped in the middle since the hub was shown.
    public func relief(of s: String, files: Bool) -> String? {
        lock.lock(); defer { lock.unlock() }
        return other(s).flatMap { ways[files]!.stalled.contains($0) ? nil : $0 }
    }

    /// A hello's word (nil: it named none — the list is forgotten, the paired one is the only way). -> what is kept changed.
    @discardableResult
    public func learned(_ list: [String]?) -> Bool {
        lock.lock(); defer { lock.unlock() }
        for f in [false, true] { ways[f]!.failed = nil }
        guard list != pair else { return false }
        // the same two in another order: what is known of them stays, a silent one is no better for a new choice. Others: all of
        // it anew — nobody is sent to a server that never answered because an earlier one was silent
        let same = Set(list ?? []) == Set(pair ?? [])
        pair = list
        if !same { gen += 1 }
        for f in [false, true] {
            if !(list ?? [paired]).contains(ways[f]!.at) { ways[f]!.at = paired }
            if !same { ways[f]!.out = nil; ways[f]!.stalled = [] }
        }
        return true
    }

    /// The chosen server while the destination does not go through it yet: to be asked a hello of its own, one ask at a time
    /// (tried() ends it).
    public func toTry(files: Bool) -> String? {
        lock.lock(); defer { lock.unlock() }
        guard let chosen = pair?.first, let w = ways[files], w.at != chosen, !w.trying, w.failed != chosen else { return nil }
        ways[files]!.trying = true
        return chosen
    }

    /// The hello through `s` ended. -> true: the destination goes through it from now on (one the hub no longer names first
    /// decides nothing).
    @discardableResult
    public func tried(_ s: String, files: Bool, ok: Bool) -> Bool {
        lock.lock(); defer { lock.unlock() }
        ways[files]!.trying = false
        guard pair?.first == s, ways[files]!.at != s else { return false }
        guard ok else { ways[files]!.failed = s; return false }
        ways[files]!.at = s
        ways[files]!.out = nil
        ways[files]!.stalled.remove(s)
        return true
    }

    /// `s` did not answer while the other one did. `stalled` — it stopped in the middle of an answer. `still` — it is silent yet:
    /// an answer that went on while the other one was asked says nothing against its server. -> true: the next connections go
    /// elsewhere now.
    @discardableResult
    public func out(_ s: String, files: Bool, gen g: Int, stalled: Bool, still: Bool = true) -> Bool {
        lock.lock(); defer { lock.unlock() }
        guard still, g == gen, other(s) != nil else { return false }
        let was = now(ways[files]!)
        ways[files]!.out = s
        if stalled { ways[files]!.stalled.insert(s) }
        return now(ways[files]!) != was
    }

    /// The hub is shown again, the app is back in front, or the network is another: every server is worth a try.
    public func shown() {
        lock.lock(); defer { lock.unlock() }
        gen += 1
        for f in [false, true] {
            ways[f]!.out = nil
            ways[f]!.stalled = []
            ways[f]!.failed = nil
        }
    }
}

/// The silence of one connection, counted while its reader or writer waits for the hub: in looks of a second at most, so a
/// frozen app's time is not the hub's silence; any byte ends it, so a big answer on a slow network is as long as it is.
public struct Silence {
    public enum Word: Equatable {
        case nothing
        /// long: the servers are asked about it
        case ask
        /// past `limit`: the connection ends
        case dead
    }

    /// The hub's page stream, a hello: no byte this long and it is over; nil — no end of its own.
    public var limit: TimeInterval?
    /// A stream of events: silent for good reasons between two of them, never inside one.
    public var streams = false
    /// The answer is a module's (ProxyAnswer.isModule): it may stop to think halfway.
    public var module = false
    /// A byte of the answer to the last request came.
    public private(set) var begun = false
    private var tail: [UInt8] = []
    private var waited: TimeInterval = 0, said: TimeInterval = 0

    public init() {}

    public mutating func asked() { begun = false; module = false; tail = [] }
    public mutating func waits() { waited = 0; said = 0 }
    public mutating func heard(_ d: Data) {
        begun = true
        tail = Array((tail + d.suffix(8)).suffix(8))
    }

    /// The answer's head says what it is: only a stream of events is one, not a refusal (a 401's JSON) of a stream asked for.
    public mutating func answered(_ headers: [Header]) {
        streams = headers.contains { $0.name.lowercased() == "content-type" && $0.value.lowercased().hasPrefix("text/event-stream") }
    }

    /// The last bytes end an event: a blank line, or the mark the hub's packer flushes after each one (Z_SYNC_FLUSH) — with the
    /// end of its HTTP chunk after either.
    var between: Bool {
        var t = tail[...]
        if t.suffix(4) == [13, 10, 13, 10] { return true }   // the answer's head, or a blank line of CRLFs
        if t.suffix(2) == [13, 10] { t = t.dropLast(2) }
        return t.suffix(2) == [10, 10] || t.suffix(4) == [0, 0, 0xff, 0xff]
    }

    /// The last byte came in the middle of an event: a stream that ends here was cut, not closed by the hub between two.
    public var inside: Bool { streams && begun && !between }

    public mutating func look(after t: TimeInterval) -> Word {
        waited += min(1, max(0, t))
        if let limit, waited >= limit { return .dead }
        if streams, begun, between { return .nothing }
        let long = module ? ServerTimes.moduleFor : ServerTimes.silentFor
        guard waited - said >= long else { return .nothing }
        said += long
        return .ask
    }
}

/// Two tries of the same, the second beside the first and never instead of it.
public enum FirstOf {
    /// `first` at once; `second` when `after` seconds passed since `first` called its `begin`, or as soon as it failed. The one
    /// that came first is the answer (`bySecond`); the other, when it comes too, goes to `late`. Both failed — `why` of the two
    /// errors. A value is returned once, so what goes over it goes once.
    public static func run<T>(after: TimeInterval, first: @escaping (_ begin: @escaping () -> Void) throws -> T,
                              second: @escaping () throws -> T, late: @escaping (T) -> Void,
                              why: (_ first: Error, _ second: Error) -> Error) throws -> (value: T, bySecond: Bool) {
        let lock = NSCondition()
        var one: Result<T, Error>?, two: Result<T, Error>?
        var due: TimeInterval?, beside = false, over = false
        let uptime = { ProcessInfo.processInfo.systemUptime }
        let come = { (isSecond: Bool, r: Result<T, Error>) in
            lock.lock()
            let tooLate = over
            if isSecond { two = r } else { one = r }
            lock.broadcast()
            lock.unlock()
            if tooLate, case let .success(v) = r { late(v) }
        }
        Thread.detachNewThread {
            come(false, Result { try first { lock.lock(); due = due ?? uptime() + after; lock.broadcast(); lock.unlock() } })
        }
        lock.lock()
        defer { lock.unlock() }
        while true {
            if case let .success(v)? = one {
                over = true
                // both at the same moment: the second one's is not lost sight of
                if case let .success(w)? = two { DispatchQueue.global().async { late(w) } }
                return (v, false)
            }
            if case let .success(v)? = two { over = true; return (v, true) }
            if case let .failure(a)? = one, case let .failure(b)? = two { throw why(a, b) }
            var firstFailed = false
            if case .failure? = one { firstFailed = true }
            if !beside, firstFailed || due.map({ $0 <= uptime() }) ?? false {
                beside = true
                Thread.detachNewThread { come(true, Result { try second() }) }
            }
            if !beside, let due { _ = lock.wait(until: Date(timeIntervalSinceNow: max(0.001, due - uptime()))) } else { lock.wait() }
        }
    }

    /// Is a silent server out? Both are asked at once: out — the other one answered, and it did not, nor in `grace` after that.
    /// The other one silent too: no.
    public static func isOut(grace: TimeInterval, other: @escaping () -> Bool, same: @escaping () -> Bool) -> Bool {
        let lock = NSCondition()
        var answers: [Bool: Bool] = [:]
        for (isOther, ask) in [(true, other), (false, same)] {
            Thread.detachNewThread {
                let ok = ask()
                lock.lock()
                answers[isOther] = ok
                lock.broadcast()
                lock.unlock()
            }
        }
        lock.lock()
        defer { lock.unlock() }
        while answers[true] == nil, answers[false] != true { lock.wait() }
        guard answers[false] != true, answers[true] == true else { return false }
        let end = ProcessInfo.processInfo.systemUptime + grace
        while answers[false] == nil {
            let left = end - ProcessInfo.processInfo.systemUptime
            if left <= 0 { break }
            _ = lock.wait(until: Date(timeIntervalSinceNow: left))
        }
        return answers[false] != true
    }
}

/// What a request may do again after its way broke with no byte of its answer given to the page.
public enum Resend {
    /// Asking again changes nothing in the hub.
    public static func reads(_ method: String) -> Bool { method == "GET" || method == "HEAD" }

    /// On a kept connection that broke: once more on a new connection? `numbered` — words of the outbox (the hub takes a client_id once); `bodyLeft` — a big
    /// body of which nothing went yet: the hub cannot have done it. Anything else that was written may have been done and
    /// its answer lost: never sent again.
    public static func may(_ method: String, numbered: Bool, bodyLeft: Bool) -> Bool { reads(method) || numbered || bodyLeft }
}
