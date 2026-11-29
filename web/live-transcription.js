// Hosting-only provider bridge. Permanent credentials never enter the browser.
const aborted = () => new DOMException("Stopped", "AbortError");
async function request(path, body, signal) {
  const r = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  const value = await r.json();
  if (!r.ok)
    throw Object.assign(
      new Error(value.detail || "Online voice could not connect."),
      { status: r.status },
    );
  return value;
}

export class Pcm16Stream {
  constructor(rate, emit) {
    this.rate = rate;
    this.emit = emit;
    this.samples = [];
    this.position = 0;
    this.count = 0;
    this.produced = 0;
    this.chunk = [];
  }
  output(value) {
    this.chunk.push(Math.round(Math.max(-1, Math.min(1, value)) * 32767));
    this.produced++;
    if (this.chunk.length === 1600) this.send();
  }
  send() {
    if (!this.chunk.length) return;
    const bytes = new Uint8Array(this.chunk.length * 2),
      view = new DataView(bytes.buffer);
    this.chunk.forEach((x, i) => view.setInt16(i * 2, x, true));
    this.chunk = [];
    this.emit(bytes);
  }
  push(frame) {
    this.count += frame.length;
    for (const value of frame) this.samples.push(value);
    while (this.position + 1 < this.samples.length) {
      const i = Math.floor(this.position),
        f = this.position - i;
      this.output(this.samples[i] * (1 - f) + this.samples[i + 1] * f);
      this.position += this.rate / 16000;
    }
    const used = Math.min(
      Math.floor(this.position),
      Math.max(0, this.samples.length - 1),
    );
    this.samples = this.samples.slice(used);
    this.position -= used;
  }
  flush() {
    while (this.produced < Math.floor((this.count * 16000) / this.rate))
      this.output(this.samples.at(-1) || 0);
    this.send();
  }
}

export class FinalTranscript {
  constructor() {
    this.text = "";
    this.interim = "";
  }
  receive(content) {
    if (content.interimInputTranscription)
      this.interim = content.interimInputTranscription.text || "";
    if (content.inputTranscription) {
      this.text += content.inputTranscription.text || "";
      this.interim = "";
      return true;
    }
    return false;
  }
}

export class LiveTranscription {
  static async open(context, onInterim = () => {}, signal, deps = {}) {
    const token = await (deps.request || request)(
      "/api/host/live-token",
      context,
      signal,
    );
    if (signal?.aborted) throw aborted();
    const live = new LiveTranscription(
      token,
      onInterim,
      signal,
      deps.makeSocket,
    );
    await live.ready;
    return live;
  }
  constructor(
    token,
    onInterim,
    signal,
    makeSocket = (url) => new WebSocket(url),
  ) {
    this.token = token;
    this.onInterim = onInterim;
    this.final = new FinalTranscript();
    this.signal = signal;
    this.ready = new Promise((resolve, reject) => {
      this.readyResolve = resolve;
      this.readyReject = reject;
    });
    this.ready.catch(() => {});
    this.abort = () => this.close();
    signal?.addEventListener("abort", this.abort, { once: true });
    this.socket = makeSocket(
      "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContentConstrained?access_token=" +
        encodeURIComponent(token.name),
    );
    this.timer = setTimeout(
      () => this.fail(new Error("Live voice connection timed out. Try again.")),
      20000,
    );
    this.socket.onopen = () => {
      if (this.closed) return;
      this.send({ setup: token.setup });
    };
    this.socket.onmessage = async (event) => {
      try {
        const raw =
          typeof event.data === "string" ? event.data : await event.data.text();
        if (this.closed) return;
        const data = JSON.parse(raw);
        if (data.error)
          throw new Error(
            "Google live voice is unavailable. Your recording stays on this device.",
          );
        if ("setupComplete" in data) {
          clearTimeout(this.timer);
          this.send({ realtimeInput: { activityStart: {} } });
          this.readyResolve();
        }
        const finalized = this.final.receive(data.serverContent || {});
        if (this.final.interim) this.onInterim(this.final.interim);
        if (finalized && this.ending) {
          clearTimeout(this.finalDebounce);
          // Transcribe emits finalized input; it does not emit generation turnComplete.
          this.finalDebounce = setTimeout(() => this.complete(), 250);
        }
      } catch (e) {
        this.fail(e);
      }
    };
    this.socket.onerror = () =>
      this.fail(
        new Error(
          "The live voice connection failed. Reconnect to retry your recording.",
        ),
      );
    this.socket.onclose = () => {
      if (!this.closed)
        this.fail(
          new Error(
            "Live voice disconnected. Your recording stays on this device.",
          ),
        );
    };
  }
  send(data) {
    if (this.closed) return;
    if (this.socket.readyState !== 1) {
      this.fail(new Error("Live voice is not connected. Reconnect to retry."));
      return;
    }
    if (this.socket.bufferedAmount > 1024 * 1024) {
      this.fail(
        new Error(
          "The voice connection is too slow. Your recording is kept for reconnect.",
        ),
      );
      return;
    }
    this.socket.send(JSON.stringify(data));
  }
  push(frame, rate) {
    if (this.closed) return;
    this.pcm ||= new Pcm16Stream(rate, (bytes) => {
      let binary = "";
      for (const b of bytes) binary += String.fromCharCode(b);
      this.send({
        realtimeInput: {
          audio: { data: btoa(binary), mimeType: "audio/pcm;rate=16000" },
        },
      });
    });
    this.pcm.push(frame);
  }
  finish() {
    if (this.error) return Promise.reject(this.error);
    if (this.closed) return Promise.reject(aborted());
    this.ending = true;
    return new Promise((resolve, reject) => {
      this.finishResolve = resolve;
      this.finishReject = reject;
      this.timer = setTimeout(
        () =>
          this.fail(
            new Error(
              "Final transcription timed out. Choose Reconnect to retry the retained recording.",
            ),
          ),
        15000,
      );
      this.pcm?.flush();
      this.send({ realtimeInput: { activityEnd: {} } });
    });
  }
  complete() {
    if (!this.final.text.trim())
      return this.fail(
        new Error("No clear words were returned. Please record again."),
      );
    this.finishResolve?.({
      ticketId: this.token.ticketId,
      text: this.final.text,
    });
    this.dispose();
  }
  fail(error) {
    if (this.closed) return;
    this.error = error;
    this.readyReject(error);
    this.finishReject?.(error);
    this.dispose();
  }
  dispose() {
    this.closed = true;
    clearTimeout(this.timer);
    clearTimeout(this.finalDebounce);
    this.signal?.removeEventListener("abort", this.abort);
    this.socket?.close();
  }
  close() {
    this.fail(aborted());
  }
}

export async function pcmWav(blob) {
  const view = new DataView(await blob.arrayBuffer());
  const rate = view.getUint32(24, true),
    frame = new Float32Array((view.byteLength - 44) / 2);
  for (let i = 0; i < frame.length; i++)
    frame[i] = view.getInt16(44 + i * 2, true) / 32767;
  return { rate, frame };
}

export async function wav16Base64(blob) {
  const { rate, frame } = await pcmWav(blob),
    parts = [];
  const r = new Pcm16Stream(rate, (bytes) => parts.push(bytes));
  r.push(frame);
  r.flush();
  const size = parts.reduce((n, b) => n + b.length, 0),
    buffer = new ArrayBuffer(44 + size),
    v = new DataView(buffer);
  const str = (at, s) =>
    [...s].forEach((c, i) => v.setUint8(at + i, c.charCodeAt(0)));
  str(0, "RIFF");
  v.setUint32(4, 36 + size, true);
  str(8, "WAVEfmt ");
  v.setUint32(16, 16, true);
  v.setUint16(20, 1, true);
  v.setUint16(22, 1, true);
  v.setUint32(24, 16000, true);
  v.setUint32(28, 32000, true);
  v.setUint16(32, 2, true);
  v.setUint16(34, 16, true);
  str(36, "data");
  v.setUint32(40, size, true);
  let at = 44;
  for (const p of parts) {
    new Uint8Array(buffer, at, p.length).set(p);
    at += p.length;
  }
  let binary = "";
  for (const b of new Uint8Array(buffer)) binary += String.fromCharCode(b);
  return btoa(binary);
}

export async function restream(item, onInterim, signal) {
  const stream = await LiveTranscription.open(
    {
      draftId: item.draftId,
      jobId: item.jobId,
      binding: item.binding,
      priorTicketId: item.ticketId,
    },
    onInterim,
    signal,
  );
  try {
    const { rate, frame } = await pcmWav(item.blob);
    const count = Math.round(rate / 10);
    for (let i = 0; i < frame.length; i += count) {
      if (signal.aborted) throw aborted();
      stream.push(frame.subarray(i, i + count), rate);
      await new Promise((r) => setTimeout(r, 100));
    }
    return await stream.finish();
  } finally {
    stream.close();
  }
}

export async function uploadFinal(item, recovering, signal) {
  return request(
    "/api/host/live-result",
    { ...item.liveResult, recovering, audio: await wav16Base64(item.blob) },
    signal,
  );
}
