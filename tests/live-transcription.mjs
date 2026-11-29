import assert from "node:assert/strict";
import {
  Pcm16Stream,
  FinalTranscript,
  LiveTranscription,
} from "../web/live-transcription.js";

const frames = Float32Array.from(
  { length: 48000 },
  (_, i) => Math.sin(i * 0.1) * 0.3,
);
function run(chunks) {
  const output = [];
  const r = new Pcm16Stream(48000, (b) =>
    output.push(...new Int16Array(b.buffer, b.byteOffset, b.byteLength / 2)),
  );
  let at = 0;
  for (const size of chunks) {
    r.push(frames.subarray(at, at + size));
    at += size;
  }
  if (at < frames.length) r.push(frames.subarray(at));
  r.flush();
  return output;
}
assert.deepEqual(run([48000]), run([1, 127, 8000, 13, 77, 6400]));
assert.equal(run([48000]).length, 16000);
const finals = new FinalTranscript();
finals.receive({ interimInputTranscription: { text: "Wrong partial" } });
assert.equal(finals.text, "");
finals.receive({ inputTranscription: { text: "My exact words." } });
assert.equal(finals.text, "My exact words.");
finals.receive({ interimInputTranscription: { text: "New partial" } });
assert.equal(finals.text, "My exact words.");

// Stop while the token request is unresolved must never open a socket.
const controller = new AbortController();
let release,
  sockets = 0;
const request = () =>
  new Promise((r) => {
    release = r;
  });
const promise = LiveTranscription.open(
  { draftId: "x" },
  () => {},
  controller.signal,
  {
    request,
    makeSocket: () => {
      sockets++;
    },
  },
);
controller.abort();
release({ name: "auth_tokens/fake", setup: {}, ticketId: "t" });
await assert.rejects(promise, (e) => e.name === "AbortError");
assert.equal(sockets, 0);
console.log(
  "stream resampling, finalized-only text, and delayed-token Stop passed",
);
