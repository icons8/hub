package com.icons8.hub.mobile.proxy

import java.io.File
import org.json.JSONArray
import org.json.JSONObject

/**
 * The two files a hub's page cannot start without, kept on the phone: its document "/" and its strings "/i18n.json"
 * (every module of the page waits for them). The window's first request of each is answered from here at once and asked
 * of the hub beside (LoopbackProxy): an unchanged answer keeps the copy, a new one replaces it for the next start, any
 * other answer drops it. A copy is for the language it was asked in (both vary by Accept-Language). At most MAX bytes
 * a file — two files a hub; the folder goes with the hub's when it is unpaired.
 */
class PageStore(private val dir: File) {
    class Entry(val headers: List<Pair<String, String>>, val body: ByteArray, val lang: String, val etag: String)

    fun get(name: String, lang: String): Entry? = try {
        val meta = JSONObject(File(dir, "$name.json").readText())
        val body = File(dir, "$name.body").readBytes()
        val h = meta.getJSONArray("headers")
        val headers = (0 until h.length()).map { h.getJSONArray(it).let { p -> p.getString(0) to p.getString(1) } }
        if (meta.getString("lang") != lang || body.size != meta.getInt("size")) null
        else Entry(headers, body, meta.getString("lang"), meta.getString("etag"))
    } catch (e: Exception) {
        null
    }

    fun has(name: String) = File(dir, "$name.json").isFile

    /** A copy of the hub's answer (200 with an ETag): the body first, then its description — a half-written one is no copy. */
    fun put(name: String, headers: List<Pair<String, String>>, body: ByteArray, lang: String) {
        val etag = headers.firstOrNull { it.first.equals("ETag", true) }?.second ?: return remove(name)
        if (body.size > MAX || headers.any { it.first.equals("Cache-Control", true) && it.second.contains("no-store", true) }) {
            return remove(name)
        }
        try {
            dir.mkdirs()
            write(File(dir, "$name.body"), body)
            val kept = headers.filter { (k, _) -> KEEP.any { it.equals(k, true) } }
            val meta = JSONObject().put("lang", lang).put("etag", etag).put("size", body.size)
                .put("headers", JSONArray(kept.map { JSONArray(listOf(it.first, it.second)) }))
            write(File(dir, "$name.json"), meta.toString().toByteArray())
        } catch (e: Exception) {
            remove(name)
        }
    }

    fun remove(name: String) {
        File(dir, "$name.json").delete()
        File(dir, "$name.body").delete()
    }

    private fun write(f: File, data: ByteArray) {
        val tmp = File(f.parentFile, f.name + ".tmp")
        tmp.writeBytes(data)
        if (!tmp.renameTo(f)) throw java.io.IOException("rename")
    }

    companion object {
        /** A file a hub's copy may take: the document is some 35 KB, the strings some 220 KB (a big catalog fits). */
        const val MAX = 1_000_000
        /** What of the hub's answer is kept: what the page reads; no cookie, no date, no length (counted anew). */
        private val KEEP = listOf("Content-Type", "Content-Language", "ETag", "Cache-Control", "Vary",
            "Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy", Rules.HASHES_HEADER)

        /** Every kept file's name. */
        val NAMES = listOf("doc", "i18n")

        /** The name of a kept file for a request target, or null when the target is not one of the two. */
        fun name(target: String): String? = when (target) {
            "/" -> "doc"
            "/i18n.json" -> "i18n"
            else -> null
        }
    }
}
