export class AudioEngine {
  constructor(status) {
    this.status = status;
    this.gate = false;
    this.playToken = 0;
    this.captureToken = 0;
    this.frames = [];
    this.capturePromise = null;
  }
  unlock() {
    if (!this.ctx) this.ctx = new AudioContext();
    this.ctx.resume();
    return this.ctx;
  }
  async permission() {
    this.unlock();
    if (!window.isSecureContext)
      throw new Error("माइक के लिए localhost या HTTPS खोलें।");
    if (!navigator.mediaDevices?.getUserMedia)
      throw new Error(
        "इस ब्राउज़र में माइक उपलब्ध नहीं है। Chrome में localhost खोलें।",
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
      this.status("माइक कट गया। अनुमति फिर माँगें।");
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
    const response = await fetch("/audio/offline-hi.wav");
    if (response.ok)
      this.offlineBuffer = await this.ctx.decodeAudioData(
        await response.arrayBuffer(),
      );
  }
  playOffline() {
    this.stop();
    if (!this.offlineBuffer) return;
    this.source = this.ctx.createBufferSource();
    this.source.buffer = this.offlineBuffer;
    this.source.connect(this.ctx.destination);
    this.source.start();
  }
  async play(url) {
    const token = ++this.playToken;
    this.gate = false;
    const r = await fetch(url);
    if (!r.ok)
      throw new Error("आवाज़ नहीं चली। फिर सुनें या स्क्रीन रीडर मोड चुनें।");
    const b = await r.arrayBuffer();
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
  }
  stop() {
    this.playToken++;
    if (this.source) {
      this.source.stop();
      this.source = null;
    }
    this.cancelCapture();
  }
  async capture(purpose) {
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
    this.gate = true;
    this.status("माइक खुला है। अब बोलिए।");
    return await new Promise((resolve, reject) => {
      this.capturePromise = { resolve, reject };
      this.timer = setInterval(() => {
        const elapsed = performance.now() - this.started;
        if (!this.heard && elapsed > 8000 && !this.reminded) {
          this.reminded = true;
          this.cue("open");
          this.status("माइक खुला है। बोलिए या बोलना पूरा चुनें।");
        }
        if (!this.heard && elapsed > 16000) this.end();
        if (elapsed >= 25000) this.end();
      }, 100);
    });
  }
  frame(frame, time = this.ctx?.currentTime) {
    if (!this.gate || (time !== undefined && time < this.gateFrom)) return;
    this.frames.push(frame);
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
    clearInterval(this.timer);
    const p = this.capturePromise;
    this.capturePromise = null;
    this.status("माइक बंद है।");
    if (!this.heard) {
      this.cue("closed");
      p.resolve(null);
      return;
    }
    this.cue("processing");
    this.status("रिकॉर्डिंग ली गई। शब्द पहचाने जा रहे हैं…");
    p.resolve(this.wav());
  }
  cancelCapture() {
    this.captureToken++;
    if (!this.capturePromise) return;
    this.gate = false;
    clearInterval(this.timer);
    const p = this.capturePromise;
    this.capturePromise = null;
    this.frames = [];
    this.status("माइक बंद है।");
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
        "माइक की अनुमति नहीं मिली। पता-पट्टी में साइट अनुमतियाँ खोलें, माइक Allow करें, फिर अनुमति फिर माँगें चुनें।",
      NotFoundError: "माइक नहीं मिला। हेडसेट जोड़ें और फिर अनुमति माँगें।",
      NotReadableError:
        "माइक दूसरी ऐप में व्यस्त है। उसे बंद करके फिर अनुमति माँगें।",
    }[e.name] || e.message
  );
}
