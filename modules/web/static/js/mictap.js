// The microphone's sound for whoever makes text of it while it goes on: voice control (the dive plugin's ears.js) and the
// draft of a dictation (voicedraft.js). It is taken in the browser's audio thread (mictap-worklet.js) and comes as messages:
// { sound, first, upto } - a tenth of a second of it, { level, upto, when } - its loudness every 30 ms.

// the page is in the phone app, or in the browser of a phone or a tablet: its network is the phone's, and the sound goes to
// the hub squeezed (tape.js)
export const phone = () => document.documentElement.classList.contains("in-app") || /Android|iPhone|iPad|iPod/i.test(navigator.userAgent)
  || (navigator.maxTouchPoints > 1 && /Macintosh/.test(navigator.userAgent));

// a context that plays nothing has no output device (sinkId none; a browser that refuses it gets the default one)
export function soundContext() {
  try { return new AudioContext({ sinkId: { type: "none" } }); } catch { return new AudioContext(); }   // sinkId refused: the default output
}
const loaded = new WeakSet();   // the contexts that have the worklet
export async function loadTap(sound) {
  if (loaded.has(sound)) return;
  await sound.audioWorklet.addModule(new URL("./mictap-worklet.js", import.meta.url));
  loaded.add(sound);
}
// stream - the microphone's; on(message). loadTap comes first. -> { from, tap } - the nodes: another stream can be connected
// to the same tap when the microphone changes
export function tapOn(sound, stream, on) {
  const from = sound.createMediaStreamSource(stream), mute = sound.createGain();
  const tap = new AudioWorkletNode(sound, "hub-tap", { numberOfInputs: 1, numberOfOutputs: 1, channelCount: 1, channelCountMode: "explicit" });
  mute.gain.value = 0;   // it plays nowhere; the way to the output only keeps the sound running
  tap.port.onmessage = ({ data }) => on(data);
  from.connect(tap); tap.connect(mute); mute.connect(sound.destination);
  return { from, tap };
}
