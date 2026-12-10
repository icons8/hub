package com.icons8.hub.mobile.hubview

import java.util.Locale

/**
 * The system's back gesture (the predictive back of Android 14 and later) and the hub's page: the page moves the screen
 * away itself (modules/web/static/js/swipeback.js, window.__hubBack), this tells it how far the finger has gone. Only
 * calls go to the page and only a yes or no comes back — no interface of the app is given to it.
 *
 * A page that cannot go back from where it is (the list, a sign-in, an earlier hub's page that has no hook) answers no
 * to every call, and the commit falls to [commit]'s `rest`: the app's own back, as it was.
 */
class PageBack(private val run: (script: String, answer: (String?) -> Unit) -> Unit) {
    private var driving = false   // a gesture the page was told about is on
    private var at = 0f

    /** The gesture began at an edge: [side] 1 the left, -1 the right. */
    fun start(side: Int) {
        driving = true
        at = 0f
        run(started(side)) {}
    }

    /** The finger moved: [p] 0..1 of the way. */
    fun progress(p: Float) {
        if (!driving) return
        at = p.coerceIn(0f, 1f)
        run(pulled(at)) {}
    }

    /** The system goes back (the finger let go past its threshold, or a button): [rest] runs when the page did not take it. */
    fun commit(rest: () -> Unit) {
        val script = if (driving) ended(true, at) else back()
        driving = false
        run(script) { if (!took(it)) rest() }
    }

    /** The finger let go short of the threshold, or the gesture was cancelled: the screen comes back. */
    fun cancel() {
        if (!driving) return
        driving = false
        run(ended(false, at)) {}
    }

    companion object {
        private fun num(p: Float) = String.format(Locale.ROOT, "%.3f", p.coerceIn(0f, 1f))
        private fun call(call: String) = "(window.__hubBack?window.__hubBack.$call:false)"

        fun started(side: Int) = call("started(${if (side < 0) -1 else 1})")
        fun pulled(p: Float) = call("pulled(${num(p)})")
        fun ended(go: Boolean, p: Float) = call("ended($go,${num(p)})")
        fun back() = call("back()")

        /** What evaluateJavascript gives back for a `true`. */
        fun took(answer: String?) = answer == "true"
    }
}
