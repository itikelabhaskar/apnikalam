import { BrowserVoice, browserVoicePreference } from "./browser-voice.js";
export class AudioEngine {
  constructor(status) {
    this.status = status;
    this.gate = false;
    this.playToken = 0;
    this.captureToken = 0;
    this.frames = [];
    this.capturePromise = null;
    this.browserVoice = new BrowserVoice();
    this.cloudLimited = false;
    this.voiceChoice = "cloud";
    try {
      this.voiceChoice = localStorage.getItem("apni-voice-output") || "cloud";
    } catch {}
  }
  usesBrowserVoice() {
    return this.voiceChoice === "browser";
  }
  unlock() {
    if (!this.ctx) this.ctx = new AudioContext();
    this.ctx.resume();
    return this.ctx;
  }
  async permission() {
    if (this.permissionPromise) return this.permissionPromise;
    this.permissionPromise = this.openInput();
    try {
      return await this.permissionPromise;
    } finally {
      this.permissionPromise = null;
    }
  }
  async openInput() {
    this.unlock();
    if (!window.isSecureContext)
      throw new Error("The microphone needs localhost or HTTPS.");
    if (!navigator.mediaDevices?.getUserMedia)
      throw new Error(
        "This browser cannot access the microphone. Open localhost in Chrome, or type your answer.",
      );
    if (this.stream?.getAudioTracks()[0]?.readyState === "live" && this.node)
      return;
    if (this.stream?.getAudioTracks()[0]?.readyState !== "live")
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
    if (!this.workletLoaded) {
      await this.ctx.audioWorklet.addModule("/pcm-worklet.js");
      this.workletLoaded = true;
    }
    this.node = new AudioWorkletNode(this.ctx, "pcm-capture");
    this.input = this.ctx.createMediaStreamSource(this.stream);
    this.input.connect(this.node);
    this.silent = this.ctx.createGain();
    this.silent.gain.value = 0;
    this.node.connect(this.silent).connect(this.ctx.destination);
    this.node.port.onmessage = (e) => this.frame(e.data.frame, e.data.time);
    this.stream.getAudioTracks()[0].onended = () => {
      this.cancelCapture();
      this.status(
        "Microphone disconnected. Check it and retry microphone permission.",
      );
    };
  }
  cue(kind) {
    if (!this.ctx) return;
    const o = this.ctx.createOscillator(),
      g = this.ctx.createGain();
    o.frequency.value =
      kind === "open"
        ? 880
        : kind === "error"
          ? 220
          : kind === "closed"
            ? 330
            : 550;
    g.gain.setValueAtTime(0.08, this.ctx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.001, this.ctx.currentTime + 0.12);
    o.connect(g).connect(this.ctx.destination);
    o.start();
    o.stop(this.ctx.currentTime + 0.13);
  }
  async guard() {
    await new Promise((r) =>
      setTimeout(
        r,
        300 +
          1000 *
            ((this.ctx?.outputLatency || 0) + (this.ctx?.baseLatency || 0)),
      ),
    );
    this.frames = [];
  }
  async preloadOffline() {
    // No prerecorded or synthetic voice fallback. Cached neural speech is served
    // normally when the local speech process is reachable.
  }
  playOffline() {
    this.stop();
    this.cue("error");
  }
  async playDevice(target, passage, token) {
    if (token !== this.playToken)
      throw new DOMException("Stopped", "AbortError");
    const text = passage?.text || target.searchParams.get("text");
    if (!text)
      throw new Error(
        "This passage is unavailable for browser read-aloud. Read it with your screen reader.",
      );
    const language =
      passage?.language || (/[\u0900-\u097f]/.test(text) ? "hi" : "en");
    const preferred =
      this.voicePreferences?.[language?.startsWith("hi") ? "hi" : "en"] ??
      browserVoicePreference(language);
    const source = this.browserVoice.start(text, language, preferred);
    this.source = source;
    try {
      await source.finished;
    } finally {
      if (this.source === source) this.source = null;
    }
    if (token !== this.playToken)
      throw new DOMException("Stopped", "AbortError");
  }
  async play(url, passage = null) {
    const token = ++this.playToken;
    this.gate = false;
    try {
      const target = new URL(url, location.origin);
      if (this.usesBrowserVoice() || this.cloudLimited)
        return await this.playDevice(target, passage, token);
      const r =
        target.pathname === "/api/notice"
          ? await fetch("/api/host/speak", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ text: target.searchParams.get("text") }),
            })
          : await fetch(url);
      if (token !== this.playToken)
        throw new DOMException("Stopped", "AbortError");
      if (!r.ok) {
        let message =
          r.status === 504
            ? "The voice took too long to respond. Try Read question again."
            : "Read-aloud is unavailable. Try Listen again, or use your screen reader.";
        try {
          if (r.headers.get("content-type")?.includes("json")) {
            const detail = (await r.json()).detail;
            if (typeof detail === "string" && detail.length <= 500)
              message = detail;
          }
        } catch {}
        if (token !== this.playToken)
          throw new DOMException("Stopped", "AbortError");
        if (
          r.status === 429 &&
          this.browserVoice.available &&
          (passage?.text || target.searchParams.get("text"))
        ) {
          this.cloudLimited = true;
          this.status(
            "Using your device voice for read-aloud. Microphone off.",
          );
          return await this.playDevice(target, passage, token);
        }
        throw Object.assign(new Error(message), { status: r.status });
      }
      const b = await r.arrayBuffer();
      if (token !== this.playToken)
        throw new DOMException("Stopped", "AbortError");
      const audio = await this.ctx.decodeAudioData(b);
      if (token !== this.playToken)
        throw new DOMException("Stopped", "AbortError");
      await new Promise((resolve, reject) => {
        this.source = this.ctx.createBufferSource();
        this.source.buffer = audio;
        this.source.connect(this.ctx.destination);
        this.source.onended = () => {
          this.source = null;
          token === this.playToken
            ? resolve()
            : reject(new DOMException("Stopped", "AbortError"));
        };
        this.source.start();
      });
    } catch (error) {
      if (token !== this.playToken)
        throw new DOMException("Stopped", "AbortError");
      throw error;
    }
  }
  stop() {
    this.playToken++;
    this.browserVoice.stop();
    if (this.source) {
      this.source.stop();
      this.source = null;
    }
    this.cancelCapture();
  }
  async capture(purpose, onFrame = null) {
    this.stop();
    const token = ++this.captureToken;
    if (
      !this.node ||
      !this.stream ||
      this.stream.getAudioTracks()[0].readyState !== "live"
    )
      await this.permission();
    await this.ctx.resume();
    await this.guard();
    if (token !== this.captureToken)
      throw new DOMException("Cancelled", "AbortError");
    this.cue("open");
    await new Promise((r) => setTimeout(r, 160));
    if (token !== this.captureToken)
      throw new DOMException("Cancelled", "AbortError");
    this.frames = [];
    this.sampleCount = 0;
    this.lastSpeech = 0;
    this.started = performance.now();
    this.heard = false;
    this.reminded = false;
    this.purpose = purpose;
    this.gateFrom = this.ctx.currentTime;
    this.onFrame = onFrame;
    this.gate = true;
    this.status("Microphone on. Speak now.");
    return await new Promise((resolve, reject) => {
      this.capturePromise = { resolve, reject };
      this.timer = setInterval(() => {
        const elapsed = performance.now() - this.started;
        if (!this.heard && elapsed > 8000 && !this.reminded) {
          this.reminded = true;
          this.cue("open");
          this.status("Microphone on. Speak, or choose Finish recording.");
        }
        if (!this.heard && elapsed > 16000) this.end();
        if (elapsed >= 25000) this.end();
      }, 100);
    });
  }
  frame(frame, time = this.ctx?.currentTime) {
    if (!this.gate || (time !== undefined && time < this.gateFrom)) return;
    this.frames.push(frame);
    this.onFrame?.(frame, this.ctx.sampleRate);
    this.sampleCount += frame.length;
    let energy = 0;
    for (const x of frame) energy += x * x;
    const rms = Math.sqrt(energy / frame.length);
    const now = performance.now();
    if (rms > 0.008) {
      this.heard = true;
      this.lastSpeech = now;
    }
    if (this.sampleCount >= this.ctx.sampleRate * 25) {
      this.end();
      return;
    }
    if (
      this.heard &&
      now - this.lastSpeech >
        (this.purpose === "dictation" || this.purpose === "replacement"
          ? 2300
          : 1200)
    )
      this.end();
  }
  end() {
    if (!this.capturePromise) return;
    this.gate = false;
    this.onFrame = null;
    clearInterval(this.timer);
    const p = this.capturePromise;
    this.capturePromise = null;
    this.status("Microphone off.");
    if (!this.heard) {
      this.cue("closed");
      p.resolve(null);
      return;
    }
    this.cue("processing");
    this.status("Recording captured. Recognising your words…");
    p.resolve(this.wav());
  }
  cancelCapture() {
    this.captureToken++;
    this.onFrame = null;
    if (!this.capturePromise) return;
    this.gate = false;
    clearInterval(this.timer);
    const p = this.capturePromise;
    this.capturePromise = null;
    this.frames = [];
    this.status("Microphone off.");
    p.reject(new DOMException("Cancelled", "AbortError"));
  }
  wav() {
    const count = this.frames.reduce((a, f) => a + f.length, 0),
      buffer = new ArrayBuffer(44 + count * 2),
      v = new DataView(buffer);
    const str = (o, s) => {
      for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i));
    };
    str(0, "RIFF");
    v.setUint32(4, 36 + count * 2, true);
    str(8, "WAVEfmt ");
    v.setUint32(16, 16, true);
    v.setUint16(20, 1, true);
    v.setUint16(22, 1, true);
    v.setUint32(24, this.ctx.sampleRate, true);
    v.setUint32(28, this.ctx.sampleRate * 2, true);
    v.setUint16(32, 2, true);
    v.setUint16(34, 16, true);
    str(36, "data");
    v.setUint32(40, count * 2, true);
    let offset = 44;
    for (const frame of this.frames)
      for (const x of frame) {
        v.setInt16(
          offset,
          Math.round(Math.max(-1, Math.min(1, x)) * 32767),
          true,
        );
        offset += 2;
      }
    return new Blob([buffer], { type: "audio/wav" });
  }
}
export function permissionMessage(e) {
  return (
    {
      NotAllowedError:
        "Microphone permission was denied. Open site permissions in the address bar, allow the microphone, then choose Retry microphone permission.",
      NotFoundError:
        "No microphone found. Connect a headset and retry microphone permission.",
      NotReadableError:
        "Another app is using the microphone. Close its recording and retry microphone permission.",
    }[e.name] || e.message
  );
}
