// Explicit device speech. Voice availability and quality belong to the browser/OS.
export function speechParts(text, limit = 180) {
  const parts = [];
  while (text.length > limit) {
    let end = text.lastIndexOf(" ", limit);
    if (end < limit / 2) end = limit;
    parts.push(text.slice(0, end));
    text = text.slice(end);
  }
  if (text) parts.push(text);
  return parts;
}

export class BrowserVoice {
  constructor(
    synth = globalThis.speechSynthesis,
    Utterance = globalThis.SpeechSynthesisUtterance,
  ) {
    this.synth = synth;
    this.Utterance = Utterance;
  }
  get available() {
    return Boolean(this.synth && this.Utterance);
  }
  voices() {
    return this.available ? this.synth.getVoices() : [];
  }
  readyVoices() {
    const voices = this.voices();
    if (voices.length || !this.available) return Promise.resolve(voices);
    return new Promise((resolve) => {
      let timer;
      const done = () => {
        clearTimeout(timer);
        this.synth.removeEventListener?.("voiceschanged", changed);
        resolve(this.voices());
      };
      const changed = () => {
        if (this.voices().length) done();
      };
      this.synth.addEventListener?.("voiceschanged", changed);
      timer = setTimeout(done, 3000);
      changed();
    });
  }
  start(text, language, preferred = "") {
    this.stop();
    const lang = language?.startsWith("hi") ? "hi" : "en";
    let resolve, reject;
    const job = {
      finished: new Promise((a, b) => {
        resolve = a;
        reject = b;
      }),
    };
    job.finished.catch(() => {});
    const finish = (error = null) => {
      if (job.done) return;
      job.done = true;
      clearTimeout(job.timer);
      if (this.active === job) this.active = null;
      error ? reject(error) : resolve();
    };
    job.stop = () => {
      if (job.done) return;
      finish(new DOMException("Stopped", "AbortError"));
      this.synth?.cancel();
    };
    this.active = job;
    job.timer = setTimeout(() => {
      if (job.done) return;
      finish(
        new Error(
          "Browser read-aloud timed out. Choose another voice or use your screen reader.",
        ),
      );
      this.synth?.cancel();
    }, 180000);
    this.readyVoices()
      .then((voices) => {
        if (job.done) return;
        const matching = voices.filter((v) =>
          v.lang?.toLowerCase().startsWith(lang),
        );
        const voice =
          matching.find((v) => v.voiceURI === preferred) ||
          matching.find((v) => v.name.includes("Google")) ||
          matching[0];
        if (!voice)
          throw new Error(
            `No ${lang === "hi" ? "Hindi" : "English"} browser voice is available. Choose a cloud voice or use your screen reader.`,
          );
        job.voice = voice;
        const parts = speechParts(text);
        let index = 0;
        const next = () => {
          if (job.done) return;
          if (index >= parts.length) {
            finish();
            return;
          }
          const u = new this.Utterance(parts[index++]);
          u.lang = voice.lang;
          u.voice = voice;
          u.rate = 1;
          u.onend = next;
          u.onerror = () =>
            finish(
              new Error(
                "The browser voice could not play. Try another voice in Settings or use your screen reader.",
              ),
            );
          try {
            this.synth.speak(u);
          } catch (error) {
            finish(error);
          }
        };
        next();
      })
      .catch(finish);
    return job;
  }
  stop() {
    this.active?.stop();
  }
}

export function browserVoicePreference(language) {
  try {
    return (
      JSON.parse(localStorage.getItem("apni-browser-voices") || "{}")[
        language?.startsWith("hi") ? "hi" : "en"
      ] || ""
    );
  } catch {
    return "";
  }
}

export function setupVoiceChoices(audio, onChange) {
  const output = document.querySelector("#voice-output");
  if (!output) return;
  output.value = audio.usesBrowserVoice() ? "browser" : "cloud";
  const group = document.querySelector("#browser-voice-options");
  const status = document.querySelector("#browser-voice-status");
  try {
    audio.voicePreferences = JSON.parse(
      localStorage.getItem("apni-browser-voices") || "{}",
    );
  } catch {
    audio.voicePreferences = {};
  }
  if (
    !audio.voicePreferences ||
    typeof audio.voicePreferences !== "object" ||
    Array.isArray(audio.voicePreferences)
  )
    audio.voicePreferences = {};
  function refresh() {
    group.hidden = output.value !== "browser";
    const voices = audio.browserVoice.voices();
    for (const language of ["en", "hi"]) {
      const select = document.querySelector("#browser-voice-" + language);
      const preferred = audio.voicePreferences[language] || "";
      select.replaceChildren(new Option("Automatic matching voice", ""));
      for (const voice of voices.filter((v) =>
        v.lang?.toLowerCase().startsWith(language),
      ))
        select.add(
          new Option(voice.name + " (" + voice.lang + ")", voice.voiceURI),
        );
      select.value = [...select.options].some((o) => o.value === preferred)
        ? preferred
        : "";
      select.onchange = () => {
        const preferences = audio.voicePreferences;
        preferences[language] = select.value;
        try {
          localStorage.setItem(
            "apni-browser-voices",
            JSON.stringify(preferences),
          );
        } catch {}
        onChange(output.value);
      };
    }
    status.textContent = !audio.browserVoice.available
      ? "Browser speech is unavailable here. Use cloud voice or your screen reader."
      : !voices.length
        ? "No browser voices loaded yet. A supported voice must be installed or available on this device."
        : "Preview your chosen voice. Quality, network use and offline availability depend on your browser and operating system.";
  }
  output.onchange = () => {
    audio.voiceChoice = output.value;
    audio.cloudLimited = false;
    try {
      localStorage.setItem("apni-voice-output", output.value);
    } catch {}
    onChange(output.value);
    refresh();
  };
  audio.browserVoice.synth?.addEventListener?.("voiceschanged", refresh);
  refresh();
  audio.browserVoice.readyVoices().then(refresh);
}
