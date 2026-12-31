package com.icons8.hub.mobile.channel

import java.io.IOException
import java.io.InterruptedIOException
import java.net.Socket
import java.net.SocketTimeoutException
import okhttp3.Interceptor
import okhttp3.Request
import okhttp3.Response

/** The hub may have done what was asked, and its answer never came: nothing asks again by itself. */
class AnswerLost(cause: IOException?) : IOException("the answer was lost", cause)

/**
 * What stands between an open connection and a request's first byte. OkHttp tries a request again on another connection
 * when the one it was written to breaks, a change too; a request that changes something is written once — but for the
 * owner's words with their own number (X-Hub-Client-Id), whose repeat the hub takes as the same. And where a request has
 * two connections to go by (ServerPaths), only the one that opened first writes it (`claim`).
 *
 * A kept connection the hub closed meanwhile (its page server started anew) takes the bytes and never answers: before a
 * change it is looked at, and a closed one is passed by — nothing was written, so the change goes by another.
 */
class Once(val repeat: Boolean, private val claim: () -> Boolean = { true }) {
    @Volatile var written = false
        private set

    private class Closed : IOException("the kept connection is closed")

    private fun enter(s: Socket) {
        if (written && !repeat) throw AnswerLost(null)
        if (!repeat && ended(s)) throw Closed()
        if (!claim()) throw IOException("another connection has it")
        written = true
    }

    companion object {
        /** More closed connections than OkHttp keeps for one hub are not passed by. */
        private const val KEPT = 6

        fun repeatable(r: Request) = reads(r) || r.header("X-Hub-Client-Id") != null
        fun reads(r: Request) = r.method == "GET" || r.method == "HEAD"

        /** Whether the other end closed this connection. Between requests the hub sends nothing: a read that waits is an
         *  open one (OkHttp's own look at a connection, which it takes only after 10 s of rest). */
        private fun ended(s: Socket): Boolean = try {
            val was = s.soTimeout
            try {
                s.soTimeout = 1
                s.getInputStream().read()
                true
            } catch (e: SocketTimeoutException) {
                false
            } finally {
                s.soTimeout = was
            }
        } catch (e: IOException) {
            true
        }

        /** Around the whole call: a request with no Once gets its own; a failure after it was written says so whatever broke
         *  last (a connection refused at the second try is not "never sent"). */
        val call = Interceptor { chain ->
            val r = chain.request()
            val once = r.tag(Once::class.java) ?: Once(repeatable(r))
            val asked = if (r.tag(Once::class.java) != null) r else r.newBuilder().tag(Once::class.java, once).build()
            try {
                proceed(chain, asked)
            } catch (e: IOException) {
                throw if (once.written && !once.repeat && e !is AnswerLost) AnswerLost(e) else e
            }
        }

        private fun proceed(chain: Interceptor.Chain, r: Request): Response = try {
            passed(chain, r)
        } catch (e: InterruptedException) {
            // the window closed while OkHttp waited for a connection to open: it lets that out as it is, and a thread that
            // waits only for an IOException would end the app
            Thread.currentThread().interrupt()
            throw InterruptedIOException("closed")
        }

        private fun passed(chain: Interceptor.Chain, r: Request): Response {
            repeat(KEPT) {
                try { return chain.proceed(r) } catch (e: Closed) { /* the next one, a new one in the end */ }
            }
            return chain.proceed(r)
        }

        /** On the open connection, right before the request goes. */
        val connection = Interceptor { chain ->
            chain.request().tag(Once::class.java)?.enter(chain.connection()!!.socket())
            chain.proceed(chain.request())
        }
    }
}
