// The microphone's sound, taken where it is made: in the audio thread of the browser (an AudioWorklet), not in the thread of
// the page. A page with hundreds of sessions is busy for long moments - a redraw, a snapshot - and sound taken in its own
// thread came out torn: the same number of samples, and not the speech that was said. Here every sample is counted and kept;
// a tenth of a second of them is handed to the page as a message, which waits while the page is busy and is not lost.
// The loudness is measured here too, every 30 ms of the sound itself, and each message says which sample it ends at: the
// page tells a voice by the sound's own clock, not by a timer that runs late when the page is busy.
const PIECE = 0.1;    // s of sound in a message: the hub learns that the voice has stopped no later than that
const LOOK = 0.03;    // s of sound in one measure of the loudness

class Tap extends AudioWorkletProcessor {
  constructor() {
    super();
    this.size = Math.round(sampleRate * PIECE);
    this.piece = new Float32Array(this.size);
    this.look = Math.round(sampleRate * LOOK);
    this.had = 0; this.first = 0; this.frames = 0; this.sum = 0; this.seen = 0;
  }

  process(inputs) {
    const sound = inputs[0]?.[0];
    if (!sound) return true;   // nothing is connected yet
    for (let i = 0; i < sound.length; i += 1) {
      const v = sound[i];
      this.piece[this.had++] = v; this.sum += v * v; this.seen += 1; this.frames += 1;
      if (this.seen === this.look) {
        // when - the moment it was measured: the page may read the message late, and must not take that for the moment
        this.port.postMessage({ level: Math.sqrt(this.sum / this.seen), upto: this.frames, when: Date.now() });
        this.sum = 0; this.seen = 0;
      }
      if (this.had === this.size) {   // first, upto - the samples of the stream it begins at and ends before
        const whole = this.piece;
        this.port.postMessage({ sound: whole, first: this.first, upto: this.frames }, [whole.buffer]);
        this.piece = new Float32Array(this.size); this.had = 0; this.first = this.frames;   // (the one handed over is the page's now)
      }
    }
    return true;
  }
}

registerProcessor("hub-tap", Tap);
