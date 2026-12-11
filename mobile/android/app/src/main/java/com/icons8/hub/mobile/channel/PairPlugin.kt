package com.icons8.hub.mobile.channel

import android.content.Intent
import android.content.pm.ApplicationInfo
import android.net.Uri
import android.provider.Settings
import com.getcapacitor.JSObject
import com.getcapacitor.Plugin
import com.getcapacitor.PluginCall
import com.getcapacitor.PluginMethod
import com.getcapacitor.annotation.CapacitorPlugin
import java.net.InetSocketAddress
import kotlin.concurrent.thread

/**
 * The shell's pairing: pair({s, r, k, t, n}) after the person confirmed "Pair with <n>?" on the screen, and forget(r).
 * The link is read by the shell (shell/pair.mjs); here only what needs the Keystore and the channel.
 */
@CapacitorPlugin(name = "HubPair")
class PairPlugin : Plugin() {
    private fun debuggable() = (context.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) != 0

    @PluginMethod
    fun pair(call: PluginCall) {
        val dial = call.getString("dial")?.takeIf { debuggable() }?.let {
            val port = it.substringAfterLast(':').toIntOrNull()
            if (!it.startsWith("127.0.0.1:") || port == null) return call.reject("bad dial", "bad_link")
            InetSocketAddress("127.0.0.1", port)
        }
        val channel = try {
            Channel(call.getString("r") ?: "", call.getString("s") ?: "", call.getString("k") ?: "", dial)
        } catch (e: IllegalArgumentException) {
            return call.reject("bad link: ${e.message}", "bad_link")
        }
        val token = call.getString("t") ?: ""
        if (!Regex("^[A-Za-z0-9_-]{16,64}$").matches(token)) return call.reject("bad token", "bad_link")
        val phone = Settings.Global.getString(context.contentResolver, Settings.Global.DEVICE_NAME) ?: android.os.Build.MODEL ?: "Android"
        thread(name = "hub-pair") {
            try {
                val p = Pairing(context).pair(channel, token, phone)
                call.resolve(JSObject().put("device", p.device).put("hub", p.hub).put("status", p.status))
                afterPairing()
            } catch (e: Pairing.Failed) {
                call.reject(e.message, e.code)
            }
        }
    }

    /**
     * After a pairing: the notification permission is asked now, with the reason on the screen just before it (not on
     * the app's first start), and the push token goes to the new hub — when the build has FCM at all.
     */
    private fun afterPairing() {
        val a = activity as? com.icons8.hub.mobile.MainActivity ?: return
        a.runOnUiThread {
            a.windowHost(closed = { _, _ -> }).askPermission(android.Manifest.permission.POST_NOTIFICATIONS) { }
        }
        com.icons8.hub.mobile.push.Pushes.registerNow(context)
    }

    /** The app's page in the phone's settings (the camera refused: the system asks only once, the rest is there). */
    @PluginMethod
    fun openSettings(call: PluginCall) {
        val intent = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + context.packageName))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        try {
            context.startActivity(intent)
            call.resolve()
        } catch (e: android.content.ActivityNotFoundException) {
            call.reject("no settings")
        }
    }

    @PluginMethod
    fun forget(call: PluginCall) {
        val r = call.getString("r") ?: return call.reject("no route")
        if (!Regex("^[a-z2-7]{26}$").matches(r)) return call.reject("bad route")
        Pairing(context).forget(r)
        call.resolve()
    }
}
