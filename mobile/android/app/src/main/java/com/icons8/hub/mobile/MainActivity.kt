package com.icons8.hub.mobile

import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.drawable.ColorDrawable
import android.net.Uri
import android.os.Bundle
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import com.getcapacitor.BridgeActivity
import com.icons8.hub.mobile.channel.PairPlugin
import com.icons8.hub.mobile.hubview.HubViewPlugin
import com.icons8.hub.mobile.hubview.HubWindow

class MainActivity : BridgeActivity() {
    private var filesDone: ((Array<Uri>?) -> Unit)? = null
    private var permissionDone: ((Boolean) -> Unit)? = null

    // registered before the activity starts, as the result API requires; the hub's window borrows them
    private val files = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        val done = filesDone
        filesDone = null
        val data = r.data
        val uris = when {
            r.resultCode != Activity.RESULT_OK || data == null -> null
            data.clipData != null -> Array(data.clipData!!.itemCount) { data.clipData!!.getItemAt(it).uri }
            data.data != null -> arrayOf(data.data!!)
            else -> null
        }
        done?.invoke(uris)
    }
    private val permission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        val done = permissionDone
        permissionDone = null
        done?.invoke(ok)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        // opened again from the recent apps, the activity gets the intent it was first opened with — a pairing link of an
        // hour ago must not come back over the screen: such an intent loses its link
        if (savedInstanceState == null && (intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0) {
            intent = Intent(intent).setData(null)
        }
        registerPlugin(HubViewPlugin::class.java)
        registerPlugin(PairPlugin::class.java)
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        paintBackground()
    }

    // the manifest keeps the activity through a day/night switch (uiMode), so the colour is taken again then
    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        paintBackground()
    }

    /** the shell's own background (the splash's colour, white or dark at night): no white flash between the splash and the shell */
    private fun paintBackground() {
        val background = getColor(R.color.hub_launch_background)
        window.setBackgroundDrawable(ColorDrawable(background))
        bridge?.webView?.setBackgroundColor(background)
    }

    // the system is short of memory while the app is in front: the hubs' hidden windows go (the one shown stays)
    @Suppress("DEPRECATION")
    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        if (level == TRIM_MEMORY_RUNNING_LOW || level == TRIM_MEMORY_RUNNING_CRITICAL || level >= TRIM_MEMORY_COMPLETE) {
            (bridge?.getPlugin("HubView")?.instance as? HubViewPlugin)?.trimHidden()
        }
    }

    fun windowHost(closed: (String, String) -> Unit, retry: (String) -> Unit = {}, ready: (String) -> Unit = {},
                   gone: (String) -> Unit = {}) =
        object : HubWindow.Host {
        override fun retry(id: String) = retry(id)

        override fun ready(id: String) = ready(id)

        override fun gone(id: String) = gone(id)

        override fun chooseFiles(intent: Intent, done: (Array<Uri>?) -> Unit) {
            filesDone?.invoke(null)   // a chooser still open is answered "nothing" first: the page's callback must fire once
            filesDone = done
            files.launch(intent)
        }

        override fun askPermission(permission: String, done: (Boolean) -> Unit) = this@MainActivity.askPermission(permission, done)

        override fun closed(id: String, why: String) = closed(id, why)
        }

    /** a runtime permission: the system's question once, `done` with the answer (granted already — at once) */
    fun askPermission(permission: String, done: (Boolean) -> Unit) {
        if (checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED) {
            done(true)
            return
        }
        permissionDone?.invoke(false)
        permissionDone = done
        this.permission.launch(permission)
    }
}
