package com.icons8.hub.mobile.proxy

import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/**
 * The keeper of the hub's stream (spec d3626933 §2.2), with no network of its own: the frames of the connection the
 * keeper holds come in (up, down), the pages that follow the stream (follow) get the generation kept on the disk first —
 * `kept`, its frames as `kept-snapshot`/`kept-patch`, `kept-end` — then the live frames under their own names. It never
 * reads what a frame says (the page alone does). StreamKeeper holds the connection by what this asks for (wanted,
 * takeNew). The same as iOS's KeptStream; the cases both check are mobile/test/kept-stream.json.
 *
 * A generation is live while the disk holds every frame of the connection still open: a page that follows then is live
 * at `kept-end` ({"live":true}). Otherwise (no connection, a frame that did not reach the disk, one read back broken) it
 * is told {"live":false}, shows what was kept as kept and waits for the connection's next snapshot — asked for here.
 */
class KeptStream(private val store: FrameStore, private val clock: () -> Long = System::currentTimeMillis) {
    /** A page following the stream: the bytes to write to it, in the stream's own form, as they come. */
    class Follower internal constructor() {
        internal val queue = LinkedBlockingQueue<Any>()
        internal var waitSnapshot = false

        /** The next bytes for the page; QUIET — none within waitMs (the caller writes a ping); END — its stream ends. */
        fun next(waitMs: Long): Any = queue.poll(waitMs, TimeUnit.MILLISECONDS) ?: QUIET
        // (`offer`: the queue has no end, and LinkedBlockingQueue.put throws on a thread interrupted as the window closes)
        internal fun put(name: String, data: ByteArray) { queue.offer(SseFrames.write(name, data)) }
    }

    private val lock = Any()
    private val followers = mutableListOf<Follower>()
    private var live = false          // a connection is open and its snapshot came
    private var gen = 0L              // the generation of that connection on the disk (0: none)
    private var count = 0             // its frames on the disk
    private var whole = false         // the disk holds every frame of it
    private var broken = false        // the disk refused a frame of it: not asked anew by itself (it would refuse again)
    private var lastBrokenNew = Long.MIN_VALUE / 2
    private var wantNew = false
    private var leftAt = Long.MIN_VALUE / 2   // when the last page stopped following; none ever: nothing wanted yet
    private var stopped = false
    private var off = false

    /** One frame of the connection held now. A snapshot begins it: a new generation on the disk. */
    fun up(f: FrameStore.Frame) = synchronized(lock) {
        if (stopped || off) return
        if (f.event == SNAPSHOT) {
            live = true
            broken = false
            whole = try { gen = store.begin(f); true } catch (e: Exception) { gen = 0L; broken = true; false }
            count = 1
            for (p in followers) { p.waitSnapshot = false; p.put(SNAPSHOT, f.data) }
            return
        }
        if (!live) return   // a frame before its connection's snapshot: no state to add it to
        if (whole) {
            if (store.append(f)) count++ else { whole = false; broken = true }
            if (store.tooBig()) wantNew = true   // its patches outgrew its snapshot: a new connection starts small again
        }
        for (p in followers) if (!p.waitSnapshot) p.put(f.event, f.data)
    }

    /** The connection held ended (the network, the hub): the pages' streams end too — each follows again (kept=1) and
     *  shows what was kept with "connecting" until the next connection's snapshot. An attempt that failed with no live
     *  connection ends nothing: the pages that follow already wait for a snapshot (pinged meanwhile), and ending them at
     *  every attempt of an outage would have each read the whole kept generation again. */
    fun down() = synchronized(lock) {
        val was = live
        live = false
        whole = false
        store.close()
        if (was) endAll()
    }

    /** A page follows the stream (kept=1; fresh — it could not apply what was kept: that goes, a new snapshot is asked
     *  for). null — the keeper is off: the page's stream goes to the hub as any. */
    fun follow(fresh: Boolean): Follower? = synchronized(lock) {
        if (stopped || off) return null
        if (fresh) {
            store.drop()
            whole = false
            if (live) wantNew = true
        }
        val kept = if (fresh) null else store.read()
        val liveKept = live && whole && kept != null && kept.gen == gen && kept.frames.size == count
        if (live && !liveKept && !fresh) {
            // what the disk gives is not the connection held: broken on the way back (a new one heals it), or refused
            // by the disk (a new one would be refused too: at most one a minute, for a page that came)
            if (!broken) wantNew = true
            else if (clock() - lastBrokenNew >= BROKEN_AGAIN_MS) { lastBrokenNew = clock(); wantNew = true }
        }
        val p = Follower()
        p.put(KEPT, "{\"gen\":${kept?.gen ?: 0}}".toByteArray())
        for (f in kept?.frames.orEmpty()) p.put("kept-" + f.event, f.data)
        p.put(KEPT_END, "{\"live\":$liveKept}".toByteArray())
        p.waitSnapshot = !liveKept
        followers += p
        p
    }

    /** The page stopped following (its stream closed). */
    fun leave(p: Follower) = synchronized(lock) {
        if (followers.remove(p) && followers.isEmpty()) leftAt = clock()
    }

    /** Whether the keeper wants its connection now: a page follows, or one did a moment ago (GRACE_MS: a page reloading
     *  or brought back gets the connection still open). */
    fun wanted(): Boolean = synchronized(lock) {
        !stopped && !off && (followers.isNotEmpty() || clock() - leftAt < GRACE_MS)
    }

    /** Whether the connection held should be replaced by a new one (asked once: the answer clears it). The connection
     *  asks it at every frame and ping: a page that waits for a snapshot while the disk refuses gets one once a minute. */
    fun takeNew(): Boolean = synchronized(lock) {
        if (!wantNew && live && broken && followers.any { it.waitSnapshot } && clock() - lastBrokenNew >= BROKEN_AGAIN_MS) {
            lastBrokenNew = clock()
            wantNew = true
        }
        wantNew.also { wantNew = false }
    }

    /** A frame bigger than the keeper keeps: off for this window — the pages' streams end and go to the hub as any. */
    fun disable() = synchronized(lock) {
        off = true
        live = false
        store.close()
        endAll()
    }

    /** The window closes, or its data goes (a sign-out): no frame is written after this. */
    fun stop() = synchronized(lock) {
        stopped = true
        live = false
        store.close()
        endAll()
    }

    private fun endAll() {
        for (p in followers) p.queue.offer(END)
        followers.clear()
        leftAt = clock()
    }

    companion object {
        val QUIET = Any()
        val END = Any()
        const val SNAPSHOT = "snapshot"
        const val KEPT = "kept"
        const val KEPT_END = "kept-end"
        const val GRACE_MS = 10_000L
        const val BROKEN_AGAIN_MS = 60_000L
    }
}
