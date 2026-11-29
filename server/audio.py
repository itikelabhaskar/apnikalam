import array
import io
import math
import wave


def validate_wav(data):
    if not 44 <= len(data) <= 5 * 1024 * 1024:
        raise ValueError("रिकॉर्डिंग की सीमा 5 MiB है")
    try:
        with wave.open(io.BytesIO(data), "rb") as f:
            if (
                f.getnchannels() != 1
                or f.getsampwidth() != 2
                or not 8000 <= f.getframerate() <= 96000
                or f.getcomptype() != "NONE"
            ):
                raise ValueError("mono 16-bit PCM WAV चाहिए")
            rate = f.getframerate()
            n = f.getnframes()
            frames = f.readframes(n)
        if len(frames) != n * 2 or not 0.15 <= n / rate <= 25.1:
            raise ValueError("रिकॉर्डिंग 0.15 से 25 सेकंड की होनी चाहिए")
        samples = array.array("h", frames)
        rms = math.sqrt(sum(x * x for x in samples) / len(samples))
        if rms < 40:
            raise ValueError("आवाज़ सुनाई नहीं दी। माइक पास लाकर फिर बोलें")
        if sum(abs(x) > 32000 for x in samples) / len(samples) > 0.02:
            raise ValueError("आवाज़ फट रही है। माइक थोड़ा दूर करें")
        return {"seconds": n / rate, "sampleRate": rate, "rms": round(rms, 1)}
    except (wave.Error, EOFError) as ex:
        raise ValueError("यह WAV रिकॉर्डिंग नहीं है") from ex
