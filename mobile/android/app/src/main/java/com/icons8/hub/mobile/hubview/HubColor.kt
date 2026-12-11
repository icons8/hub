package com.icons8.hub.mobile.hubview

/**
 * The colour the shell gave a hub (shell/hubcolor.mjs: the shell gives them out and keeps them, the window only draws what it is given), as it arrives from
 * the shell: "#rrggbb", nothing else. Anything else - no colour: the window draws no dot, as an earlier shell would.
 */
object HubColor {
    private val HEX = Regex("^#[0-9a-fA-F]{6}$")

    /** An opaque ARGB colour, or null. */
    fun parse(text: String?): Int? = if (text != null && HEX.matches(text)) (0xFF000000L or text.substring(1).toLong(16)).toInt() else null

    /** The colour as the page takes it (window.__hubAppColor): lower case, "#rrggbb". */
    fun hex(argb: Int): String = "#%06x".format(argb and 0xFFFFFF)
}
