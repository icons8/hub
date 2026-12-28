package com.icons8.hub.mobile.channel

import android.content.Context
import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.security.keystore.StrongBoxUnavailableException
import com.google.crypto.tink.subtle.X25519
import java.io.ByteArrayInputStream
import java.io.File
import java.io.IOException
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.PrivateKey
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import java.security.spec.ECGenParameterSpec
import java.util.Base64
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject

/**
 * Pairing with a hub (§3.3): a device key made here and never leaving the Keystore, a push key for the hub's
 * encrypted pushes, one request over the pinned channel with the QR's one-time token. The hub answers with the
 * device's certificate; from then on every request carries it (mutual TLS).
 */
class Pairing(private val context: Context) {
    class Failed(val code: String, message: String) : Exception(message)

    data class Paired(val device: String, val hub: String, val status: String?)

    /** The new key under the next slot's alias and its files in the next slot's folder; the pairing in use (pairing
     * again) stays until all of it is in, so a refused code or a broken network leaves the hub as it was (the audit,
     * 08.12). The turn is one rename of the "slot" file. */
    fun pair(channel: Channel, token: String, phoneName: String): Paired {
        val hubDir = File(context.filesDir, "hubs/${channel.route}").apply { mkdirs() }
        val was = Slots.of(hubDir)
        val slot = if (was == "a") "b" else "a"
        val alias = Slots.alias(channel.route, slot)
        val store = DeviceKeys.androidStore()
        val dir = Slots.dir(hubDir, slot)
        store.deleteEntry(alias)   // what a pairing that broke off left in this slot
        dir.deleteRecursively()
        dir.mkdirs()
        val keys = makeDeviceKey(alias)
        val push = X25519.generatePrivateKey()
        try {
            val csr = Csr.pem(Csr.build(keys.first, keys.second, phoneName.take(64)))
            val body = JSONObject()
                .put("v", 1).put("token", token).put("csr", csr).put("name", phoneName.take(64))
                .put("model", Build.MODEL ?: "").put("os", "Android ${Build.VERSION.RELEASE}")
                .put("push_key", b64url(X25519.publicFromPrivate(push)))
            // no device certificate yet: the hub answers this one path without it
            val client = HubClient.build(channel, null, HubCookies(null))
            val req = Request.Builder().url(channel.webBase + "/connect/v1/pair")
                .post(body.toString().toRequestBody("application/json".toMediaType())).build()
            fun send() = try {
                client.newCall(req).execute().use { it.code to it.body.string() }
            } catch (e: IOException) {
                throw Failed(com.icons8.hub.mobile.proxy.LoopbackProxy.reason(e), e.toString())
            }
            var (code, text) = send()
            if (code == 503 && text.contains("\"busy\"")) {   // the hub's file of devices held by another process: once more
                Thread.sleep(2000)
                send().let { code = it.first; text = it.second }
            }
            val answer = try { JSONObject(text) } catch (e: Exception) { JSONObject() }
            if (code != 200) throw Failed(answer.optString("code").ifEmpty { "http_$code" }, "pair: $code")
            val cert = CertificateFactory.getInstance("X.509")
                .generateCertificate(ByteArrayInputStream(answer.getString("cert").toByteArray())) as X509Certificate
            if (!cert.publicKey.encoded.contentEquals(keys.first.encoded)) throw Failed("bad_cert", "not our key")
            val device = answer.getString("device")
            if (!Regex("^[a-z2-7]{26}$").matches(device)) throw Failed("bad_answer", "device id")
            store.setKeyEntry(alias, keys.second, null, arrayOf(cert))
            File(dir, "push.key").writeBytes(Seal.seal(push))
            File(dir, "device").writeText(device)
            // what the push service needs to reach this hub without the shell (a token change at night)
            File(dir, "channel.json").writeText(JSONObject().put("s", channel.s).put("k", channel.pin)
                .apply { channel.dial?.let { put("dial", "127.0.0.1:${it.port}") } }.toString())
            Slots.turn(hubDir, slot)
            // the pairing of before: its key and files — paired already, a failure here is only a leftover
            try { Slots.drop(store, hubDir, channel.route, was) } catch (e: Exception) { }
            return Paired(device, answer.optString("hub"), answer.optString("status").takeIf { it.startsWith("https://") })
        } catch (e: Exception) {
            if (Slots.of(hubDir) != slot) Slots.drop(store, hubDir, channel.route, slot)   // the pairing in use stays
            throw if (e is Failed) e else Failed("pair_failed", e.toString())
        }
    }

    /** P-256, signing only, in StrongBox where the phone has one; unextractable either way. */
    private fun makeDeviceKey(alias: String): Pair<java.security.PublicKey, PrivateKey> {
        fun spec(strongBox: Boolean) = KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN)
            .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
            .setDigests(KeyProperties.DIGEST_SHA256, KeyProperties.DIGEST_NONE)
            .setIsStrongBoxBacked(strongBox)
            .build()
        val g = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore")
        val kp = try {
            g.initialize(spec(true)); g.generateKeyPair()
        } catch (e: StrongBoxUnavailableException) {
            g.initialize(spec(false)); g.generateKeyPair()
        } catch (e: java.security.ProviderException) {
            g.initialize(spec(false)); g.generateKeyPair()
        }
        return kp.public to kp.private
    }

    /** Forget a hub here: its device key, push key and cookies. (The hub's own record goes with its "Unpair".) */
    fun forget(route: String) {
        val store = DeviceKeys.androidStore()
        for (s in listOf("", "a", "b")) store.deleteEntry(Slots.alias(route, s))
        File(context.filesDir, "hubs/$route").deleteRecursively()
        com.icons8.hub.mobile.proxy.HubData.forget(context, route)   // what its page kept: the key, then the folder
        Servers.keep(context, route, null)
    }

    companion object {
        fun b64url(b: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(b)
    }
}

/**
 * Where one pairing of a hub lives (hubs/<route>/): "slot" names it — "a" or "b", a folder of that name with push.key,
 * device and channel.json, the device key under the alias device-<route>-<slot>; no "slot" — a phone paired by an
 * earlier build (the files in the hub's folder, the alias device-<route>). The hub's cookies stay in its folder.
 */
object Slots {
    fun of(hubDir: File): String =
        File(hubDir, "slot").takeIf { it.isFile }?.readText()?.trim()?.takeIf { it == "a" || it == "b" } ?: ""

    fun dir(hubDir: File, slot: String = of(hubDir)): File = if (slot.isEmpty()) hubDir else File(hubDir, slot)

    fun alias(route: String, slot: String) = if (slot.isEmpty()) "device-$route" else "device-$route-$slot"

    fun alias(context: Context, route: String) = alias(route, of(File(context.filesDir, "hubs/$route")))

    /** "slot" turns to `slot` in one step: written beside, then renamed over the old one. */
    fun turn(hubDir: File, slot: String) {
        val tmp = File(hubDir, "slot.new")
        tmp.writeText(slot)
        if (!tmp.renameTo(File(hubDir, "slot")) || of(hubDir) != slot) throw IOException("slot not turned")
    }

    /** One pairing's key and files (never the hub's cookies). */
    fun drop(store: KeyStore, hubDir: File, route: String, slot: String) {
        store.deleteEntry(alias(route, slot))
        if (slot.isEmpty()) listOf("push.key", "device", "channel.json").forEach { File(hubDir, it).delete() }
        else File(hubDir, slot).deleteRecursively()
    }
}
