package com.icons8.hub.mobile.hubview

import org.json.JSONObject

/**
 * A text the window writes into a script for the page (the hub's name, the origin of its Files): one JavaScript string
 * literal, JSON-encoded — a quote, a backslash, a line break or U+2028 in a hub's name cannot end the literal and break the
 * script. Pure, so the JVM tests check it without a WebView.
 */
object PageScript {
    fun string(s: String): String = JSONObject.quote(s)
}
