import numpy as np


class Transcriber:
    def __init__(self, cfg, log):
        from faster_whisper import WhisperModel

        self.cfg = cfg
        log(f"loading whisper {cfg['model']}")
        try:
            self.model = WhisperModel(cfg["model"], device=cfg["device"], compute_type=cfg["compute_type"])
            self._warmup()
        except Exception as e:
            if cfg["device"] == "cpu":
                raise
            log(f"GPU not usable ({e}), falling back to CPU. A smaller model is faster there, see speech_to_text.model")
            self.model = WhisperModel(cfg["model"], device="cpu", compute_type=cfg["compute_type"])

    def _warmup(self):
        segments, _ = self.model.transcribe(np.zeros(16000, np.float32), beam_size=1)
        list(segments)

    def transcribe(self, audio):
        segments, _ = self.model.transcribe(
            audio,
            beam_size=self.cfg["beam_size"],
            language=self.cfg["language"] or None,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        return " ".join(s.text.strip() for s in segments).strip()
