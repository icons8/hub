package com.icons8.hub.mobile.proxy

import java.util.Collections
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class InLineTest {
    private val line = InLine()
    private val done = Collections.synchronizedList(ArrayList<String>())

    /** a message on its way until `end` */
    private fun begin(to: String?, name: String, end: CountDownLatch, by: InLine = line): Thread {
        val t = thread(isDaemon = true) {
            try { by.after(to, { done.add("$name late") }) { end.await(5, TimeUnit.SECONDS); done.add(name) } } catch (e: InterruptedException) { done.add("$name left") }
        }
        val until = System.nanoTime() + 5_000_000_000
        while (t.state == Thread.State.RUNNABLE || t.state == Thread.State.NEW) check(System.nanoTime() < until)
        return t
    }

    @Test fun oneSessionInTheOrderWrittenOthersAtOnce() {
        val held = CountDownLatch(1)
        val free = CountDownLatch(0)
        val first = begin("maps", "one", held)
        val later = (2..5).map { begin("maps", "$it", free) }
        begin("tiles", "tiles", free).join(5000)
        begin(null, "answer", free).join(5000)
        assertEquals(listOf("tiles", "answer"), done.toList())
        held.countDown()
        (later + first).forEach { it.join(5000) }
        assertEquals(listOf("tiles", "answer", "one", "2", "3", "4", "5"), done.toList())
    }

    @Test fun theWindowClosedWhileOneWaits() {
        val held = CountDownLatch(1)
        val first = begin("maps", "one", held)
        val second = begin("maps", "two", CountDownLatch(0))
        second.interrupt()
        second.join(5000)
        assertEquals(listOf("two left"), done.toList())
        held.countDown()
        first.join(5000)
        assertEquals("the line goes on", 7, line.after("maps", { 0 }) { 7 })
        assertTrue(done.contains("one"))
    }

    @Test fun oneThatNeverEndsDoesNotHoldTheRestForGood() {
        val short = InLine(300)
        val held = CountDownLatch(1)
        val first = begin("maps", "one", held, short)
        val rest = (2..3).map { begin("maps", "$it", CountDownLatch(0), short) }
        rest.forEach { it.join(3000) }
        assertEquals(setOf("2 late", "3 late"), done.toSet())
        held.countDown()
        first.join(5000)
        assertEquals("the line goes on", 7, short.after("maps", { 0 }) { 7 })
    }
}
