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
    private fun begin(to: String?, name: String, end: CountDownLatch, by: InLine = line, place: Long = 0): Thread {
        val t = thread(isDaemon = true) {
            try { by.after(to, place, 0, { done.add("$name late") }) { end.await(5, TimeUnit.SECONDS); done.add(name) } } catch (e: InterruptedException) { done.add("$name left") }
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

    @Test fun thoseThatWaitGoByTheirPlace() {
        val held = CountDownLatch(1)
        val first = begin("maps", "on its way", held, place = 9)   // (it left already: a lower one does not overtake it)
        val rest = listOf(3L, 5L, 2L, 4L, 1L).map { begin("maps", "$it", CountDownLatch(0), place = it) }
        held.countDown()
        (rest + first).forEach { it.join(5000) }
        assertEquals(listOf("on its way", "1", "2", "3", "4", "5"), done.toList())
    }

    /** Two let go at once, the later one here first and nobody in the line: it lets the earlier one come. */
    @Test fun aLaterOneThatCameFirstLetsTheEarlierOneCome() {
        val later = coming(2, before = 1, moment = 5000)
        coming(1, before = 0).join(5000)
        later.join(5000)
        assertEquals(listOf("1", "2"), done.toList())
        val t0 = System.nanoTime()
        line.hold(3, 1, 5000)   // it came already
        line.hold(0, 0, 5000)   // a page of before names none
        line.after(null, 4, 4, {}) {}   // (one that belongs to no line)
        line.hold(5, 4, 5000)
        assertTrue(System.nanoTime() - t0 < 1_000_000_000)
        line.hold(7, 6, 50)     // it never comes: a moment, and the next goes
    }

    /** The second is here and waits for the first, which never comes: the third does not give the second up before that. */
    @Test fun oneThatIsHereAndWaitsItselfIsWaitedFor() {
        val third = coming(3, before = 2, moment = 300)
        val second = coming(2, before = 1, moment = 900)
        listOf(second, third).forEach { it.join(5000) }
        assertEquals(listOf("2", "3"), done.toList())
    }

    /** a message of the page's `number`, once it waits */
    private fun coming(number: Long, before: Long, moment: Long = 1000): Thread {
        val t = thread(isDaemon = true) { line.hold(number, before, moment); line.after("maps", number, number, { done.add("late") }) { done.add("$number") } }
        while (t.state != Thread.State.TIMED_WAITING && t.state != Thread.State.TERMINATED) Thread.sleep(1)
        return t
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
        assertEquals("the line goes on", 7, line.after("maps", 0, 0, { 0 }) { 7 })
        assertTrue(done.contains("one"))
    }

    /** Its turn did not come and it does its work late: the next one, let go meanwhile, does not overtake it. */
    @Test fun aLateOneIsNotOvertakenByTheNext() {
        val short = InLine(800)
        val held = CountDownLatch(1)
        val first = begin("maps", "one", held, short)
        val second = thread(isDaemon = true) {
            short.after("maps", 2, 0, {
                held.countDown()   // the first one ends just now
                Thread.sleep(200)
                done.add("2 late")
            }) { done.add("2") }
        }
        Thread.sleep(500)
        val third = begin("maps", "3", CountDownLatch(0), short, place = 3)
        listOf(first, second, third).forEach { it.join(5000) }
        assertEquals(listOf("one", "2 late", "3"), done.toList())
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
        assertEquals("the line goes on", 7, short.after("maps", 0, 0, { 0 }) { 7 })
    }
}
