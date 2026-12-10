package com.icons8.hub.mobile.hubview

/**
 * What a document of the hub's own origin, finished loading, tells the window. The probe's answer is
 * "<style sheets>,<html.app-switch>,<meta hub-app-switcher>" (the script in HubWindow.onPageFinished). Pure, so the JVM
 * tests check it without a WebView.
 */
object PageProbe {
    /**
     * stripGone: whether the strip with the hub's name goes (null: not the hub's page yet — no styles, an error page — the
     * strip stays as it is). It is decided for every such document, the loading screen gone or not: a hub behind a sign-in
     * on another origin is shown (ready) before its own page arrives, and its page decides the strip then.
     * waits: whether the loading screen moves on to waiting for the hub's first state (only while it still loads).
     */
    data class Steps(val stripGone: Boolean?, val waits: Boolean)

    fun steps(answer: String?, loading: Boolean, hubs: Int, listener: Boolean, documentStart: Boolean): Steps {
        val seen = answer?.trim('"')?.split(',') ?: emptyList()
        if ((seen.getOrNull(0)?.toIntOrNull() ?: 0) <= 0) return Steps(null, false)
        val pageHasHubs = seen.getOrNull(1) == "true"
        // the page's switcher needs both: the message listener (its channel to the app) and the document-start script that
        // gives it the hub's name before it runs (androidx.webkit DOCUMENT_START_SCRIPT); a WebView without either keeps
        // the strip, else the strip would go with no switcher in its place. Then only "Hubs" counts
        val pageSwitches = seen.getOrNull(2) == "page" && listener && documentStart
        return Steps(pageSwitches || (pageHasHubs && hubs <= 1), loading)
    }
}
