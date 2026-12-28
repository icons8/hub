package com.icons8.hub.mobile.proxy

import java.util.concurrent.locks.ReentrantLock

/**
 * The owner's messages to one session go to the hub one after another, as they were written: the page sends each by a
 * request of its own, and one held by a server that went silent would come after those written later (the outbox sends it
 * again). Each waits for the answer to the one before it; messages to other sessions wait for nobody.
 */
class InLine {
    private class Line { val turn = ReentrantLock(true); var users = 0 }

    private val lines = HashMap<String, Line>()

    /** `work` in its turn; null — in no line, at once. Interrupted while it waits (the window closed) it throws. */
    fun <T> after(line: String?, work: () -> T): T {
        if (line == null) return work()
        val l = synchronized(lines) { lines.getOrPut(line) { Line() }.also { it.users++ } }
        try {
            l.turn.lockInterruptibly()   // fair: in the order they came
            try { return work() } finally { l.turn.unlock() }
        } finally {
            synchronized(lines) { if (--l.users == 0) lines.remove(line) }
        }
    }
}
