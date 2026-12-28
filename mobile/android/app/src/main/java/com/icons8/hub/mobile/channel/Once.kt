package com.icons8.hub.mobile.channel

import java.io.IOException
import okhttp3.Interceptor
import okhttp3.Request

/** The hub may have done what was asked, and its answer never came: nothing asks again by itself. */
class AnswerLost(cause: IOException?) : IOException("the answer was lost", cause)

/**
 * What stands between an open connection and a request's first byte. OkHttp tries a request again on another connection
 * when the one it was written to breaks, a change too; a request that changes something is written once — but for the
 * owner's words with their own number (X-Hub-Client-Id), whose repeat the hub takes as the same. And where a request has
 * two connections to go by (ServerPaths), only the one that opened first writes it (`claim`).
 */
class Once(val repeat: Boolean, private val claim: () -> Boolean = { true }) {
    @Volatile var written = false
        private set

    private fun enter() {
        if (written && !repeat) throw AnswerLost(null)
        if (!claim()) throw IOException("another connection has it")
        written = true
    }

    companion object {
        fun repeatable(r: Request) = reads(r) || r.header("X-Hub-Client-Id") != null
        fun reads(r: Request) = r.method == "GET" || r.method == "HEAD"

        /** Around the whole call: a request with no Once gets its own; a failure after it was written says so whatever broke
         *  last (a connection refused at the second try is not "never sent"). */
        val call = Interceptor { chain ->
            val r = chain.request()
            val once = r.tag(Once::class.java) ?: Once(repeatable(r))
            try {
                chain.proceed(if (r.tag(Once::class.java) != null) r else r.newBuilder().tag(Once::class.java, once).build())
            } catch (e: IOException) {
                throw if (once.written && !once.repeat && e !is AnswerLost) AnswerLost(e) else e
            }
        }

        /** On the open connection, right before the request goes. */
        val connection = Interceptor { chain ->
            chain.request().tag(Once::class.java)?.enter()
            chain.proceed(chain.request())
        }
    }
}
