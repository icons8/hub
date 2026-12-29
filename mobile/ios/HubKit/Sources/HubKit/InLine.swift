import Foundation

/// The owner's messages to one session go to the hub one after another, as they were written: the page sends each by a
/// request of its own, and one held by a server that went silent would come after those written later (the outbox sends it
/// again). Each waits for the answer to the one before it, `most` seconds at most: a request on a connection the network forgot
/// has no end of its own. Messages to other sessions wait for nobody. The same as Android's.
public final class InLine {
    /// The app needs ten seconds to know a silent server and a few to ask the other one.
    public static let most: TimeInterval = 15

    private let lock = NSCondition()
    private let most: TimeInterval
    private var lines: [String: [(id: UUID, place: Int64)]] = [:]   // the first one is on its way, the rest by their place
    private var came: [(number: Int64, stands: Bool)] = []   // the page's numbers of the last messages here: whether in its line yet

    public init(most: TimeInterval = InLine.most) { self.most = most }

    /// The message `number` is here; it waits until the one written `before` it stands in its line: the browser may let two go at
    /// once, and the later one comes first. One that does not come is waited for a moment (cut on its way, or it went to an
    /// earlier window), one that is here and holds itself — as long as it does. 0 — none.
    public func hold(_ number: Int64, before: Int64, moment: TimeInterval = 1) {
        lock.lock()
        defer { lock.unlock() }
        note(number, stands: false)
        let t0 = Date()
        while before > 0 {
            let it = came.first { $0.number == before }
            let end = t0.addingTimeInterval(it == nil ? moment : most)
            if it?.stands == true || Date() >= end { return }
            _ = lock.wait(until: end)
        }
    }

    /// The message `number` is waited for no longer: it stands in its line, or it stands in none.
    private func stands(_ number: Int64) {
        lock.lock()
        note(number, stands: true)
        lock.unlock()
    }

    /// (under the lock)
    private func note(_ number: Int64, stands: Bool) {
        guard number > 0 else { return }
        if let i = came.firstIndex(where: { $0.number == number }) { came[i].stands = came[i].stands || stands }
        else { came = came.suffix(99) + [(number, stands)] }
        lock.broadcast()
    }

    /// `work` in its turn, or `late` when its turn did not come in time; nil — in no line, at once. `place` — of those that
    /// wait the lowest goes first (Outbox.Entry.place), of equal ones the one that came first.
    public func after<T>(_ line: String?, place: Int64, number: Int64 = 0, late: () throws -> T, _ work: () throws -> T) rethrows -> T {
        guard let line else {
            stands(number)
            return try work()
        }
        let me = UUID()
        lock.lock()
        var spots = lines[line] ?? [], i = spots.count
        while i > 1, spots[i - 1].place > place { i -= 1 }
        spots.insert((me, place), at: i)
        lines[line] = spots
        note(number, stands: true)
        let end = Date().addingTimeInterval(most)
        while lines[line]?.first?.id != me, lock.wait(until: end) {}
        let mine = lines[line]?.first?.id == me
        lock.unlock()
        defer {   // (a late one stands until it is done as well: the next does not overtake it)
            lock.lock()
            leave(line, me)
            lock.unlock()
        }
        return mine ? try work() : try late()
    }

    /// (under the lock)
    private func leave(_ line: String, _ me: UUID) {
        lines[line]?.removeAll { $0.id == me }
        if lines[line]?.isEmpty == true { lines[line] = nil }
        lock.broadcast()
    }
}
