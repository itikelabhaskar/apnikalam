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
console.log(
  "specific read-aloud failure and stopped-response regression passed",
);
