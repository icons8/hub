package com.icons8.hub.mobile.channel

import java.io.File
import okhttp3.Cookie
import okhttp3.CookieJar
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import org.json.JSONArray

/**
 * The hub's cookies (the page's password among them, §5.1): kept by the proxy, never given to the WebView. One jar
 * per hub, in a file of the app's own storage, sealed with a key of the Android Keystore ([seal]/[open]); expired and
 * session cookies are not written down. Nothing of it goes into a backup (the app's rules exclude its storage).
 */
class HubCookies(
    private val file: File?,
    private val seal: (ByteArray) -> ByteArray = { it },
    private val open: (ByteArray) -> ByteArray = { it },
    private val now: () -> Long = System::currentTimeMillis,
    /** false — a reader of the file the hub's window keeps (the push token's request): what it is told stays in memory */
    private val writes: Boolean = true,
) : CookieJar {
    private val jar = LinkedHashMap<String, Pair<String, Cookie>>()   // name|domain|path -> (url it came from, cookie)

    init {
        read()
    }

    @Synchronized
    override fun saveFromResponse(url: HttpUrl, cookies: List<Cookie>) {
        for (c in cookies) {
            val key = "${c.name}|${c.domain}|${c.path}"
            if (c.expiresAt <= now()) jar.remove(key) else jar[key] = url.toString() to c
        }
        write()
    }

    @Synchronized
    override fun loadForRequest(url: HttpUrl): List<Cookie> {
        val t = now()
        jar.values.removeAll { it.second.expiresAt <= t }
        return jar.values.map { it.second }.filter { it.matches(url) }
    }

    @Synchronized
    fun clear() {
        jar.clear()
        if (writes) file?.delete()
    }

    private fun write() {
        val f = file?.takeIf { writes } ?: return
        val keep = JSONArray()
        for ((from, c) in jar.values) if (c.persistent) keep.put(JSONArray().put(from).put(c.toString()))
        val tmp = File(f.path + ".tmp")
        tmp.writeBytes(seal(keep.toString().toByteArray()))
        tmp.renameTo(f)
    }

    private fun read() {
        val f = file ?: return
        if (!f.exists()) return
        try {
            val a = JSONArray(String(open(f.readBytes())))
            for (i in 0 until a.length()) {
                val e = a.getJSONArray(i)
                val url = e.getString(0).toHttpUrl()
                val c = Cookie.parse(url, e.getString(1)) ?: continue
                if (c.expiresAt > now()) jar["${c.name}|${c.domain}|${c.path}"] = url.toString() to c
            }
        } catch (e: Exception) {
            jar.clear()   // a jar that does not open is no jar: the page asks for its password again
        }
    }
}
