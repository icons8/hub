import Foundation

/// The owner's messages to one session go to the hub one after another, as they were written: the page sends each by a
/// request of its own, and one held by a server that went silent would come after those written later (the outbox sends it
/// again). Each waits for the answer to the one before it; messages to other sessions wait for nobody. The same as Android's.
public final class InLine {
    private let lock = NSCondition()
    private var lines: [String: (next: Int, turn: Int)] = [:]

    public init() {}

    /// `work` in its turn; nil — in no line, at once.
    public func after<T>(_ line: String?, _ work: () throws -> T) rethrows -> T {
        guard let line else { return try work() }
        lock.lock()
        let mine = lines[line, default: (0, 0)].next
        lines[line, default: (0, 0)].next = mine + 1
        while lines[line]!.turn != mine { lock.wait() }
        lock.unlock()
        defer {
            lock.lock()
            lines[line]!.turn += 1
            if lines[line]!.turn == lines[line]!.next { lines[line] = nil }
            lock.broadcast()
            lock.unlock()
        }
        return try work()
    }
}
