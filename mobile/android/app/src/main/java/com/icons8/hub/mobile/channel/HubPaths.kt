package com.icons8.hub.mobile.channel

import java.io.IOException
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.SocketTimeoutException
import java.util.concurrent.TimeUnit
import javax.net.SocketFactory
import javax.net.ssl.KeyManager
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLHandshakeException
import javax.net.ssl.SSLPeerUnverifiedException
import okhttp3.ConnectionSpec
import okhttp3.Cookie
import okhttp3.CookieJar
import okhttp3.HttpUrl
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.Response
import okhttp3.TlsVersion

/**
 * One hub's two ways for the proxy (hub spec d3212826 §5): through the service, as always (by the server of its QR or the
 * nearer one the hub chose: ServerPaths), and at home straight to the hub's direct port. Each request of the WebView goes by its destination's [PathState]; the TLS is the same on
 * both — the hub's key pinned, the device's certificate — and so are the Host and the cookies, so the page and Files
 * never tell the ways apart.
 *
 * The direct way: the URL names the address itself (an IP: no SNI leaves the phone — a stranger holding the same
 * address on another network learns nothing of the hub), the Host header names the hub, the cookies live in the
 * hub's jar under its name; the socket comes from [network] (Wi-Fi or cable, never a VPN or cellular); 1.5 s to
 * connect. A direct connection that answers with another key is someone else's address — not "the hub's key changed":
 * that way is simply not taken, and nothing is said.
 */
class HubPaths(
    private val channel: Channel,
    private val relay: OkHttpClient,
    private val keys: KeyManager?,
    private val cookies: CookieJar,
    /** the socket factory of a Wi-Fi or cable network without VPN, when the local network may be used now; null — not */
    private val network: () -> SocketFactory?,
    /** tests: the direct way's client without TLS (the unit tests' hub speaks plain HTTP); null — the pinned one */
    private val plain: OkHttpClient? = null,
    /** the way through the service: the hub's servers (ServerPaths); null — the one of its QR alone */
    private val servers: ServerPaths? = null,
    /** a destination's way changed (the proxy tells the window: the label, the page's stream moved) */
    private val changed: (files: Boolean, way: PathState.Way) -> Unit = { _, _ -> },
) {
    @Volatile var direct: Direct? = null
        private set
    val web = PathState()
    val files = PathState()
    @Volatile private var client: Pair<SocketFactory, OkHttpClient>? = null
    @Volatile private var addr: String? = null      // the address a probe reached
    private var epoch = 0                            // moved by reset(): a probe of an earlier network names no address
    private val lock = Any()

    private fun state(files: Boolean) = if (files) this.files else web

    private fun epochNow() = synchronized(lock) { epoch }

    /** a probe begun at `e` reached the hub at `a`: the address of the network it began on, or none */
    private fun found(e: Int, a: String) = synchronized(lock) { if (e == epoch) addr = a }

    val webBase get() = channel.webBase

    /** What a hello of the hub said of its ways: its servers, its direct port at home. */
    fun heard(hello: Hello.Answer.Ok) {
        servers?.learned(hello.servers)
        learned(hello.direct)
    }

    /** hello named the direct port (or none): a different one — both destinations start over */
    fun learned(d: Direct?) {
        if (d == direct) return
        direct = d
        restart()
    }

    /** a new network, back from the background, the local network just allowed: both destinations start over */
    fun reset() {
        servers?.reset()
        restart()
    }

    /** The hub is shown again, or the phone's network is another one (a cellular one too): a server left behind has its turn
     *  again. */
    fun switched() { servers?.reset() }

    private fun restart() {
        synchronized(lock) { addr = null; epoch++ }
        client?.second?.connectionPool?.evictAll()
        client = null
        web.reset()
        files.reset()
        changed(false, web.way)
        changed(true, files.way)
    }

    /** the window closed: the direct way's calls end with it, as the service's do (LoopbackProxy.stop) */
    fun close() {
        servers?.close()
        client?.second?.let { it.dispatcher.cancelAll(); it.connectionPool.evictAll() }
        client = null
    }

    private fun directClient(): OkHttpClient? {
        val f = network() ?: return null
        plain?.let { return it }
        client?.let { if (it.first === f) return it.second }
        val trust = PinnedTrust(channel.pin)
        val tls = SSLContext.getInstance("TLSv1.3").apply { init(keys?.let { arrayOf(it) }, arrayOf(trust), null) }
        val c = OkHttpClient.Builder()
            .socketFactory(f)
            .sslSocketFactory(tls.socketFactory, trust)
            .connectionSpecs(listOf(ConnectionSpec.Builder(ConnectionSpec.RESTRICTED_TLS).tlsVersions(TlsVersion.TLS_1_3).build()))
            // the pin is the identity; the URL names one of the addresses hello gave
            .hostnameVerifier { host, _ -> direct?.addrs?.contains(host) == true }
            .protocols(listOf(Protocol.HTTP_1_1))
            .followRedirects(false)
            .followSslRedirects(false)
            // a pooled connection the hub closed meanwhile is tried again on a fresh one, as on the service's way
            // (e2e: without it every second request of the page failed with "unexpected end of stream")
            .retryOnConnectionFailure(true)
            .cookieJar(ByName(cookies) { u ->
                val d = direct
                when (u.port) {
                    d?.web -> channel.webHost
                    d?.files -> channel.filesHost
                    else -> null
                }
            })
            .connectTimeout(CONNECT_MS, TimeUnit.MILLISECONDS)
            .readTimeout(0, TimeUnit.SECONDS)
            .addInterceptor(Silence.interceptor)   // the page's stream at home: the same limit as through the service
            .addInterceptor(Once.call)
            .addNetworkInterceptor(Once.connection)
            .writeTimeout(60, TimeUnit.SECONDS)
            .build()
        client = f to c
        return c
    }

    /** the request of `req` (made for the service's URL) on the direct way: the address in the URL, the hub's name as Host */
    private fun toDirect(req: Request, a: String, port: Int): Request {
        val url = req.url.newBuilder().host(a).port(port).build()
        return req.newBuilder().url(url).header("Host", req.url.host + (channel.dial?.let { ":${it.port}" } ?: "")).build()
    }

    /** Carries `req` (built for the service: channel.webBase / filesBase) by the destination's way. */
    fun execute(files: Boolean, req: Request): Response {
        val st = state(files)
        val d = direct
        val port = d?.port(files)
        val dc = if (d != null && port != null) directClient() else null
        val (plan, g) = st.plan(dc != null)
        if (plan == PathState.Plan.DIRECT) {
            val a = addr
            if (a != null && dc != null && port != null) {
                try {
                    return dc.newCall(toDirect(req, a, port)).execute()
                } catch (e: IOException) {
                    if (!unsent(e)) throw e
                    st.directFailed()      // the way is gone (left home, the hub moved): this request goes through the service
                    changed(files, st.way)
                }
            }
        }
        if (plan == PathState.Plan.RELAY_AND_PROBE && dc != null && d != null && port != null) {
            probe(files, st, g, dc, d, port, req)
        }
        try {
            return servers?.execute(files, req) ?: relay.newCall(req).execute()
        } catch (e: IOException) {
            // the service cannot be reached: at home without the internet the direct port may still be there
            if (!unsent(e) || dc == null || d == null || port == null || !st.relayFailed()) throw e
            val (again, g2) = st.plan(true)
            if (again != PathState.Plan.RELAY_AND_PROBE) throw e
            // hello finds the address (a GET each address may answer); the page's request then goes once, to it —
            // sent to every address at once, a message reached a hub on two of them twice
            val ep = epochNow()
            val a = reach(dc, d, port, hello(req)) ?: run { st.probed(g2, false); changed(files, st.way); throw e }
            found(ep, a)
            st.probed(g2, true)
            changed(files, st.way)
            return dc.newCall(toDirect(req, a, port)).execute()
        }
    }

    /** hello of the hub on the destination of `req` (its page or its Files) */
    private fun hello(req: Request) = req.newBuilder()
        .url(req.url.newBuilder().encodedPath("/api/app/hello").query(null).build())
        .get().header("X-Hub", "1").build()

    /** a probe beside the request: hello on each address at once; the first HTTP answer decides */
    private fun probe(files: Boolean, st: PathState, g: Int, dc: OkHttpClient, d: Direct, port: Int, req: Request) {
        Thread({
            val ep = epochNow()
            val got = reach(dc, d, port, hello(req))
            if (got != null) found(ep, got)
            if (st.probed(g, got != null) || got == null) changed(files, st.way)
        }, "hub-direct-probe").apply { isDaemon = true }.start()
    }

    /** `hello` on each address at once: the first that answered, null — none in time. Every answer is closed, a late one
     * too (it would hold its pooled connection) */
    private fun reach(dc: OkHttpClient, d: Direct, port: Int, hello: Request): String? {
        val done = java.util.concurrent.LinkedBlockingQueue<Pair<String, Response?>>()
        val over = java.util.concurrent.atomic.AtomicBoolean(false)
        fun drain() { while (true) (done.poll() ?: break).second?.close() }
        for (a in d.addrs) Thread({
            val r = try { dc.newCall(toDirect(hello, a, port)).execute() } catch (e: IOException) { null }
            done.offer(a to r)
            if (over.get()) drain()
        }, "hub-direct-try").apply { isDaemon = true }.start()
        try {
            repeat(d.addrs.size) {
                val (a, r) = done.poll(CONNECT_MS * 4, TimeUnit.MILLISECONDS) ?: return null
                r?.close()
                if (r != null) return a
            }
            return null
        } catch (e: InterruptedException) {   // the window closed
            Thread.currentThread().interrupt()
            return null
        } finally {
            over.set(true)
            drain()
        }
    }

    companion object {
        const val CONNECT_MS = 1500L

        /** the request never left: the connection did not open (no route, refused, timed out connecting, another key, an
         *  address the hub named no more by the time it opened) */
        fun unsent(e: IOException): Boolean = e !is AnswerLost && e !is HubCut && (e is ConnectException || e is NoRouteToHostException ||
            e is SSLHandshakeException || e is SSLPeerUnverifiedException || (e is SocketTimeoutException && e.message?.contains("connect") == true) ||
            generateSequence(e as Throwable) { it.cause }.any { it is PinMismatch })
    }
}

/**
 * The hub's cookie jar seen from a way that calls the hub otherwise (an address and a port at home, its name at another
 * server): the jar knows the hub by its own name — `name(url)` gives it (the page's or Files'). A cookie the hub sets there is kept under the name,
 * as one set through the service would be (OkHttp made it for the address).
 */
internal class ByName(private val jar: CookieJar, private val name: (HttpUrl) -> String?) : CookieJar {
    private fun named(url: HttpUrl): HttpUrl? = name(url)?.let { if (it == url.host) url else url.newBuilder().host(it).build() }

    override fun saveFromResponse(url: HttpUrl, cookies: List<Cookie>) {
        val n = named(url) ?: return
        if (n === url) return jar.saveFromResponse(url, cookies)
        jar.saveFromResponse(n, cookies.map { c ->
            Cookie.Builder().name(c.name).value(c.value).path(c.path).hostOnlyDomain(n.host).apply {
                if (c.persistent) expiresAt(c.expiresAt)
                if (c.secure) secure()
                if (c.httpOnly) httpOnly()
                c.sameSite?.let { sameSite(it) }
            }.build()
        })
    }

    override fun loadForRequest(url: HttpUrl): List<Cookie> = named(url)?.let { jar.loadForRequest(it) } ?: emptyList()
}
