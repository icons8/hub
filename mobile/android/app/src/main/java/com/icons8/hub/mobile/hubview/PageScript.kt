package com.icons8.hub.mobile.hubview

import org.json.JSONObject

/**
 * A text the window writes into a script for the page (the hub's name, the origin of its Files): one JavaScript string
 * literal, JSON-encoded — a quote, a backslash, a line break or U+2028 in a hub's name cannot end the literal and break the
 * script. Pure, so the JVM tests check it without a WebView.
 */
object PageScript {
    fun string(s: String): String = JSONObject.quote(s)

    /**
     * The script that tells the page the name this phone gave the hub and the number of its hubs (__hubAppName,
     * __hubAppHubs): the page draws its own switcher only for two hubs or more.
     */
    fun app(name: String, hubs: Int): String =
        "Object.defineProperty(window,'__hubAppName',{value:${string(name)},writable:false});" +
            "Object.defineProperty(window,'__hubAppHubs',{value:${maxOf(0, hubs)},writable:false});"
}
