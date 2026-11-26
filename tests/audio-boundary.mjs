import assert from "node:assert/strict";
import { AudioEngine } from "../web/audio.js";
// Unit-level PCM gate/endpoint/WAV tests. No claim about acoustic echo.
const engine = new AudioEngine(() => {});
engine.ctx = { sampleRate: 16000 };
engine.cue = () => {};
engine.frames = [];
engine.frame(new Float32Array(128).fill(0.2));
assert.equal(engine.frames.length, 0, "closed gate discards frames");
engine.gate = true;
engine.sampleCount = 0;
engine.heard = false;
engine.purpose = "dictation";
engine.lastSpeech = 0;
engine.gateFrom = 10;
engine.frame(new Float32Array(128).fill(0.2), 9);
assert.equal(
  engine.frames.length,
  0,
  "late delivery of pre-gate frames is discarded",
);
engine.gateFrom = 0;
engine.frame(new Float32Array(160).fill(0.2));
assert.equal(engine.heard, true);
assert.equal(engine.frames.length, 1);
let captured;
engine.capturePromise = { resolve: (b) => (captured = b), reject: () => {} };
engine.lastSpeech = performance.now() - 2400;
engine.frame(new Float32Array(160));
assert.equal(engine.gate, false);
assert(captured instanceof Blob);
const view = new DataView(await captured.arrayBuffer());
assert.equal(view.getUint32(24, true), 16000);
assert.equal(view.getUint16(22, true), 1);
assert.equal(view.getUint32(40, true), 640);
engine.gate = true;
engine.frames = [new Float32Array(128)];
let cancelled = false;
engine.capturePromise = { resolve: () => {}, reject: () => (cancelled = true) };
engine.cancelCapture();
assert(cancelled);
assert.equal(engine.frames.length, 0);
assert.equal(engine.gate, false);
engine.gate = true;
engine.frames = [];
engine.sampleCount = 0;
engine.heard = false;
engine.capturePromise = { resolve: () => {}, reject: () => {} };
engine.frame(new Float32Array(16000 * 25).fill(0.2));
const bounded = engine.gate === false;
engine.end();
assert(
  bounded,
  "frame budget closes at 25 seconds even if the timer is throttled",
);
// Stop while an asynchronous playback/permission guard is pending must prevent
// a late gate opening, even before a capture promise has been installed.
engine.stream = { getAudioTracks: () => [{ readyState: "live" }] };
engine.node = {}; // This case has an already configured worklet; retry is tested separately.
engine.ctx.resume = async () => {};
let releaseGuard;
engine.guard = () => new Promise((r) => (releaseGuard = r));
let playbackStopped = false;
engine.source = { stop: () => (playbackStopped = true) };
const waiting = engine.capture("dictation").then(
  () => "completed",
  () => "aborted",
);
await Promise.resolve();
assert(playbackStopped, "opening capture first stops any current app playback");
engine.cancelCapture();
releaseGuard();
const outcome = await Promise.race([
  waiting,
  new Promise((r) => setTimeout(() => r("timeout"), 350)),
]);
engine.cancelCapture();
assert.equal(outcome, "aborted");
assert.equal(engine.gate, false);
console.log(
  "PCM gate, endpoint, mono PCM16 WAV and cancelled-frame discard: PASS",
);
