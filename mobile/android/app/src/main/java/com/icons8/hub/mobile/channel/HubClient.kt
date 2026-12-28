package com.icons8.hub.mobile.channel

import java.net.InetAddress
import java.net.InetSocketAddress
import java.util.concurrent.TimeUnit
import javax.net.ssl.KeyManager
import javax.net.ssl.SSLContext
import okhttp3.ConnectionSpec
import okhttp3.CookieJar
import okhttp3.Dns
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.TlsVersion

/**
 * A paired hub as the channel knows it (§3): its route and the service's shard address `s`, the pin `k` of its key,
 * and — only in a debug build — an address to dial instead of the DNS one (a local stand behind `adb reverse`).
 */
data class Channel(val route: String, val s: String, val pin: String, val dial: InetSocketAddress? = null) {
    val webHost get() = "$route.$s"
    val filesHost get() = "$route-f.$s"
    val webBase get() = "https://$webHost" + (dial?.let { ":${it.port}" } ?: "")
    val filesBase get() = "https://$filesHost" + (dial?.let { ":${it.port}" } ?: "")

    /** `host` is one of this hub's two names at `s`, or the same at another server of its domain (Servers.near): the name
     *  it has at `s` — the hub's own, for its cookies and its Host. Null — not this hub's. */
    fun home(host: String): String? {
        val name = host.substringBefore('.')
        if (name != route && name != "$route-f") return null
        return if (Servers.near(s, host.substringAfter('.', ""))) "$name.$s" else null
    }

    init {
        require(Regex("^[a-z2-7]{26}$").matches(route)) { "route" }
        require(Regex("^[a-z0-9.-]{1,200}$").matches(s) && !s.startsWith(".") && !s.endsWith(".")) { "s" }
        require(Regex("^[A-Za-z0-9_-]{43}$").matches(pin)) { "pin" }
    }
}

/**
 * One OkHttp client per hub: TLS 1.3 only, the hub's key pinned (no CA), the device's certificate offered, the hub's
 * own cookie jar, HTTP/1.1 (the service splices bytes by SNI and speaks nothing else), redirects handed back to the
 * page as they are, no read timeout (the page's stream /api/stream stays open).
 */
object HubClient {
    fun build(channel: Channel, keys: KeyManager?, cookies: CookieJar): OkHttpClient {
        val trust = PinnedTrust(channel.pin)
        val tls = SSLContext.getInstance("TLSv1.3").apply { init(keys?.let { arrayOf(it) }, arrayOf(trust), null) }
        val b = OkHttpClient.Builder()
            .sslSocketFactory(tls.socketFactory, trust)
            .connectionSpecs(listOf(ConnectionSpec.Builder(ConnectionSpec.RESTRICTED_TLS).tlsVersions(TlsVersion.TLS_1_3).build()))
            // the pin is the identity; the name only has to be one of this hub's two, at any of its servers
            .hostnameVerifier { host, _ -> channel.home(host) != null }
            .protocols(listOf(Protocol.HTTP_1_1))
            .followRedirects(false)
            .followSslRedirects(false)
            .retryOnConnectionFailure(true)
            .cookieJar(ByName(cookies) { u -> channel.home(u.host) })
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(0, TimeUnit.SECONDS)
            .addInterceptor(Silence.interceptor)   // the page's stream: its own limit
            .addInterceptor(Once.call)             // a change is written once, whatever breaks
            .addNetworkInterceptor(Once.connection)
            .writeTimeout(60, TimeUnit.SECONDS)
        channel.dial?.let { d -> b.dns(object : Dns {
            override fun lookup(hostname: String): List<InetAddress> =
                if (channel.home(hostname) != null) listOf(d.address) else Dns.SYSTEM.lookup(hostname)
        }) }
        return b.build()
    }
}
