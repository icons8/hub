package com.icons8.hub.mobile.proxy

import java.util.concurrent.TimeUnit
import java.util.concurrent.locks.ReentrantLock

/**
 * The owner's messages to one session go to the hub one after another, as they were written: the page sends each by a
 * request of its own, and one held by a server that went silent would come after those written later (the outbox sends it
 * again). Each waits for the answer to the one before it, `most` ms at most: a request on a connection the network forgot has
 * no end of its own. Messages to other sessions wait for nobody.
 */
class InLine(private val most: Long = MOST) {
    private class Line { val turn = ReentrantLock(true); var users = 0 }

    private val lines = HashMap<String, Line>()

    /** `work` in its turn, or `late` when its turn did not come in time; null — in no line, at once. Interrupted while it
     *  waits (the window closed) it throws. */
    fun <T> after(line: String?, late: () -> T, work: () -> T): T {
        if (line == null) return work()
        val l = synchronized(lines) { lines.getOrPut(line) { Line() }.also { it.users++ } }
        try {
            if (!l.turn.tryLock(most, TimeUnit.MILLISECONDS)) return late()   // (timed, it is fair: in the order they came)
            try { return work() } finally { l.turn.unlock() }
        } finally {
            synchronized(lines) { if (--l.users == 0) lines.remove(line) }
        }
    }

    companion object {
        /** The app needs ten seconds to know a silent server and a few to ask the other one. */
        const val MOST = 15_000L
    }
}
