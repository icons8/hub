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
    private var lines: [String: [UUID]] = [:]   // the first one is on its way

    public init(most: TimeInterval = InLine.most) { self.most = most }

    /// `work` in its turn, or `late` when its turn did not come in time; nil — in no line, at once.
    public func after<T>(_ line: String?, late: () throws -> T, _ work: () throws -> T) rethrows -> T {
        guard let line else { return try work() }
        let me = UUID()
        lock.lock()
        lines[line, default: []].append(me)
        let end = Date().addingTimeInterval(most)
        while lines[line]?.first != me, lock.wait(until: end) {}
        let mine = lines[line]?.first == me
        if !mine { leave(line, me) }
        lock.unlock()
        guard mine else { return try late() }
        defer {
            lock.lock()
            leave(line, me)
            lock.unlock()
        }
        return try work()
    }

    /// (under the lock)
    private func leave(_ line: String, _ me: UUID) {
        lines[line]?.removeAll { $0 == me }
        if lines[line]?.isEmpty == true { lines[line] = nil }
        lock.broadcast()
    }
}
