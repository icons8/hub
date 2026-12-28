import Foundation

/// Which asks of the page's kept files (PageStore) are answered from the phone: the first one of each in a start of the page.
/// Of the strings also the one after it, when the start's document came from the phone: that document has the browser load them
/// ahead, WebKit does not count this for the page's own ask, and the page draws nothing without them — a hub that is out would
/// hold the hub as last seen behind its answer. A document of the hub's own goes with the hub's own strings.
public struct FirstAsks {
    private var asked = Set<String>()
    private var stringsAgain = false
    private var hubOnly = false

    public init() {}

    /// An ask of a kept file: whether the phone may answer it.
    public mutating func take(_ name: String) -> Bool {
        let first = asked.insert(name).inserted
        if name == "doc" { stringsAgain = false }   // a new start: whose document it is, `given` tells
        guard name == "i18n", !first, stringsAgain else { return first }
        stringsAgain = false
        return true
    }

    /// The phone's copy goes to the page.
    public mutating func given(_ name: String) {
        if name == "doc" { stringsAgain = true }
    }

    /// From now on the hub answers all of them.
    public mutating func fromHub() {
        asked.formUnion(PageStore.names)
        stringsAgain = false
        hubOnly = true
    }

    /// The page starts anew from the phone, as at the open.
    public mutating func anew() {
        if !hubOnly { asked = [] }
    }
}

/// The hub asked about a copy the phone gave already: whoever needs that copy once more waits for its word — new strings (another
/// language of the hub, an update) are in the store by then — but no longer than `limit` from the asking: a silent hub holds nobody.
public final class HubsWord {
    private let lock = NSCondition()
    private let end: Date
    private var came = false

    public init(limit: TimeInterval) { end = Date().addingTimeInterval(limit) }

    /// The hub answered, or it is out.
    public func done() {
        lock.lock()
        came = true
        lock.broadcast()
        lock.unlock()
    }

    public func wait() {
        lock.lock()
        while !came, lock.wait(until: end) {}
        lock.unlock()
    }
}
