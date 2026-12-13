import numpy as np
import sounddevice as sd

RATE = 16000


class Recording:
    """One microphone capture, from creation until stop()."""

    def __init__(self, device=None):
        self.chunks = []
        try:
            self.rate = RATE
            self.stream = self._open(device)
        except sd.PortAudioError:
            self.rate = int(sd.query_devices(device, "input")["default_samplerate"])
            self.stream = self._open(device)
        self.stream.start()

    def _open(self, device):
        return sd.InputStream(samplerate=self.rate, channels=1, dtype="float32",
                              device=device, callback=self._callback)

    def _callback(self, indata, frames, time, status):
        self.chunks.append(indata[:, 0].copy())

    def stop(self):
        self.stream.stop()
        self.stream.close()
        audio = np.concatenate(self.chunks) if self.chunks else np.zeros(0, np.float32)
        return resample(audio, self.rate)


def resample(audio, rate):
    if rate == RATE or len(audio) == 0:
        return audio
    n = int(len(audio) * RATE / rate)
    return np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)


def beep(rising, volume):
    rate = 44100
    parts = []
    for freq in ((660, 880) if rising else (880, 660)):
        t = np.arange(int(rate * 0.06)) / rate
        fade = np.minimum(1.0, np.minimum(t, t[::-1]) / 0.01)
        parts.append(np.sin(2 * np.pi * freq * t) * fade)
    try:
        sd.play((np.concatenate(parts) * volume).astype(np.float32), rate)
    except sd.PortAudioError:
        pass
