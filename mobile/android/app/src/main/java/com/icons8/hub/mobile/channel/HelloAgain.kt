package com.icons8.hub.mobile.channel

/**
 * The hello of a hub shown again, asked until it is answered: the system gives an app back from the background its network
 * a moment later, and the phone may still be looking for one. One series at a time; a new showing starts it over at once.
 */
class HelloAgain(private val waits: LongArray = WAITS) {
    private val lock = Object()
    private var showings = 0
    private var busy = false

    /** The hub is shown. -> true: `run` is the caller's to call, on a thread; false — the series under way starts over. */
    fun shown(): Boolean = synchronized(lock) {
        showings++
        lock.notifyAll()
        !busy.also { busy = true }
    }

    /** `ask` until it says the hub answered, once and after each of the waits, while `still` (the hub is on the screen). */
    fun run(still: () -> Boolean, ask: () -> Boolean) {
        var over = false
        try {
            while (true) {
                val mine = synchronized(lock) { showings }
                series(mine, still, ask)
                synchronized(lock) { if (showings == mine) { busy = false; over = true } }
                if (over) return
            }
        } finally {
            if (!over) synchronized(lock) { busy = false }
        }
    }

    private fun series(mine: Int, still: () -> Boolean, ask: () -> Boolean) {
        if (ask()) return
        for (w in waits) {
            val end = System.nanoTime() + w * 1_000_000
            synchronized(lock) {
                while (showings == mine) {
                    val left = (end - System.nanoTime()) / 1_000_000
                    if (left <= 0) break
                    lock.wait(left)
                }
                if (showings != mine) return
            }
            if (!still() || ask()) return
        }
    }

    companion object {
        val WAITS = longArrayOf(1_000, 3_000, 8_000)
    }
}
