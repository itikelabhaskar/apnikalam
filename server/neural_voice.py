"""Pinned, local CPU speech synthesis. eSpeak supplies phonemes only."""

from collections import OrderedDict
import hashlib
import io
import json
import logging
from pathlib import Path
import re
import subprocess
import tempfile
import textwrap
import threading
import time
import urllib.request
import wave

MANIFEST = json.loads(
    Path(__file__).with_name("voice_manifest.json").read_text(encoding="utf-8")
)
LANGUAGES = tuple(MANIFEST["voices"])
SAMPLE_RATE = 24000
MAX_TOKENS = 510
MAX_TEXT = 20000
MIN_SPEED = 0.7
MAX_SPEED = 1.5
PROBES = {"en": "Ready to write.", "hi": "अपनी कलम तैयार है।"}
LOGGER = logging.getLogger(__name__)

# eSpeak CLI omits punctuation from its IPA output. Keep it for Kokoro's prosody
# and keep decimal and thousands separators attached to their numbers.
PAUSES = re.compile(r"((?<!\d)[,;:.]|[,;:.](?!\d)|[!?…—।॥\n]+)")
# Kokoro v1 uses single vocabulary entries for these tied IPA sounds.
IPA_TO_KOKORO = {
    "a͡ɪ": "I",
    "a͡ʊ": "W",
    "e͡ɪ": "A",
    "o͡ʊ": "O",
    "ə͡ʊ": "Q",
    "ɔ͡ɪ": "Y",
    "d͡ʒ": "ʤ",
    "d͡z": "ʣ",
    "t͡ʃ": "ʧ",
    "t͡s": "ʦ",
}


class SpeechInputError(ValueError):
    pass


class VoiceUnavailable(RuntimeError):
    def __init__(self, status):
        super().__init__(status["detail"])
        self.status = status


class VoiceBusy(RuntimeError):
    pass


def ensure_artifact(cache, artifact):
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / artifact["name"]
    expected_size = artifact["bytes"]
    try:
        with target.open("rb") as source:
            if (
                target.stat().st_size == expected_size
                and hashlib.file_digest(source, "sha256").hexdigest()
                == artifact["sha256"]
            ):
                return target
    except FileNotFoundError:
        pass

    digest = hashlib.sha256()
    received = 0
    deadline = time.monotonic() + 75
    with tempfile.NamedTemporaryFile(dir=cache, suffix=".part", delete=False) as part:
        temporary = Path(part.name)
    try:
        with (
            urllib.request.urlopen(artifact["url"], timeout=12) as source,
            temporary.open("wb") as output,
        ):
            while chunk := source.read1(256 * 1024):
                if time.monotonic() > deadline:
                    raise TimeoutError("Voice artifact download timed out")
                received += len(chunk)
                if received > expected_size:
                    raise RuntimeError("Voice artifact size mismatch")
                digest.update(chunk)
                output.write(chunk)
        if received != expected_size or digest.hexdigest() != artifact["sha256"]:
            raise RuntimeError("Voice artifact checksum mismatch")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def phonemize(text, language, deadline):
    pieces = PAUSES.split(text)
    for index, piece in enumerate(pieces):
        if index % 2:
            yield piece.translate(str.maketrans("।॥\n", "...")) + " "
            continue
        phrases = textwrap.wrap(piece, width=800, replace_whitespace=False)
        for phrase_index, phrase in enumerate(phrases):
            if phrase_index:
                yield " "
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Voice request timed out")
            proc = subprocess.run(
                ["espeak-ng", "-q", "--ipa=2", "-b", "1", "-v", language, "--stdin"],
                input=phrase.encode("utf-8"),
                check=True,
                capture_output=True,
                timeout=min(remaining, 8),
            )
            ipa = " ".join(proc.stdout.decode("utf-8").split())
            for original, replacement in IPA_TO_KOKORO.items():
                ipa = ipa.replace(original, replacement)
            ipa = re.sub(r"\([a-z-]+\)", "", ipa.replace("͡", ""))
            if language == "en-us":
                # Align eSpeak 1.51 vowel length and rhotic forms to Kokoro English.
                ipa = ipa.replace("ɜː", "ɜɹ").replace("ɑːɹ", "ɑɹ").replace("ː", "")
                ipa = ipa.translate(str.maketrans("ɐoɾʔ", "əɔTt"))
            else:
                # eSpeak 1.51 uses an ASCII stop marker for the Hindi retroflex flap.
                ipa = ipa.replace("r.", "ɽ")
            yield ipa


def phoneme_chunks(ipa):
    while len(ipa) > MAX_TOKENS:
        window = ipa[: MAX_TOKENS + 1]
        boundary = max(window.rfind(p) + 1 for p in ".?!;:")
        if boundary < MAX_TOKENS // 2 or boundary > MAX_TOKENS:
            boundary = window.rfind(" ")
        if boundary < 1:
            boundary = MAX_TOKENS
        yield ipa[:boundary].strip()
        ipa = ipa[boundary:].lstrip()
    if ipa:
        yield ipa


class Kokoro:
    def __init__(self, model_path, config_path):
        import numpy as np
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = ort.InferenceSession(
            str(model_path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self.np = np
        self.vocab = json.loads(config_path.read_text(encoding="utf-8"))["vocab"]

    def voice(self, style_path, language):
        styles = self.np.fromfile(style_path, dtype="<f4").reshape((-1, 1, 256))

        def render(text, speed):
            return self.render(text, speed, language, styles)

        return render

    def render(self, text, speed, language, styles):
        deadline = time.monotonic() + 65
        ipa = "".join(phonemize(text, language, deadline))
        ipa = " ".join("".join(p for p in ipa if p in self.vocab).split())
        # Punctuation and stress without any recognizable sound cannot speak.
        if not any(p.isalpha() and p not in "ˈˌːʰʲ" for p in ipa):
            raise SpeechInputError("No speakable text for this voice")
        np = self.np
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as output:
            output.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            for chunk in phoneme_chunks(ipa):
                if time.monotonic() > deadline:
                    raise TimeoutError("Voice request timed out")
                ids = [self.vocab[p] for p in chunk]
                audio = self.session.run(
                    None,
                    {
                        "input_ids": np.array([[0, *ids, 0]], dtype=np.int64),
                        "style": styles[len(ids)],
                        "speed": np.array([speed], dtype=np.float32),
                    },
                )[0].reshape(-1)
                if not audio.size or not np.isfinite(audio).all() or not np.any(audio):
                    raise RuntimeError("Neural voice produced invalid audio")
                if output.tell() > 0:
                    output.writeframesraw(b"\0" * (SAMPLE_RATE // 8 * 2))
                pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
                output.writeframesraw(pcm.tobytes())
        return buffer.getvalue()


class VoiceService:
    def __init__(
        self, cache, *, attempts=3, retry_delay=2, cache_bytes=2 * 1024 * 1024
    ):
        self._cache_dir = cache / "neural-voice" / MANIFEST["revision"]
        self._attempts = attempts
        self._retry_delay = retry_delay
        self._cache_limit = cache_bytes
        self._states = {lang: {"state": "preparing"} for lang in LANGUAGES}
        self._voices = {}
        self._engine = None
        self._worker = None
        self._lock = threading.Lock()
        self._slot = threading.BoundedSemaphore(1)
        self._cache = OrderedDict()
        self._cache_size = 0

    def health(self):
        with self._lock:
            languages = {
                lang: {**state, "voice": MANIFEST["voices"][lang]["id"]}
                for lang, state in self._states.items()
            }
        return {
            **languages["en"],
            "engine": MANIFEST["name"],
            "revision": MANIFEST["revision"],
            "supportedLanguages": list(languages),
            "languages": languages,
        }

    def start_preparation(self):
        with self._lock:
            pending = [lang for lang in LANGUAGES if lang not in self._voices]
            if self._worker is not None or not pending:
                return None
            for lang in pending:
                self._states[lang] = {"state": "preparing", "attempt": 1}
            worker = threading.Thread(
                target=self._prepare, args=(pending,), daemon=True, name="prepare-voice"
            )
            self._worker = worker
            try:
                worker.start()
            except RuntimeError:
                self._worker = None
                for lang in pending:
                    self._states[lang] = {
                        "state": "error",
                        "detail": "Could not start voice preparation.",
                    }
                return None
            return worker

    def _prepare(self, languages):
        try:
            for lang in languages:
                started = time.monotonic()
                for attempt in range(1, self._attempts + 1):
                    with self._lock:
                        self._states[lang] = {"state": "preparing", "attempt": attempt}
                    try:
                        render = self._load_voice(lang)
                    except Exception as ex:
                        LOGGER.warning("Voice setup for %s failed: %s", lang, ex)
                        if attempt < self._attempts:
                            time.sleep(self._retry_delay * attempt)
                    else:
                        with self._lock:
                            self._voices[lang] = render
                            self._states[lang] = {
                                "state": "ready",
                                "prepareSeconds": round(time.monotonic() - started, 3),
                            }
                        break
                else:
                    with self._lock:
                        self._states[lang] = {
                            "state": "error",
                            "detail": "Could not prepare the local voice. Retry speech setup.",
                        }
        finally:
            with self._lock:
                self._worker = None

    def _load_voice(self, language):
        if self._engine is None:
            config = ensure_artifact(self._cache_dir, MANIFEST["config"])
            model = ensure_artifact(self._cache_dir, MANIFEST["model"])
            self._engine = Kokoro(model, config)
        voice = MANIFEST["voices"][language]
        style = ensure_artifact(self._cache_dir, voice["artifact"])
        render = self._engine.voice(style, voice["phonemeLanguage"])
        render(PROBES[language], 1.0)
        return render

    def synthesize(self, text, language, speed):
        voice = MANIFEST["voices"][language]
        state_key = (
            MANIFEST["model"]["sha256"],
            MANIFEST["config"]["sha256"],
            voice["artifact"]["sha256"],
            voice["id"],
            language,
            speed,
            hashlib.sha256(text.encode("utf-8")).digest(),
        )
        with self._lock:
            render = self._voices.get(language)
            if render is None:
                state = self._states[language]
                raise VoiceUnavailable(
                    {
                        "detail": "The local voice is preparing.",
                        **state,
                        "language": language,
                        "engine": MANIFEST["name"],
                    }
                )
            cached = self._cache.get(state_key)
            if cached is not None:
                self._cache.move_to_end(state_key)
                return cached
            if not self._slot.acquire(blocking=False):
                raise VoiceBusy
        try:
            audio = render(text, speed)
            with self._lock:
                if len(audio) <= min(self._cache_limit, 384 * 1024):
                    while self._cache_size + len(audio) > self._cache_limit:
                        _, evicted = self._cache.popitem(last=False)
                        self._cache_size -= len(evicted)
                    self._cache[state_key] = audio
                    self._cache_size += len(audio)
            return audio
        except SpeechInputError:
            raise
        except Exception as ex:
            # Inference errors may come from a particular segment. Keep the
            # warmed model usable and omit exception details that may contain text.
            LOGGER.warning(
                "Local %s voice could not render audio (%s)",
                language,
                type(ex).__name__,
            )
            raise VoiceUnavailable(
                {
                    "state": "error",
                    "detail": "Could not synthesize this segment.",
                    "language": language,
                    "engine": MANIFEST["name"],
                }
            ) from ex
        finally:
            self._slot.release()
