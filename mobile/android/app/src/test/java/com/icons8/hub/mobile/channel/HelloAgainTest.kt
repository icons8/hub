package com.icons8.hub.mobile.channel

import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import kotlin.concurrent.thread
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class HelloAgainTest {
    private val asked = AtomicInteger()

    private fun run(waits: LongArray, still: () -> Boolean = { true }, answers: (Int) -> Boolean): Int {
        asked.set(0)
        val a = HelloAgain(waits)
        assertTrue(a.shown())
        a.run(still) { answers(asked.incrementAndGet()) }
        assertTrue("over: the next showing asks its own", a.shown())
        return asked.get()
    }

    @Test fun askedUntilAnswered() {
        val waits = longArrayOf(1, 2, 3)
        assertEquals(1, run(waits) { true })
        assertEquals("the network came a moment later", 3, run(waits) { it == 3 })
        assertEquals(4, run(waits) { false })
        assertEquals("the hub left the screen", 1, run(waits, { false }) { false })
    }

    @Test fun shownAnewInTheMiddleItStartsOverAtOnce() {
        val a = HelloAgain(longArrayOf(60_000))
        val first = CountDownLatch(1)
        assertTrue(a.shown())
        val t = thread(isDaemon = true) { a.run({ true }) { (asked.incrementAndGet() == 2).also { first.countDown() } } }
        assertTrue(first.await(5, TimeUnit.SECONDS))
        assertFalse("one series at a time", a.shown())
        t.join(5000)
        assertFalse("not a minute later", t.isAlive)
        assertEquals(2, asked.get())
    }

    @Test fun shownDuringTheLastAskItIsAskedOnceMore() {
        val a = HelloAgain(longArrayOf())
        a.shown()
        a.run({ true }) { if (asked.incrementAndGet() == 1) a.shown(); false }
        assertEquals(2, asked.get())
    }

    @Test fun aThrowEndsTheSeries() {
        val a = HelloAgain(longArrayOf(1))
        a.shown()
        try { a.run({ true }) { throw IllegalStateException("closed") } } catch (e: IllegalStateException) { /* the caller's */ }
        assertTrue(a.shown())
    }
}
