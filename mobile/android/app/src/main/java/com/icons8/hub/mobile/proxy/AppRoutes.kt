package com.icons8.hub.mobile.proxy

import java.net.URLDecoder
import org.json.JSONArray
import org.json.JSONObject

/**
 * The paths the window's proxy answers itself, never the hub (spec d3626933 §2.1): /__app/… on the page's own origin,
 * behind the same launch secret as every request of the window. What it answers is decided here, apart from moving the
 * bytes (the proxy calls answer() for a target under PREFIX and writes what it gets):
 *
 *   GET    /__app/kv?keys=a,b,feeds.*   200 {"values": {name: text}} — the kept ones of these (a missing one is absent)
 *   PUT    /__app/kv/<name>             204 once on the disk; 400 a bad name, 413 {"error": "too_big" | "full"}
 *   DELETE /__app/kv/<name>             204
 *   GET    /__app/outbox                200 {"entries": [{id, at, target, state, status, body, answer}]} (Outbox)
 *   POST   /__app/outbox/<id>/again     200 {"entry": …} — sent again (a refused, stale or paused one)
 *   DELETE /__app/outbox/<id>           204 — the page has its outcome, or the person took the words back
 *
 * A change (anything but GET) without the X-Hub header: 403, as the hub answers.
 * No store (a window whose hub keeps nothing, the Files port): 404, as a hub without these paths would say. The same
 * as iOS's AppRoutes; the cases both check are mobile/test/app-routes.json and outbox.json.
 */
object AppRoutes {
    const val PREFIX = "/__app/"
    /** The names one GET may ask for. */
    const val MOST_NAMES = 200
    /** The page's number of a change (appdata.js): the older of two writes of a name never lands over the newer. */
    const val ORDER = "X-Hub-Order"
    /** The number of the message written before this one to the same session, while it has no answer (api.js). */
    const val AFTER = "X-Hub-After"

    /** A request's order (its X-Hub-Order or X-Hub-After), 0 when it has none or it is not a number. */
    fun order(header: String?): Long = header?.trim()?.toLongOrNull()?.takeIf { it > 0 } ?: 0L

    class Answer(val status: Int, val body: ByteArray = ByteArray(0), val headers: List<Pair<String, String>> = emptyList()) {
        val type get() = if (body.isEmpty()) null else "application/json"
    }

    fun mine(target: String) = target.startsWith(PREFIX)

    /** What the page gets for a send the outbox keeps while the hub did not answer it: "on the phone, it goes when it
     *  can" — the status of "no answer" (the page's own retry rules stay right), marked so the page can tell. */
    fun kept(e: Outbox.Entry) = Answer(503, JSONObject().put("error", "kept").put("id", e.id).toString().toByteArray(),
        listOf(Outbox.KEPT_HEADER to "kept"))

    /** `marked`: the request carries X-Hub, as the hub wants of every change (a form or a link of another origin cannot
     *  set it): a change without it is refused, 403. `order` — X-Hub-Order of a change of /__app/kv (DataStore.put),
     *  0 when there is none. */
    fun answer(store: DataStore?, outbox: Outbox?, method: String, target: String, body: ByteArray?, marked: Boolean,
               order: Long = 0): Answer {
        val path = target.substringBefore('?')
        if (method != "GET" && !marked) return error(403, "x_hub")
        if (path == "/__app/kv" || path.startsWith("/__app/kv/")) return store?.let { kv(it, method, path, target, body, order) } ?: error(404, "not_found")
        if (path == "/__app/outbox" || path.startsWith("/__app/outbox/")) return outbox?.let { outbox(it, method, path) } ?: error(404, "not_found")
        return error(404, "not_found")
    }

    private fun kv(store: DataStore, method: String, path: String, target: String, body: ByteArray?, order: Long): Answer {
        if (path == "/__app/kv") {
            if (method != "GET") return error(405, "method")
            val q = target.substringAfter('?', "").split('&').map { it.split('=', limit = 2) }
                .firstOrNull { it[0] == "keys" }?.getOrNull(1) ?: ""
            val names = decode(q).split(',').filter { it.isNotEmpty() }
            if (names.size > MOST_NAMES || names.any { !pageName(it.removeSuffix(".*")) }) return error(400, "bad_name")
            val values = JSONObject()
            for ((k, v) in store.get(names)) values.put(k, String(v, Charsets.UTF_8))
            return Answer(200, JSONObject().put("values", values).toString().toByteArray())
        }
        val name = decode(path.removePrefix("/__app/kv/"))
        if (method in setOf("PUT", "DELETE") && !pageName(name)) return error(400, "bad_name")
        return try {
            when (method) {
                "PUT" -> { store.put(name, body ?: ByteArray(0), order); Answer(204) }
                "DELETE" -> { store.delete(name, order); Answer(204) }
                else -> error(405, "method")
            }
        } catch (e: DataStore.BadName) {
            error(400, "bad_name")
        } catch (e: DataStore.TooBig) {
            error(413, "too_big")
        } catch (e: DataStore.Full) {
            error(413, "full")
        } catch (e: java.io.IOException) {
            error(507, "disk")
        }
    }

    private fun outbox(o: Outbox, method: String, path: String): Answer {
        if (path == "/__app/outbox") {
            if (method != "GET") return error(405, "method")
            return Answer(200, JSONObject().put("entries", JSONArray(o.list().map(::json))).toString().toByteArray())
        }
        val rest = decode(path.removePrefix("/__app/outbox/"))
        val again = rest.endsWith("/again")
        val id = rest.removeSuffix("/again")
        if (!Outbox.NAME.matches(id)) return error(400, "bad_name")
        return when {
            again && method == "POST" -> o.again(id)?.let { Answer(200, JSONObject().put("entry", json(it)).toString().toByteArray()) }
                ?: if (o.get(id) == null) error(404, "not_found") else error(507, "disk")
            !again && method == "DELETE" -> if (o.drop(id)) Answer(204) else error(507, "disk")
            else -> error(405, "method")
        }
    }

    private fun json(e: Outbox.Entry) = JSONObject().put("id", e.id).put("at", e.at).put("target", e.target)
        .put("state", e.state).put("status", e.status).put("body", String(e.body, Charsets.UTF_8))
        .put("answer", String(e.answer, Charsets.UTF_8))

    /** A name the page may keep under: the store's, but none of the outbox's (outbox.<id>: the app's own, written only
     *  by the outbox — a page's value there would be sent to the hub as the owner's words). */
    private fun pageName(name: String) = DataStore.NAME.matches(name) && name != Outbox.PREFIX &&
        !name.startsWith(Outbox.PREFIX + ".")

    /** The words of a status the proxy answers itself. */
    fun reason(status: Int) = when (status) {
        200 -> "OK"
        204 -> "No Content"
        400 -> "Bad Request"
        403 -> "Forbidden"
        404 -> "Not Found"
        405 -> "Method Not Allowed"
        413 -> "Payload Too Large"
        503 -> "Service Unavailable"
        507 -> "Insufficient Storage"
        else -> "Error"
    }

    private fun decode(s: String) = try { URLDecoder.decode(s, "UTF-8") } catch (e: Exception) { "\u0000" }

    private fun error(status: Int, code: String) = Answer(status, JSONObject().put("error", code).toString().toByteArray())
}
