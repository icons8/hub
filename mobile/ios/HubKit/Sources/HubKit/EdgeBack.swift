import Foundation

/// The window's edge swipe and the page's own "back" motion (modules/web/static/js/swipeback.js). A page of this hub's
/// version moves the screen with the finger itself and says so when the app asks: then the app leaves the swipe to it.
/// An earlier hub's page (no answer) or a screen of it with nothing to go back to (the list, a sign-in): the app's own
/// back, as it was — the window closes when the page has nowhere to go back to, else the page goes back one step.
public enum EdgeBack {
    /// What the app asks the page about its back at large (is there one from where the page stands): true only from a page
    /// that moves the screen itself.
    public static let ask = "window.__hubBack ? window.__hubBack.usable() === true : false"

    /// What the page answers about a swipe that began at a point: its own strip stands there, it has a back but not from there
    /// (the header, the field, the page not drawn yet after a change of the address), or it has none.
    public enum Page: Int {
        case absent = 0, back = 1, strip = 2

        /// The page's answer as the web view gives it (a number); anything else (no hook, an error) is no back.
        public init(_ answer: Any?) {
            self = (answer as? NSNumber).flatMap { Page(rawValue: $0.intValue) } ?? .absent
        }
    }

    /// What the app asks the page when an edge swipe begins at a point (CSS pixels of the page, where the finger first
    /// touched): a `Page` as a number.
    public static func ask(x: Double, y: Double) -> String {
        let at = "\(Int(x.rounded())), \(Int(y.rounded()))"
        return "window.__hubBack ? (window.__hubBack.usable(\(at)) === true ? 2 : window.__hubBack.usable() === true ? 1 : 0) : 0"
    }

    /// The page's own back as the "‹" button does it: the screen goes by itself (a swipe that began where the page has no strip).
    public static let pageBack = "window.__hubBack ? window.__hubBack.back() === true : false"

    public enum Act: Equatable {
        case nothing, close, goBack, pageBack
    }

    /// What the swipe does when it ends. `page` — the page's answer (nil: not answered yet). A page that has a back never
    /// lets the swipe leave the window or pull the history: where its strip is not it goes back by itself. A swipe the
    /// page's strip leads is the page's whole business, even if the window has left `ready` before the finger came up
    /// (a reload, a reconnect): the page moved the screen itself and the window is not closed under it.
    public static func act(page: Page?, ready: Bool, canGoBack: Bool) -> Act {
        if page == .strip { return .nothing }
        if !ready { return .close }
        switch page {
        case .back?: return .pageBack
        default: return canGoBack ? .goBack : .close
        }
    }

    /// What the app does after it ran the page's own back (`pageBack`) and the page answered: the page took it (true), nothing
    /// more; the page could not (false: a window of its own is open over it), the app's own back as for a page with none. No
    /// answer (nil, or anything but a Bool: the page was reloaded or went away between the finger and the answer) is not a
    /// "could not": the window is not closed and the history is not pulled under a page that did not say.
    public static func afterPageBack(_ answer: Any?, canGoBack: Bool) -> Act {
        guard let took = answer as? Bool else { return .nothing }
        if took { return .nothing }
        return canGoBack ? .goBack : .close
    }
}
