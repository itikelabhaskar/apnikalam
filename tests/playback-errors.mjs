import assert from "node:assert/strict";
import { AudioEngine } from "../web/audio.js";
globalThis.location = { origin: "http://localhost" };
const apiError = () =>
  new Response(
    JSON.stringify({
      detail: "Read-aloud reached the voice service limit. Try later.",
    }),
    {
      status: 429,
      headers: { "Content-Type": "application/json", "Retry-After": "60" },
    },
  );
globalThis.fetch = async () => apiError();
const audio = new AudioEngine(() => {});
await assert.rejects(
  audio.play("/api/read/d/s"),
  (e) => e.status === 429 && e.message.includes("voice service limit"),
);

let release;
globalThis.fetch = () =>
  new Promise((r) => {
    release = r;
  });
const pending = audio.play("/api/read/d/s");
audio.stop();
release(apiError());
await assert.rejects(pending, (e) => e.name === "AbortError");
for (const stage of ["fetch", "body", "decode"]) {
  let fail, started;
  const ready = new Promise((r) => {
    started = r;
  });
  const delayed = () =>
    new Promise((_, reject) => {
      fail = reject;
      started();
    });
  globalThis.fetch =
    stage === "fetch"
      ? delayed
      : async () => ({
          ok: true,
          arrayBuffer:
            stage === "body" ? delayed : async () => new ArrayBuffer(2),
        });
  audio.ctx = { decodeAudioData: delayed };
  const playing = audio.play("/api/read/d/s");
  await ready;
  audio.stop();
  fail(new Error("late " + stage + " rejection"));
  await assert.rejects(playing, (e) => e.name === "AbortError");
}
globalThis.fetch = async () => new Response("Gateway timeout", { status: 504 });
await assert.rejects(
  audio.play("/api/read/d/s"),
  (e) => e.status === 504 && e.message.includes("took too long"),
);
let cloudCalls = 0;
const deviceCalls = [];
const fallback = new AudioEngine(() => {});
fallback.browserVoice = {
  available: true,
  start(text, language) {
    deviceCalls.push({ text, language });
    return { finished: Promise.resolve(), stop() {} };
  },
  stop() {},
};
globalThis.fetch = async () => {
  cloudCalls++;
  return apiError();
};
await fallback.play("/api/read/d/question", {
  text: "How do plants make food?",
  language: "en",
});
await fallback.play("/api/read/d/answer", {
  text: "Plants use sunlight.",
  language: "en",
});
assert.equal(
  cloudCalls,
  1,
  "a quota failure must stop further cloud playback calls",
);
assert.deepEqual(deviceCalls, [
  { text: "How do plants make food?", language: "en" },
  { text: "Plants use sunlight.", language: "en" },
]);

fallback.cloudLimited = false;
let releaseQuota;
globalThis.fetch = () =>
  new Promise((resolve) => {
    releaseQuota = resolve;
  });
const stoppedFallback = fallback.play("/api/read/d/stopped", {
  text: "Do not speak after Stop.",
  language: "en",
});
fallback.stop();
releaseQuota(apiError());
await assert.rejects(stoppedFallback, (e) => e.name === "AbortError");
assert.equal(
  deviceCalls.length,
  2,
  "a late quota error must not start device speech",
);
console.log(
  "read-aloud errors, bounded device fallback, and Stop regression passed",
);
