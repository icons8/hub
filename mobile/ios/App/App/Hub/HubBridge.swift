import Capacitor
import UIKit

/// The shell's bridge with the app's own plugins: the hub's window (HubView) and pairing (HubPair). They live in the
/// app target, so they are registered here rather than found as packages.
final class HubBridgeController: CAPBridgeViewController {
    override func capacitorDidLoad() {
        bridge?.registerPluginInstance(HubViewPlugin())
        bridge?.registerPluginInstance(PairPlugin())
        // the launch screen's colour (Assets: the shell's iOS background, #f1f1f3 and #121214 at night) is the shell's own background: the same under the web
        // view until the shell paints, so the hand-over from the splash has no jump
        if let background = UIColor(named: "LaunchBackground") {
            view.backgroundColor = background
            webView?.backgroundColor = background
            webView?.scrollView.backgroundColor = background
        }
    }
}

/// A link of the app (icons8-hub://…) handed to the shell the way the system hands it: the App plugin's appUrlOpen.
enum HubLinks {
    static func open(_ url: URL) {
        SceneDelegateProxy.shared.handle(openURL: url)
    }
}
