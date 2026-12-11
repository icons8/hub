import Foundation

/// The colour the shell gave a hub (shell/hubcolor.mjs: the shell gives them out and keeps them, the window only draws what it is given), as it arrives from the shell: "#rrggbb", nothing else.
/// Anything else — no colour: the window draws no dot, as an earlier shell would.
public struct HubColor: Equatable {
    public let red: UInt8, green: UInt8, blue: UInt8

    public init?(_ text: String?) {
        guard let t = text, t.utf8.count == 7, t.hasPrefix("#"), let n = UInt32(t.dropFirst(), radix: 16),
              t.dropFirst().allSatisfy({ $0.isASCII && $0.isHexDigit }) else { return nil }
        red = UInt8(n >> 16 & 0xff); green = UInt8(n >> 8 & 0xff); blue = UInt8(n & 0xff)
    }

    /// The colour as the page takes it (window.__hubAppColor): lower case, "#rrggbb".
    public var hex: String { String(format: "#%02x%02x%02x", red, green, blue) }
}
