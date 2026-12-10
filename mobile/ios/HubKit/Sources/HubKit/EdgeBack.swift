import Foundation

/// The window's edge swipe and the page's own "back" motion (modules/web/static/js/swipeback.js). A page of this hub's
/// version moves the screen with the finger itself and says so when the app asks: then the app leaves the swipe to it.
/// An earlier hub's page (no answer) or a screen of it with nothing to go back to (the list, a sign-in): the app's own
/// back, as it was — the window closes when the page has nowhere to go back to, else the page goes back one step.
public enum EdgeBack {
    /// What the app asks the page about its back at large (is there one from where the page stands): true only from a page
    /// that moves the screen itself.
    public static let ask = "window.__hubBack ? window.__hubBack.usable() === true : false"

    /// What the app asks the page when an edge swipe begins at a point (CSS pixels of the page, where the finger first
    /// touched): true only where the page has its own strip for the swipe. The header, the field, the other edge of a
    /// right-to-left page have none: the app's own back works there.
    public static func ask(x: Double, y: Double) -> String {
        "window.__hubBack ? window.__hubBack.usable(\(Int(x.rounded())), \(Int(y.rounded()))) === true : false"
    }

    public enum Act: Equatable {
        case nothing, close, goBack
    }

    /// What the swipe does when it ends. `pageTakes` — the page's answer (nil: not answered yet).
    public static func act(pageTakes: Bool?, ready: Bool, canGoBack: Bool) -> Act {
        if pageTakes == true { return .nothing }
        return !ready || !canGoBack ? .close : .goBack
    }
}
