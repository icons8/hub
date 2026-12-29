import Foundation

/// The outbox's words sent again (spec d3626933 §2.4): when the hub answers anything (the window's first request, any
/// later one) and something may wait, what waits goes now — the same bytes, the same client_id, one at a time in the
/// order written; a try the hub does not take (no answer, 5xx, 408, 429) ends the pass, and the next one comes by itself
/// after a pause growing from pauseMs to mostPauseMs (a quiet page, its stream kept by the app's keeper, asks the hub
/// nothing that would start one) — or sooner, at the hub's next answer once the pause is over. Nothing here reads a
/// body: the status decides (Outbox.settle). The same as Android's OutboxSend.
public final class OutboxSend {
    /// A request to the hub over the window's channel: (target, headers, body) -> (status, answer); throws — no answer.
    public typealias Execute = (_ target: String, _ headers: [(String, String)], _ body: Data) throws -> (Int, Data)

    private let outbox: Outbox
    private let execute: Execute
    private let run: (@escaping () -> Void) -> Void
    private let after: (Int64, @escaping () -> Void) -> Void
    private let clock: () -> Int64
    private let lock = NSLock()
    private var busy = false
    private var planned = false   // a kick at the end of the pause is set
    private var ends: [() -> Void] = []   // who waits for the pass on its way to end (iOS's background time)
    private var maybe = true   // something may wait (unknown at the start: the entries of an earlier run)
    // after a pass the hub did not take: the next one waits pauseMs (it answers every request of the page meanwhile,
    // each would start one)
    private var notBefore: Int64 = 0
    private var fails = 0   // passes in a row the hub did not take

    /// The pause after a pass the hub did not take: pauseMs, doubled for each one in a row, at most mostPauseMs.
    public static let pauseMs: Int64 = 3000
    public static let mostPauseMs: Int64 = 60_000
    public static func pause(_ fails: Int) -> Int64 { min(mostPauseMs, pauseMs << Int64(min(max(fails - 1, 0), 5))) }

    public init(outbox: Outbox, execute: @escaping Execute, run: @escaping (@escaping () -> Void) -> Void,
                after: @escaping (Int64, @escaping () -> Void) -> Void = { ms, work in
                    DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + .milliseconds(Int(ms)), execute: work)
                },
                clock: @escaping () -> Int64 = { Int64(Date().timeIntervalSince1970 * 1000) }) {
        self.outbox = outbox
        self.execute = execute
        self.run = run
        self.after = after
        self.clock = clock
    }

    /// An entry stays waiting after a try the hub did not take (no answer, 5xx, 408, 429): it goes after the pause, by
    /// itself — not at once, which would only double the try.
    public func waiting() {
        _ = later()
    }

    /// The person's "send again": it goes now (or at the end of a pause under way).
    public func again() {
        lock.lock()
        maybe = true
        lock.unlock()
        kick()
    }

    /// One more waits, behind an earlier one (Outbox.behind): it goes with it, by the pause that one has.
    public func joined() { again() }

    /// The same with the app on its way to the background: it only waits, the way back (kick) sends it.
    public func noted() {
        lock.lock()
        maybe = true
        lock.unlock()
    }

    /// The hub took a request of the page's (2xx, 4xx): it is there — the pause after the failures in a row starts over,
    /// and what may wait goes now.
    public func heard() {
        lock.lock()
        fails = 0
        notBefore = 0
        planned = false   // a kick set for a long pause's end: a later failure sets its own short one (that kick runs idle)
        lock.unlock()
        kick()
    }

    /// The window closed: no pass starts after this (one set for a pause's end runs idle).
    public func stop() {
        lock.lock()
        stopped = true
        lock.unlock()
    }
    private var stopped = false

    /// The hub answered: what waits goes, unless nothing may wait or a pass is on its way. `done` — the pass ended (or
    /// none was needed): iOS ends its background time with it.
    /// A pass on its way: `done` waits for its end. In the pause after a pass the hub did not take, what waits goes at the
    /// pause's end (a quiet page asks the hub nothing more that would start it).
    public func kick(done: @escaping () -> Void = {}) {
        lock.lock()
        if stopped { lock.unlock(); return done() }
        if busy {   // the pass on its way sends what waits: its end is this caller's too
            ends.append(done)
            lock.unlock()
            return
        }
        let wait = notBefore - clock()
        let plan = maybe && wait > 0 && !planned
        if plan { planned = true }
        let go = maybe && wait <= 0
        if go { busy = true; ends.append(done) }
        lock.unlock()
        if plan { after(wait) { [self] in lock.lock(); planned = false; lock.unlock(); kick() } }
        guard go else { return done() }
        run { [self] in
            while true {
                let whole = pass()
                lock.lock()
                if whole && maybe && !stopped { lock.unlock(); continue }   // one more came during the pass
                break   // (the lock is held: none comes between this look and the end below)
            }
            busy = false
            let all = ends
            ends = []
            lock.unlock()
            for d in all { d() }
        }
    }

    /// One pass: -> true when everything due went and the hub took it (tests).
    @discardableResult
    public func pass() -> Bool {
        lock.lock()
        maybe = false
        lock.unlock()
        let last = outbox.due().last
        var tried = Set<String>()
        // read anew each time: one written earlier may have come during the try before. Not past the last one of the start:
        // those written since go by their own requests
        while let last, let e = outbox.due().first(where: { !tried.contains($0.id) && !last.before($0) }) {
            tried.insert(e.id)
            let cid = String(e.id.dropFirst(Outbox.prefix.count + 1))
            let got: (Int, Data)
            do {
                got = try execute(e.target, [("Content-Type", e.type), ("X-Hub", "1"), (Outbox.header, cid)], e.body)
            } catch {
                return later()
            }
            _ = outbox.settle(e.id, status: got.0, answer: got.1)
            if got.0 >= 500 || got.0 == 408 || got.0 == 429 { return later() }   // the hub does not take it now: later, in order
        }
        lock.lock()
        fails = 0
        lock.unlock()
        return true
    }

    /// The pass ends untaken: the next one after a pause growing with the failures in a row, set by itself.
    private func later() -> Bool {
        lock.lock()
        if stopped { lock.unlock(); return false }
        maybe = true
        fails += 1
        let pause = Self.pause(fails)
        notBefore = clock() + pause
        let plan = !planned
        if plan { planned = true }
        lock.unlock()
        if plan { after(pause) { [self] in lock.lock(); planned = false; lock.unlock(); kick() } }
        return false
    }

    /// What of an answer is kept for the page (a send's answer is a few hundred bytes).
    public static let answerMax = 1 << 20
}
