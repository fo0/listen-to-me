"""TEMPORARY (#577): a spoken text for the README's film, 16 kHz.

    voice.py <out.wav> <speed> <pause> <sentence> [<pause> <sentence>]…     a pause in s ahead of every sentence

Needs piper and its voice en_US-lessac-high. voice.ogg is

    voice.py voice.wav 0.92 0.65 "I press a key and start talking." 0.95 "My words appear right where the cursor is." \
        1.05 "No cloud, it all stays on my computer."
    ffmpeg -i voice.wav -c:a libopus -b:a 24k -application voip voice.ogg"""
import sys, wave
import numpy as np
from piper import PiperVoice, SynthesisConfig
voice = PiperVoice.load("voice/en_US-lessac-high.onnx")
out, speed, rest = sys.argv[1], float(sys.argv[2]), sys.argv[3:]
rate = voice.config.sample_rate
parts, at = [], 0.0
for pause, text in zip(rest[::2], rest[1::2]):
    pcm = b"".join(chunk.audio_int16_bytes for chunk in voice.synthesize(text, SynthesisConfig(length_scale=speed)))
    y = np.frombuffer(pcm, "int16").astype("float32") / 32768
    loud = np.flatnonzero(np.abs(y) > 0.01)
    y = y[max(0, loud[0] - 300):loud[-1] + 900]  # the silence around it is given by the pauses
    at += float(pause)
    print(f"{at:5.2f} .. {at + len(y) / rate:5.2f}  {text}")
    at += len(y) / rate
    parts += [np.zeros(int(float(pause) * rate), "float32"), y]
x = np.concatenate(parts)
n = int(len(x) * 16000 / rate)
k = np.sinc(np.arange(-64, 65) * 2 * 7600 / rate) * np.hanning(129); k /= k.sum()
y = np.interp(np.arange(n) * rate / 16000, np.arange(len(x)), np.convolve(x, k, "same"))
y *= 0.5 / np.abs(y).max()
with wave.open(out, "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
    w.writeframes((y * 32767).astype("int16").tobytes())
print(out, round(n / 16000, 2), "s")
