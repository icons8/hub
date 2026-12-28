package com.icons8.hub.mobile.channel

import java.io.IOException
import java.net.ConnectException
import java.net.SocketTimeoutException
import javax.net.ssl.SSLHandshakeException
import okhttp3.Cookie
import okhttp3.CookieJar
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The direct way at home (hub spec d3212826 §5): hello's `direct`, the way of a destination, the cookies by name. */
class DirectPathTest {
    // addresses from their numbers: private ranges are not written as text in the tests
    private fun ip(vararg n: Int) = n.joinToString(".")
    private val home = ip(192, 168, 1, 20)

    @Test
    fun helloNamesOnlyPrivateAddressesAndRealPorts() {
        val j = JSONObject().put("addrs", JSONArray(listOf(home, "203.0.113.5", ip(127, 0, 0, 1), ip(10, 0, 0, 5), home)))
            .put("web", 51234).put("files", 51235)
        assertEquals(Direct(listOf(home, ip(10, 0, 0, 5)), 51234, 51235), Direct.parse(j))
        assertNull(Direct.parse(null))
        assertNull(Direct.parse(JSONObject().put("addrs", JSONArray(listOf("203.0.113.5"))).put("web", 1)))
        assertNull(Direct.parse(JSONObject().put("addrs", JSONArray(listOf(home))).put("web", 0)))
        assertEquals(null, Direct.parse(JSONObject().put("addrs", JSONArray(listOf(home))).put("web", 51234))!!.files)
        for (a in listOf(ip(172, 16, 0, 1), ip(172, 31, 9, 9), ip(10, 255, 255, 255))) assertTrue(a, Direct.private(a))
        for (a in listOf(ip(172, 32, 0, 1), ip(100, 64, 0, 1), ip(169, 254, 1, 1), "fe80::1", "1.2.3", ip(192, 168, 1, 256))) {
            assertFalse(a, Direct.private(a))
        }
        val d = Direct.parse(j)!!
        assertEquals(d, Direct.parse(JSONObject(d.toJson().toString())))   // kept and read back as hello gave it
    }

    @Test
    fun aProbeBesideTheServiceDecidesTheWay() {
        val s = PathState()
        assertEquals(PathState.Plan.RELAY, s.plan(false).first)            // nothing direct to try: the service
        assertEquals(PathState.Way.UNKNOWN, s.way)
        val (plan, g) = s.plan(true)
        assertEquals(PathState.Plan.RELAY_AND_PROBE, plan)                  // the service now, a probe beside it
        assertEquals(PathState.Plan.RELAY, s.plan(true).first)              // one probe at a time
        assertTrue(s.probed(g, true))
        assertEquals(PathState.Plan.DIRECT, s.plan(true).first)
        s.directFailed()                                                    // left home: through the service, no retry
        assertEquals(PathState.Plan.RELAY, s.plan(true).first)
        s.reset()                                                           // a new network: a probe again
        assertEquals(PathState.Plan.RELAY_AND_PROBE, s.plan(true).first)
    }

    @Test
    fun aProbeOfAnEarlierNetworkDoesNotDecideTheNewOne() {
        val s = PathState()
        val (_, g) = s.plan(true)
        s.reset()
        assertFalse(s.probed(g, true))
        assertEquals(PathState.Way.UNKNOWN, s.way)
    }

    @Test
    fun theServiceGoneSendsTheNextTryDirect() {
        val s = PathState()
        val (_, g) = s.plan(true)
        s.probed(g, false)                                                  // relay: no probe until an event
        assertEquals(PathState.Plan.RELAY, s.plan(true).first)
        assertTrue(s.relayFailed())                                         // at home without the internet
        assertEquals(PathState.Plan.RELAY_AND_PROBE, s.plan(true).first)
        assertTrue(s.reached())
        assertEquals(PathState.Way.DIRECT, s.way)
        assertFalse(s.relayFailed())                                        // direct stays direct
    }

    @Test
    fun onlyAConnectionThatNeverOpenedGoesAnotherWay() {
        assertTrue(HubPaths.unsent(ConnectException("refused")))
        assertTrue(HubPaths.unsent(SocketTimeoutException("connect timed out")))
        assertTrue(HubPaths.unsent(SSLHandshakeException("another key")))
        assertTrue("the hub named the address no more while its connection was opening",
            HubPaths.unsent(javax.net.ssl.SSLPeerUnverifiedException("Hostname not verified")))
        assertTrue(HubPaths.unsent(IOException("x", PinMismatch("hub key"))))   // someone else's address: not the hub
        assertFalse(HubPaths.unsent(SocketTimeoutException("timeout")))           // a read cut: the request may have gone
        assertFalse(HubPaths.unsent(IOException("unexpected end of stream")))
    }

    @Test
    fun theDirectWaysCookiesLiveUnderTheHubsName() {
        val saved = mutableListOf<Pair<HttpUrl, List<Cookie>>>()
        val inner = object : CookieJar {
            override fun saveFromResponse(url: HttpUrl, cookies: List<Cookie>) { saved += url to cookies }
            override fun loadForRequest(url: HttpUrl): List<Cookie> =
                if (url.host == "route.s1.example.test") listOf(Cookie.parse(url, "hub_signin=v; Path=/; Secure; HttpOnly")!!) else emptyList()
        }
        val jar = ByName(inner) { u -> if (u.port == 51234) "route.s1.example.test" else null }
        val direct = "https://$home:51234/api/stream".toHttpUrl()
        assertEquals(listOf("hub_signin"), jar.loadForRequest(direct).map { it.name })
        jar.saveFromResponse(direct, listOf(Cookie.parse(direct, "hub_signin=w; Path=/; Max-Age=600; Secure; HttpOnly")!!))
        val (url, cookies) = saved.single()
        assertEquals("route.s1.example.test", url.host)
        assertEquals("route.s1.example.test", cookies.single().domain)          // not the address it came by
        assertTrue(cookies.single().secure && cookies.single().httpOnly && cookies.single().persistent)
        assertEquals(emptyList<Cookie>(), jar.loadForRequest("https://$home:9/".toHttpUrl()))   // not one of the hub's ports
    }
}
