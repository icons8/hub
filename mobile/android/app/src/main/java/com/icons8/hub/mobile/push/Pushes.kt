package com.icons8.hub.mobile.push

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.util.Log
import androidx.core.app.NotificationCompat
import com.icons8.hub.mobile.MainActivity
import com.icons8.hub.mobile.R
import com.icons8.hub.mobile.channel.Channel
import com.icons8.hub.mobile.channel.DeviceKeys
import com.icons8.hub.mobile.channel.HubClient
import com.icons8.hub.mobile.channel.HubCookies
import com.icons8.hub.mobile.channel.HubPaths
import com.icons8.hub.mobile.channel.Seal
import com.icons8.hub.mobile.channel.ServerPaths
import com.icons8.hub.mobile.channel.Servers
import java.io.File
import java.io.IOException
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject

/**
 * The phone's side of "waiting for you" (§3.7, §6.1): a push of any paired hub is opened with that hub's key (the
 * envelope does not name the hub — each hub's key is tried, a wrong one opens nothing), judged by PushRules, shown on
 * the lock screen in the hub's words or taken away. A tap opens the hub at the question.
 */
class Pushes(private val context: Context) {
    data class Hub(val route: String, val device: String, val key: ByteArray, val channel: Channel?)

    private val nm = context.getSystemService(NotificationManager::class.java)

    /** The paired hubs as the files of pairing keep them: hubs/<route>/<slot in use>/{device, push.key, channel.json}. */
    fun hubs(): List<Hub> = File(context.filesDir, "hubs").listFiles()?.mapNotNull { hd ->
        try {
            val d = com.icons8.hub.mobile.channel.Slots.dir(hd)
            val device = File(d, "device").readText().trim()
            val key = Seal.open(File(d, "push.key").readBytes())
            val ch = File(d, "channel.json").takeIf { it.exists() }?.let { JSONObject(it.readText()) }
                ?.let { j ->
                    val dial = j.optString("dial").takeIf { it.startsWith("127.0.0.1:") }
                        ?.let { java.net.InetSocketAddress("127.0.0.1", it.substringAfter(':').toInt()) }
                    Channel(hd.name, j.getString("s"), j.getString("k"), dial)
                }
            Hub(hd.name, device, key, ch)
        } catch (e: Exception) {
            null
        }
    } ?: emptyList()

    fun receive(kind: String?, h: String?) {
        if (h.isNullOrEmpty()) return
        val rules = PushRules(seenStore())
        for (hub in hubs()) {
            val p = PushOpen.open(h, hub.key, hub.route, hub.device) ?: continue
            when (val v = rules.judge(p, kind)) {
                is PushRules.Verdict.Show -> {
                    clear(hub.route, v.clear.copy(open = v.clear.open?.plus(v.key)))
                    show(hub.route, v.key, v)
                }
                is PushRules.Verdict.Clear -> clear(hub.route, v)
                PushRules.Verdict.Drop -> {}
            }
            saveSeen(rules)
            return
        }
        // opened by no key: another phone's push, or a hub paired again — nothing is shown, not even "new in the hub"
        Log.i(TAG, "a push no paired hub opens ($kind)")
    }

    private fun channel() {
        if (nm.getNotificationChannel(CHANNEL) == null) {
            nm.createNotificationChannel(NotificationChannel(CHANNEL, context.getString(R.string.push_channel),
                NotificationManager.IMPORTANCE_HIGH))
        }
    }

    fun show(route: String, key: String, v: PushRules.Verdict.Show) {
        channel()
        val to = v.url.removePrefix("#/")
        val open = Intent(Intent.ACTION_VIEW, Uri.parse("icons8-hub://open?hub=$route" + (if (to.isNotEmpty()) "&to=$to" else "")))
            .setClass(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
        val tap = PendingIntent.getActivity(context, (route + key).hashCode(), open,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle(listOf(v.hub, v.title).filter { it.isNotEmpty() }.joinToString(" · "))
            .setContentText(v.body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(v.body))
            .setWhen(v.ts * 1000).setShowWhen(true)
            .setNumber(v.clear.open?.size ?: 0)
            .setAutoCancel(true)
            .setContentIntent(tap)
            .setCategory(NotificationCompat.CATEGORY_MESSAGE)
            .build()
        nm.notify("$route|$key", 1, n)
    }

    /** Questions closed elsewhere, or no longer open: their banners older than this push go. */
    fun clear(route: String, c: PushRules.Verdict.Clear) {
        for (s in nm.activeNotifications) {
            val tag = s.tag ?: continue
            if (!tag.startsWith("$route|")) continue
            val key = tag.substringAfter('|')
            val gone = key in c.keys || (c.open != null && key !in c.open)
            if (gone && s.notification.`when` <= c.before * 1000) nm.cancel(tag, s.id)
        }
    }

    /** The hub's window opened: none of its banners is news any more. */
    fun clearHub(route: String) {
        for (s in nm.activeNotifications) if (s.tag?.startsWith("$route|") == true) nm.cancel(s.tag, s.id)
    }

    /**
     * The push token to every paired hub (or to `only`), over its channel: the same /api/push/register the page's push
     * module has. With the hub's cookies as its window keeps them: a hub whose page has a password takes the token only
     * from a phone signed in to it (an unsigned one hears 401 and gets it after the sign-in, HubViewPlugin.signedIn).
     */
    fun register(token: String, only: String? = null) {
        for (hub in hubs()) {
            if (only != null && hub.route != only) continue
            val ch = hub.channel ?: continue
            try {
                val client = HubClient.build(ch, DeviceKeys(com.icons8.hub.mobile.channel.Slots.alias(context, hub.route)),
                    HubCookies(File(context.filesDir, "hubs/${hub.route}/cookies.bin"), Seal::seal, Seal::open, writes = false))
                val body = JSONObject().put("token", token).put("env", "production").put("mode", "asks")
                    .put("caps", org.json.JSONArray().put("clear")).put("platform", "fcm")   // §3.7, hub-connect C4
                // by the hub's servers as its window goes, the other one when the first does not open (ServerPaths)
                val servers = ServerPaths(ch, client, Servers.kept(context, ch))
                val request = Request.Builder().url(ch.webBase + "/api/push/register").header("X-Hub", "1")
                    .post(body.toString().toRequestBody("application/json".toMediaType())).build()
                try {
                    val r = try {
                        servers.execute(false, request)
                    } catch (e: IOException) {
                        if (HubPaths.unsent(e)) throw e
                        servers.execute(false, request)   // the same token twice is the same: once more, by the server that answers
                    }
                    r.use { Log.i(TAG, "register ${hub.route.take(6)}: ${it.code}") }
                } finally {
                    servers.close()
                }
            } catch (e: Exception) {
                Log.w(TAG, "register ${hub.route.take(6)}: $e")
            }
        }
    }

    private fun seenStore(): MutableSet<String> {
        val f = File(context.filesDir, "push-seen.txt")
        return if (f.exists()) LinkedHashSet(f.readLines().takeLast(SEEN)) else LinkedHashSet()
    }

    private fun saveSeen(rules: PushRules) {
        File(context.filesDir, "push-seen.txt").writeText(rules.seenIds().toList().takeLast(SEEN).joinToString("\n"))
    }

    companion object {
        /** The FCM token now, to every paired hub or to `only` (a build without google-services.json has no FCM). */
        fun registerNow(context: Context, only: String? = null) {
            val app = context.applicationContext
            try {
                com.google.firebase.messaging.FirebaseMessaging.getInstance().token.addOnSuccessListener { t ->
                    kotlin.concurrent.thread(name = "hub-push-register") { Pushes(app).register(t, only) }
                }
            } catch (e: IllegalStateException) {
                // no FCM in this build: the settings say so
            }
        }

        const val TAG = "HubPush"
        const val CHANNEL = "asks"
        const val SEEN = 500
    }
}
