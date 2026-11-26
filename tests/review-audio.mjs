import assert from "node:assert/strict";
import { AudioEngine } from "../web/audio.js";
let moduleCalls = 0,
  streams = 0;
const linked = {
  connect() {
    return this;
  },
  disconnect() {},
};
const ctx = {
  resume: async () => {},
  destination: {},
  audioWorklet: {
    addModule: async () => {
      if (++moduleCalls === 1) throw Error("temporary load failure");
    },
  },
  createMediaStreamSource: () => linked,
  createGain: () => ({ ...linked, gain: { value: 0 } }),
};
globalThis.AudioContext = class {
  constructor() {
    return ctx;
  }
};
globalThis.window = { isSecureContext: true };
Object.defineProperty(globalThis, "navigator", {
  configurable: true,
  value: {
    mediaDevices: {
      getUserMedia: async () => {
        streams++;
        return { getAudioTracks: () => [{ readyState: "live" }] };
      },
    },
  },
});
globalThis.AudioWorkletNode = class {
  constructor() {
    this.port = {};
  }
  connect() {
    return this;
  }
};
const engine = new AudioEngine(() => {});
await assert.rejects(engine.permission(), /temporary/);
await engine.permission();
assert.equal(
  moduleCalls,
  2,
  "a live stream must not bypass a failed worklet setup",
);
assert(engine.node);
assert.equal(streams, 1, "retry reuses the live stream");
const cues = [];
engine.cue = (kind) => cues.push(kind);
engine.heard = false;
engine.capturePromise = { resolve: (value) => assert.equal(value, null) };
engine.end();
assert(cues.includes("closed"), "an idle microphone close has an audible cue");
console.log("Worklet retry and idle microphone close cue: PASS");
