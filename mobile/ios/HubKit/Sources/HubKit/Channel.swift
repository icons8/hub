import Foundation

/// A paired hub as the channel knows it (§3): its route and the service's shard address `s`, the pin `k` of its key,
/// and — only in a debug build — a loopback port to dial instead of the DNS address (a local stand).
public struct Channel: Equatable {
    public let route: String
    public let s: String
    public let pin: String
    public let dialPort: Int?

    public struct Bad: Error { public let field: String }

    public init(route: String, s: String, pin: String, dialPort: Int? = nil) throws {
        guard LinkPolicy.matches(route, "^[a-z2-7]{26}$") else { throw Bad(field: "route") }
        guard LinkPolicy.matches(s, "^[a-z0-9.-]{1,200}$"), !s.hasPrefix("."), !s.hasSuffix(".") else {
            throw Bad(field: "s")
        }
        guard LinkPolicy.matches(pin, "^[A-Za-z0-9_-]{43}$") else { throw Bad(field: "pin") }
        if let p = dialPort, !(1...65535).contains(p) { throw Bad(field: "dial") }
        self.route = route
        self.s = s
        self.pin = pin
        self.dialPort = dialPort
    }

    public var webHost: String { "\(route).\(s)" }
    public var filesHost: String { "\(route)-f.\(s)" }
    /// The name a server routes the hub by (SNI); the hub's own names above stay whichever server carries them.
    public func name(files: Bool, on server: String) -> String { "\(route)\(files ? "-f" : "").\(server)" }
    var portSuffix: String { dialPort.map { ":\($0)" } ?? "" }
    public var webBase: String { "https://\(webHost)\(portSuffix)" }
    public var filesBase: String { "https://\(filesHost)\(portSuffix)" }
}
