import assert from "node:assert/strict";
import { BrowserVoice } from "../web/browser-voice.js";
class Utterance {
  constructor(text) {
    this.text = text;
  }
}
const voices = [
  { voiceURI: "en", name: "English voice", lang: "en-US" },
  { voiceURI: "hi", name: "Hindi voice", lang: "hi-IN" },
];
const synth = {
  getVoices: () => voices,
  cancel() {},
  speak(u) {
    this.last = u;
    this.calls.push(u);
  },
  calls: [],
};
const voice = new BrowserVoice(synth, Utterance);
let job = voice.start("पेड़ अपना खाना बनाते हैं।", "hi", "en");
await new Promise((r) => setTimeout(r, 0));
assert.equal(synth.last.voice.voiceURI, "hi");
assert.equal(synth.last.text, "पेड़ अपना खाना बनाते हैं।");
synth.last.onend();
await job.finished;
job = voice.start("A retained answer.", "en");
await new Promise((r) => setTimeout(r, 0));
const old = synth.last;
job.stop();
old.onend();
await assert.rejects(job.finished, (e) => e.name === "AbortError");
const long = "Exact words, repeated carefully. ".repeat(20);
job = voice.start(long, "en");
await new Promise((r) => setTimeout(r, 0));
const spoken = [];
while (voice.active) {
  const u = synth.last;
  spoken.push(u.text);
  u.onend();
}
await job.finished;
assert.equal(spoken.join(""), long);
const enOnly = new BrowserVoice(
  { ...synth, getVoices: () => [voices[0]] },
  Utterance,
);
await assert.rejects(enOnly.start("पेड़", "hi").finished, (e) =>
  e.message.includes("Hindi"),
);
console.log(
  "browser language selection, exact chunks, Stop and missing-voice checks passed",
);
