package com.icons8.hub.mobile.proxy

import java.util.concurrent.TimeUnit
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock

/**
 * The owner's messages to one session go to the hub one after another, as they were written: the page sends each by a
 * request of its own, and one held by a server that went silent would come after those written later (the outbox sends it
 * again). Each waits for the answer to the one before it, `most` ms at most: a request on a connection the network forgot has
 * no end of its own. Messages to other sessions wait for nobody.
 */
class InLine(private val most: Long = MOST) {
    private class Spot(val place: Long)

    private val lock = ReentrantLock()
    private val moved = lock.newCondition()
    private val lines = HashMap<String, ArrayList<Spot>>()   // the first one is on its way, the rest by their place
    private val came = LinkedHashMap<Long, Boolean>()   // the page's numbers of the last messages here: whether in its line yet

    /** The message `number` is here; it waits until the one written `before` it stands in its line: the browser may let two go
     *  at once, and the later one comes first. One that does not come is waited for a moment (cut on its way, or it went to
     *  an earlier window), one that is here and holds itself — as long as it does. 0 — none. */
    fun hold(number: Long, before: Long, moment: Long = MOMENT) = lock.withLock {
        note(number, false)
        val t0 = System.nanoTime()
        while (before > 0 && came[before] != true) {
            val left = TimeUnit.MILLISECONDS.toNanos(if (before in came) most else moment) - (System.nanoTime() - t0)
            if (left <= 0) break
            moved.awaitNanos(left)
        }
    }

    /** The message `number` is waited for no longer: it stands in its line, or it stands in none. */
    private fun stands(number: Long) = lock.withLock { note(number, true) }

    private fun note(number: Long, stands: Boolean) {
        if (number <= 0) return
        came[number] = stands || came[number] == true
        if (came.size > KNOWN) came.remove(came.keys.first())
        moved.signalAll()
    }

    /** `work` in its turn, or `late` when its turn did not come in time; null — in no line, at once. `place` — of those
     *  that wait the lowest goes first (Outbox.Entry.place), of equal ones the one that came first. Interrupted while it waits (the
     *  window closed) it throws. */
    fun <T> after(line: String?, place: Long, number: Long, late: () -> T, work: () -> T): T {
        if (line == null) {
            stands(number)
            return work()
        }
        val me = Spot(place)
        lock.withLock {
            val spots = lines.getOrPut(line) { ArrayList() }
            var i = spots.size
            while (i > 1 && spots[i - 1].place > place) i--
            spots.add(i, me)
            note(number, true)
        }
        try {
            return if (myTurn(line, me)) work() else late()
        } finally {
            lock.withLock {
                val spots = lines.getValue(line)
                spots.remove(me)
                if (spots.isEmpty()) lines.remove(line)
                moved.signalAll()
            }
        }
    }

    private fun myTurn(line: String, me: Spot): Boolean = lock.withLock {
        var left = TimeUnit.MILLISECONDS.toNanos(most)
        while (lines.getValue(line).first() !== me && left > 0) left = moved.awaitNanos(left)
        lines.getValue(line).first() === me
    }

    companion object {
        /** The app needs ten seconds to know a silent server and a few to ask the other one. */
        const val MOST = 15_000L
        const val MOMENT = 1000L
        private const val KNOWN = 100
    }
}
