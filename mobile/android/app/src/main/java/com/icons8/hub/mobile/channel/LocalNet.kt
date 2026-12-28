package com.icons8.hub.mobile.channel

import android.content.Context
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.os.Build
import javax.net.SocketFactory

/**
 * The phone's own local network for the hub's direct way (hub spec d3212826 §5.3, §5.4): a Wi-Fi or cable network
 * that is not a VPN, and whether the app may use it. Since Android 17 an app targeting it reaches a private address
 * only with ACCESS_LOCAL_NETWORK (the "Nearby devices" group); without it nothing direct is tried. Sockets of the
 * direct way come from that network's own factory: a VPN's routes or the cellular network never carry them.
 * `changed` — that network came, went or was replaced (the proxy's ways start over); `switched` — the phone's default
 * network is another one, a cellular one too (the hub's servers have their turn again).
 */
class LocalNet(private val context: Context, private val switched: () -> Unit = {}, private val changed: () -> Unit) {
    private val cm = context.getSystemService(ConnectivityManager::class.java)
    private val nets = java.util.concurrent.CopyOnWriteArrayList<Network>()
    private val watch = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            nets.remove(network)
            nets.add(0, network)
            changed()
        }

        override fun onLost(network: Network) {
            if (nets.remove(network)) changed()
        }
    }
    private val default = object : ConnectivityManager.NetworkCallback() {
        private var now: Network? = null
        override fun onAvailable(network: Network) {
            val was = now
            now = network
            if (was != null && was != network) switched()
        }
    }
    @Volatile private var started = false

    fun start() {
        if (started) return
        started = true
        // a request's default capabilities include NOT_VPN: a VPN is never one of these networks
        val req = NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .addTransportType(NetworkCapabilities.TRANSPORT_ETHERNET)
            .addCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN).build()
        try {
            cm.registerNetworkCallback(req, watch)
        } catch (e: RuntimeException) {   // too many callbacks of the app: no direct way, the service as before
            started = false
            return
        }
        try { cm.registerDefaultNetworkCallback(default) } catch (_: RuntimeException) { /* the hub shown again does it */ }
    }

    fun stop() {
        if (!started) return
        started = false
        for (c in listOf(watch, default)) try { cm.unregisterNetworkCallback(c) } catch (_: RuntimeException) {}
        nets.clear()
    }

    /** a Wi-Fi or cable network is there now */
    fun present(): Boolean = nets.isNotEmpty()

    /** the app may use the local network (granted, or an Android before 17) */
    fun allowed(): Boolean = Build.VERSION.SDK_INT < LOCAL_NETWORK_API ||
        context.checkSelfPermission(PERMISSION) == PackageManager.PERMISSION_GRANTED

    /** the factory of the direct way's sockets, or null: no such network now, or not allowed */
    fun factory(): SocketFactory? = if (allowed()) nets.firstOrNull()?.socketFactory else null

    companion object {
        const val LOCAL_NETWORK_API = 37
        const val PERMISSION = "android.permission.ACCESS_LOCAL_NETWORK"
    }
}
