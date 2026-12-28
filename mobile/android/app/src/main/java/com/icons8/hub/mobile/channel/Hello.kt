package com.icons8.hub.mobile.channel

import java.io.IOException
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject

/**
 * The hub's hello over the channel, before its page loads (§3.5): the same contract v1 the Mac app reads, without the
 * proof (the pin stands for it). A hub without it is older than the app needs; an app below the hub's mobile_min is
 * told to update, and its window still opens.
 */
object Hello {
    sealed class Answer {
        /** `direct` — the hub's direct port at home (hub spec d3212826 §3.1), null on a hub without it; `servers` — its
         *  servers, the chosen one first (hub spec d4690251 §2, Servers.pair), null on a hub of one */
        data class Ok(val name: String, val version: String, val updateApp: Boolean, val direct: Direct? = null,
                      val servers: List<String>? = null) : Answer()
        object HubTooOld : Answer()
        object Revoked : Answer()
        /** The hub's page has a password and this phone is not signed in (401 {code: "signin"}): the window shows the
         *  hub's own sign-in form — its page "/" — and hello is asked again once it is passed */
        object SignIn : Answer()
    }

    /** A hello nobody answers ends, in s: the window says the hub is out of reach by then (HubViewPlugin.HELLO_FOR). With no
     *  end of its own each hello to a silent hub would hold its thread and its connection. */
    const val MOST = 30L

    fun ask(client: OkHttpClient, base: String, appVersion: String): Answer =ask({ client.newCall(it).execute() }, base, appVersion)

    /** `call` carries the request — the window's HubPaths: at home without the internet hello comes by the direct way */
    fun ask(call: (Request) -> okhttp3.Response, base: String, appVersion: String): Answer {
        val r = call(Request.Builder().url("$base/api/app/hello").header("X-Hub", "1")
            .tag(Silence::class.java, Silence(MOST)).build())
        r.use {
            val text = it.body.string()
            if (it.code == 403 && text.contains("\"device_revoked\"")) return Answer.Revoked
            if (it.code == 404) return Answer.HubTooOld
            if (it.code == 401 && signin(text)) return Answer.SignIn
            if (it.code != 200) throw IOException("hello: ${it.code}")
            val j = try { JSONObject(text) } catch (e: Exception) { return Answer.HubTooOld }
            if (j.optInt("v") != 1) return Answer.HubTooOld
            val min = j.optString("mobile_min").takeIf { j.has("mobile_min") && !j.isNull("mobile_min") }
            return Answer.Ok(j.optString("name"), j.optString("version"), min != null && older(appVersion, min),
                Direct.parse(j.optJSONObject("direct")), Servers.names(j))
        }
    }

    /** A hub shown again asks its hello until it is answered: the system gives an app back from the background its network a
     *  moment later, and the phone may still be looking for one. The waits between the asks, ms. */
    val AGAIN = longArrayOf(1_000, 3_000, 8_000)

    /** `ask` until it says the hub answered, once and after each of `waits`, while `still` (the hub is on the screen). */
    fun again(waits: LongArray, still: () -> Boolean, sleep: (Long) -> Unit = Thread::sleep, ask: () -> Boolean): Boolean {
        if (ask()) return true
        for (w in waits) {
            sleep(w)
            if (!still()) return false
            if (ask()) return true
        }
        return false
    }

    /** The hub's refusal for its page's password (core/pagepass.py): {"error": …, "code": "signin"}. */
    fun signin(text: String): Boolean = try {
        JSONObject(text).optString("code") == "signin"
    } catch (e: Exception) {
        false
    }

    /** "0.1.0" < "0.2" by numbers; anything not a number counts as 0. */
    fun older(a: String, b: String): Boolean {
        val x = a.split('.').map { it.toIntOrNull() ?: 0 }
        val y = b.split('.').map { it.toIntOrNull() ?: 0 }
        for (i in 0 until maxOf(x.size, y.size)) {
            val p = x.getOrElse(i) { 0 }
            val q = y.getOrElse(i) { 0 }
            if (p != q) return p < q
        }
        return false
    }
}
