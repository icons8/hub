// When somebody speaks, by the loudness alone. The floor follows the room, music and a fan included: it is the quietest
// moment of the last seconds, and a voice has such moments between its words while a steady noise has none. A floor that
// followed only silence took steady noise for a speech without an end, and nothing the person asked was done under it.
const LOUD = 0.012;    // the least level taken for speech
const OVER = 3;        // times over the floor
const QUIET = 700;     // ms without sound: the person stopped speaking
const PART = 200, PARTS = 15;   // the floor is the least of 15 parts of 200 ms

// loud - another least level: whoever has pressed a microphone to dictate may speak quietly (voicedraft.js)
export function createGate(on, least_ = LOUD) {
  let parts = [], from = 0, least = Infinity, smooth = null, loud = 0, last = 0, began = 0, speaking = false;
  const floor = () => Math.min(least, ...parts);
  return {
    // the level now (the root mean square of the sound) and the moment it was measured → is it a voice
    take(level, at) {
      smooth = smooth === null ? level : smooth * 0.6 + level * 0.4;   // one quiet look between two loud ones is no floor
      if (at - from > PART) { if (least < Infinity) parts = [...parts.slice(1 - PARTS), least]; from = at; least = Infinity; }
      const over = level > Math.max(least_, (parts.length ? floor() : 0) * OVER);
      least = Math.min(least, smooth);
      if (over) {
        last = at;
        if (!speaking && ++loud >= 2) { speaking = true; began = at; on(true); }
      } else {
        loud = 0;
        if (speaking && at - last > QUIET) this.end(at);
      }
      return over;
    },
    // how long the sound itself was, and how long ago it ended
    end(at = last) { if (speaking) { speaking = false; loud = 0; on(false, last - began, at - last); } },
    speaking: () => speaking,
    // the room is so loud that a voice said not very loudly is not told from it: a "wait" may go unnoticed
    noisy: () => parts.length > 0 && floor() * OVER > least_ * 2.5,
  };
}
