package com.icons8.hub.mobile.channel

import android.content.Context
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/**
 * The servers one hub is reached by (hub spec d4690251 §2): `main` is the one of its QR and never changes; the hub may
 * name a second one, nearer to its owner, and which of the two goes first. The hub is at both all the time, with the
 * same key, so a server is only an address: the names, the cookies and what is kept go by `main` whichever is used.
 */
object Servers {
    private val LABEL = Regex("^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")

    /** A server the app may take for a hub paired at `main`: `main` itself or another one of the same domain — one label
     *  and everything after main's first dot, at least two labels of it. */
    fun near(main: String, name: String): Boolean {
        if (name == main) return true
        val domain = main.substringAfter('.', "")
        return domain.contains('.') && name.endsWith(".$domain") && LABEL.matches(name.removeSuffix(".$domain"))
    }

    /** The two servers in the hub's order: the one it chose, then the other to fall back on (main, when it is not the one
     *  chosen). Null — hello names no choice: main alone. */
    fun pair(main: String, names: List<String>?): List<String>? {
        val ok = (names ?: return null).filter { near(main, it) }.distinct()
        if (ok.size < 2) return null
        return listOf(ok[0], if (ok[0] != main) main else ok[1])
    }

    /** hello's `servers`, null when there is none or it is not a list of names. */
    fun names(j: JSONObject): List<String>? =
        j.optJSONArray("servers")?.let { a -> (0 until minOf(a.length(), 8)).mapNotNull { a.opt(it) as? String } }

    /** What is remembered between the app's runs: the pair, and which of the two the page and Files were found to go by. */
    data class Kept(val main: String, val pair: List<String>, val web: String, val files: String) {
        fun write(): String = JSONObject().put("main", main).put("servers", JSONArray(pair)).put("web", web)
            .put("files", files).toString()

        companion object {
            /** Null — nothing remembered, or of another pairing (its main is not this one). */
            fun read(main: String, text: String?): Kept? {
                val j = try { JSONObject(text ?: return null) } catch (e: JSONException) { return null }
                if (j.optString("main") != main) return null
                val two = pair(main, names(j)) ?: return null
                fun at(key: String) = j.optString(key).takeIf { it in two } ?: main
                return Kept(main, two, at("web"), at("files"))
            }
        }
    }

    // a file of its own: the shell's list of hubs (hubs.v1) is written over whole by an earlier build
    private fun prefs(context: Context) = context.getSharedPreferences("hub-servers", Context.MODE_PRIVATE)

    fun kept(context: Context, channel: Channel): Kept? = Kept.read(channel.s, prefs(context).getString(channel.route, null))

    /** null — forgotten (the hub named no choice, or it is unpaired) */
    fun keep(context: Context, route: String, kept: Kept?) =
        prefs(context).edit().apply { if (kept == null) remove(route) else putString(route, kept.write()) }.apply()

    /** Every wait of the two servers (spec §2), in ms. But for `opening` none of them ends a request by itself: it starts a
     *  look at the other server, and only an answer there ends anything. */
    class Limits(
        /** a connection, TLS and all, not open: another one is opened beside, by the second server */
        val open: Long = 5_000,
        /** neither of the two open, counted from the first one's start: the request ends, never sent */
        val opening: Long = 20_000,
        /** a hello with no answer: the same one by the second server */
        val hello: Long = 5_000,
        /** any other request with no answer: a hello by both; asked again every so often while it waits */
        val first: Long = 10_000,
        /** an answer that stopped halfway: a hello by the second server */
        val rest: Long = 10_000,
        /** the same for a module's answer (AnswerWatch.quiet): the hub itself waits for its module this long, a little over */
        val module: Long = 65_000,
        /** the first server's connection broke before an answer, and the second one took the read and says nothing: it ends */
        val alone: Long = 60_000,
        /** the first server's hello has this long once the second answered its own (a slow hub is slow by both) */
        val grace: Long = 5_000,
        /** a hello that decides something ends by then */
        val check: Long = 20_000,
        /** how often a wait is looked at; a look counts for at most STEP, however long the app was frozen */
        val tick: Long = 500,
    ) {
        /** the time a look adds to a wait */
        fun step(since: Long): Long = since.coerceIn(0, STEP)

        companion object {
            const val STEP = 1_000L
        }
    }
}
