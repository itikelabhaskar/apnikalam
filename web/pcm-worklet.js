class Capture extends AudioWorkletProcessor {
  process(inputs) {
    const frame = inputs[0]?.[0];
    if (frame)
      this.port.postMessage({ frame: frame.slice(), time: currentTime });
    return true;
  }
}
registerProcessor("pcm-capture", Capture);
