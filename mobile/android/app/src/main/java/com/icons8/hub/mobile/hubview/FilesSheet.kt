package com.icons8.hub.mobile.hubview

import android.annotation.SuppressLint
import android.content.res.ColorStateList
import android.graphics.Color
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import com.icons8.hub.mobile.R

/**
 * The hub's Files over its page (the owner, 08.12: "how do I get back from Files"): a layer of its own with a bar —
 * the arrow back to the hub and the word "Files" — and its own WebView on the hub's profile (the same cookies, the
 * proxy's launch secret). The hub's page stays underneath as it was, its stream and its place kept; the arrow or the
 * system's back (once Files has nowhere to go back to) takes the layer away. An address of the hub's page goes to the
 * window under it, the rest as the window decides (route).
 */
class FilesSheet(
    private val activity: AppCompatActivity,
    private val profile: String?,
    private val userAgent: String,
    private val dark: Boolean,
    private val chrome: WebChromeClient,
    private val route: (String, Boolean) -> Boolean,   // (url, main frame) -> true: not for this layer
    private val download: (String, String?, String?) -> Unit,
) {
    val view = FrameLayout(activity)
    private var web: WebView? = null
    private val spin = ProgressBar(activity)
    val shown get() = view.parent != null

    private fun dp(v: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), activity.resources.displayMetrics).toInt()

    init {
        val background = if (dark) Color.rgb(0x12, 0x12, 0x14) else Color.WHITE
        val ink = if (dark) Color.rgb(0xEE, 0xEE, 0xF0) else Color.rgb(0x1C, 0x1C, 0x1E)
        val line = if (dark) Color.rgb(0x2C, 0x2C, 0x32) else Color.rgb(0xE6, 0xE6, 0xEA)
        view.setBackgroundColor(background)
        view.isClickable = true   // nothing under the layer gets a touch
        val column = LinearLayout(activity).apply { orientation = LinearLayout.VERTICAL }
        val bar = LinearLayout(activity).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(4), 0, dp(16), 0)
        }
        val arrow = ImageButton(activity).apply {
            setImageResource(androidx.appcompat.R.drawable.abc_ic_ab_back_material)
            imageTintList = ColorStateList.valueOf(ink)
            val ripple = TypedValue()
            activity.theme.resolveAttribute(android.R.attr.selectableItemBackgroundBorderless, ripple, true)
            setBackgroundResource(ripple.resourceId)
            contentDescription = activity.getString(R.string.files_back)
            setOnClickListener { close() }
        }
        bar.addView(arrow, LinearLayout.LayoutParams(dp(48), dp(48)))
        val title = TextView(activity).apply {
            setText(R.string.files_title)
            setTextColor(ink)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 18f)
            paint.isFakeBoldText = true
            setPadding(dp(8), 0, 0, 0)
        }
        bar.addView(title, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        column.addView(bar, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(56)))
        column.addView(View(activity).apply { setBackgroundColor(line) },
            LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(1)))
        view.addView(column, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        view.tag = column
        // until Files' page is there (through the channel it takes a moment): a spinner, not a blank layer
        spin.indeterminateTintList = ColorStateList.valueOf(if (dark) Color.rgb(0x5E, 0x9B, 0xFF) else Color.rgb(0x1F, 0x6F, 0xEB))
        view.addView(spin, FrameLayout.LayoutParams(dp(32), dp(32), Gravity.CENTER))
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun webView(): WebView {
        web?.let { return it }
        val w = WebView(activity)
        // the hub's own profile, before any other call on this WebView: its cookies and the proxy's launch secret
        if (profile != null && WebViewFeature.isFeatureSupported(WebViewFeature.MULTI_PROFILE)) WebViewCompat.setProfile(w, profile)
        val s = w.settings
        s.javaScriptEnabled = true
        s.domStorageEnabled = true
        s.mediaPlaybackRequiresUserGesture = true
        s.allowFileAccess = false
        s.allowContentAccess = false
        s.setGeolocationEnabled(false)
        s.setSupportMultipleWindows(true)
        s.javaScriptCanOpenWindowsAutomatically = false
        s.userAgentString = userAgent
        w.setBackgroundColor(if (dark) Color.rgb(0x12, 0x12, 0x14) else Color.WHITE)
        w.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
                route(request.url.toString(), request.isForMainFrame)

            override fun doUpdateVisitedHistory(view: WebView, url: String, isReload: Boolean) {
                if (url != again) again = null   // another page: back at that one, it may break off anew
            }

            override fun onPageFinished(view: WebView, url: String) {
                if (url != "about:blank") spin.visibility = View.GONE   // Files' page is there
            }

            // it lives in the process of the hub's page: unanswered, that process's end would be the app's
            override fun onRenderProcessGone(view: WebView, detail: android.webkit.RenderProcessGoneDetail): Boolean {
                destroy()
                return true
            }
        }
        w.webChromeClient = chrome
        w.setDownloadListener { url, _, disposition, mime, _ -> download(url, disposition, mime) }
        (view.tag as LinearLayout).addView(w, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        web = w
        return w
    }

    /** Files at this address, over the page (shown first when it was not). */
    fun open(url: String, over: ViewGroup) {
        if (!shown) over.addView(view, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        spin.visibility = View.VISIBLE
        again = null
        webView().loadUrl(url)
    }

    private var again: String? = null   // the page loaded anew after it broke off

    /** Its page, asked of the hub at `target`, broke off halfway: loaded anew, once — not when another one is there by now. */
    fun cut(target: String) {
        val w = web ?: return
        val url = w.url ?: return
        if (url == again || !at(url, target)) return
        again = url
        w.reload()
    }

    /** The system's back: Files' own history first, then the layer goes. -> false: not shown, not this one's. */
    fun back(): Boolean {
        if (!shown) return false
        val w = web
        if (w != null && w.canGoBack()) w.goBack() else close()
        return true
    }

    /** Back to the hub's page: the layer goes, Files' page with it (the next open loads its address afresh). */
    fun close() {
        (view.parent as? ViewGroup)?.removeView(view)
        web?.let {
            it.stopLoading()
            it.loadUrl("about:blank")
            it.clearHistory()
        }
    }

    fun destroy() {
        close()
        web?.destroy()
        web = null
    }

    companion object {
        /** The page at `url` is the one asked for as `target` (a request's path and query). */
        fun at(url: String, target: String): Boolean {
            val u = url.substringBefore('#').substringAfter("://", "")
            return u.substring(u.indexOf('/').coerceAtLeast(0)) == target
        }
    }
}
