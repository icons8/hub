import Foundation
import HubKit
import Network

/// The hub's connections through hub-connect's two servers (hub spec d4690251 §2): ServerWay says which one is the way, here
/// it is dialled, asked and judged. The hub's names, cookies and key are the paired ones on both; a connection belongs to one
/// server for its whole life. A hub of one server: everything as before.
extension HubClient {
    static let hello = "/api/app/hello"

    /// The hub's stream says something every 15 s (modules/web/server.py STREAM_WAIT): three times that with no byte
    /// is a dead connection. A debug build takes HUB_E2E_STREAM_SILENCE (seconds) for its e2e.
    static var streamFor: TimeInterval {
        #if DEBUG
        if let v = ProcessInfo.processInfo.environment["HUB_E2E_STREAM_SILENCE"].flatMap(TimeInterval.init) { return v }
        #endif
        return ServerTimes.streamFor
    }

    /// An open connection through exactly this server, nobody watching it.
    private func dial(_ server: String, files: Bool, timeout: TimeInterval = ServerTimes.openMost) throws -> Upstream {
        let e = epochNow
        let u = Upstream(host: channel.name(files: files, on: server), port: 443, dialPort: channel.dialPort, pin: channel.pin,
                         identity: identity(), server: server)
        try u.open(timeout: timeout)
        u.epoch = e
        return u
    }

    /// A new connection through the service: the server of now, the other one beside it when it does not open in openFor (or at
    /// once when it failed). The caller writes its request on the one it gets, so the request goes once.
    func relayConnect(files: Bool, after broken: String? = nil) throws -> Upstream {
        let p = servers.plan(files: files)
        guard let other = p.other else { return watched(try dial(p.now, files: files), files: files) }
        let first = broken == p.now ? other : p.now, second = first == p.now ? other : p.now
        let began = ProcessInfo.processInfo.systemUptime
        // the second one has what is left of the time to open: with neither there, the failure is said no later than before
        let left = { ServerTimes.openMost - (ProcessInfo.processInfo.systemUptime - began) }
        let got = try FirstOf.run(after: ServerTimes.openFor, first: { begin in begin(); return try self.dial(first, files: files) },
                                  second: { try self.dial(second, files: files, timeout: max(1, left())) }, late: { $0.close() },
                                  // the paired server's word: a changed key said by the other one alone unpairs nothing
                                  why: { a, b in first == self.channel.s ? a : b })
        if got.bySecond { out(first, files: files, gen: p.gen, stalled: false) }
        return watched(got.value, files: files)
    }

    /// Its silences are looked into while it carries the page's requests (an ask has limits of its own, shorter ones).
    private func watched(_ u: Upstream, files: Bool) -> Upstream {
        u.onQuiet = { [weak self] u, begun, steps in self?.quiet(u, files: files, begun: begun, steps: steps) }
        u.onDead = { [weak self] u in if u.silence.streams { self?.dead(u, files: files) } }
        return u
    }

    private func out(_ s: String, files: Bool, gen: Int, stalled: Bool, still: Bool = true) {
        guard servers.out(s, files: files, gen: gen, stalled: stalled, still: still) else { return }
        NSLog("HubServers %@ out for %@ (%@)", Self.label(s), files ? "Files" : "the page", stalled ? "stopped" : "not open")
        switched(files)
    }

    static func label(_ server: String) -> String { String(server.prefix { $0 != "." }) }

    /// The hub answers a hello through exactly this server, on a connection made for it (kept for the next requests).
    private func ask(_ server: String, files: Bool) -> Bool {
        guard let u = try? dial(server, files: files, timeout: ServerTimes.askFor) else { return false }
        u.silence.limit = ServerTimes.askFor
        guard let (status, _) = try? request("GET", Self.hello, on: watched(u, files: files), files: files) else { return false }
        return status < 500
    }

    /// No byte of the hub on this connection for a while (Upstream.wait). An answer that began and stopped: the other server is
    /// asked, and when it answers the connection ends. No byte yet: the hub may only be busy — both are asked, and it ends
    /// only when its own server stays silent. The connections silent meanwhile share the look.
    private func quiet(_ u: Upstream, files: Bool, begun: Bool, steps: Int) {
        guard let s = u.server, let other = servers.relief(of: s, files: files) else { return }
        let key = "\(s) \(files) \(begun)"
        looksLock.lock()
        let under = looks[key] != nil
        looks[key, default: []].append((u, steps))
        looksLock.unlock()
        if under { return }
        let gen = servers.plan(files: files).gen
        Thread.detachNewThread { [self] in
            let isOut = begun ? ask(other, files: files)
                : FirstOf.isOut(grace: ServerTimes.graceFor, other: { self.ask(other, files: files) }, same: { self.ask(s, files: files) })
            looksLock.lock()
            let all = looks.removeValue(forKey: key) ?? []
            looksLock.unlock()
            // (another generation: the app was away meanwhile, or the network is another)
            guard isOut, servers.plan(files: files).gen == gen else { return }
            out(s, files: files, gen: gen, stalled: begun, still: all.contains { $0.u.still($0.steps) })
            for x in all { x.u.move(ifStill: x.steps) }
        }
    }

    /// The page's stream was silent for its whole time and has ended, whatever the servers say; the next one goes through the
    /// other server when that one answers.
    private func dead(_ u: Upstream, files: Bool) {
        guard let s = u.server, let other = servers.relief(of: s, files: files) else { return }
        let gen = servers.plan(files: files).gen
        Thread.detachNewThread { [self] in
            if ask(other, files: files) { out(s, files: files, gen: gen, stalled: true) }   // (its hello may pass: a long stream does not)
        }
    }

    /// A server closed its connection in the middle of an answer. -> true: the other one answered and is the way now, so the same
    /// may be asked there. At most once a showing: a server that broke off does not take over again.
    func broke(_ u: Upstream, files: Bool) -> Bool {
        guard !u.ended, let s = u.server, let other = servers.relief(of: s, files: files) else { return false }
        let gen = servers.plan(files: files).gen
        guard ask(other, files: files), servers.plan(files: files).gen == gen else { return false }
        out(s, files: files, gen: gen, stalled: true)
        return true
    }

    /// The hub's hello; not answered in helloFor after it was sent — the same through the other server, the first answer is it.
    func hello() throws -> (Int, Data) {
        let lock = NSLock()
        var used: Upstream?
        let gen = servers.plan(files: false).gen
        let first = { () -> Upstream? in lock.lock(); defer { lock.unlock() }; return used }
        let got: (value: (Int, Data), bySecond: Bool) = try FirstOf.run(after: ServerTimes.helloFor, first: { begin in
            let u = try self.connect(files: false)
            lock.lock(); used = u; lock.unlock()
            u.silence.limit = ServerTimes.helloMost
            return try self.request("GET", Self.hello, on: u, files: false, sent: begin)
        }, second: {
            // straight at home, one server, or neither opened: nothing else to ask
            guard let s = first()?.server, let other = self.servers.other(of: s) else {
                throw ChannelFailure(reason: "channel", detail: "no other server")
            }
            let u = try self.dial(other, files: false)
            u.silence.limit = ServerTimes.helloMost
            return try self.request("GET", Self.hello, on: self.watched(u, files: false), files: false)
        }, late: { _ in }, why: { a, _ in a })
        if got.bySecond, let u = first(), let s = u.server {
            out(s, files: false, gen: gen, stalled: false)
            u.close()
        }
        return got.value
    }

    /// What a hub's good hello says of its ways: the direct port at home, the servers — kept, and the chosen one tried.
    /// -> the direct port, for the caller to keep.
    func heard(_ hello: Data) -> Direct? {
        let d = Direct.of(hello: hello)
        learned(d)
        if servers.learned(ServerWay.of(hello: hello, paired: channel.s)) { saveServers(servers.json) }
        settle(files: false)
        settle(files: true)
        return d
    }

    /// The chosen server becomes the way of a destination once the hub answered a hello through exactly it: not at home
    /// straight, not through the other one, not on an old connection.
    private func settle(files: Bool) {
        guard let s = servers.toTry(files: files) else { return }
        Thread.detachNewThread { [weak self] in
            guard let self else { return }
            let ok = self.ask(s, files: files)
            let on = self.servers.tried(s, files: files, ok: ok)
            NSLog("HubServers %@ for %@: %@", Self.label(s), files ? "Files" : "the page", on ? "the way now" : ok ? "no longer chosen" : "no answer")
            if on {
                self.saveServers(self.servers.json)
                self.switched(files)
            } else { self.settle(files: files) }   // another one may have been chosen meanwhile
        }
    }
}
