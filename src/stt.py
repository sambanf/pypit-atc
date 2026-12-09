"""Local Speech-to-Text engine powered by faster-whisper (no external FFmpeg required)."""

from __future__ import annotations

from math import gcd
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

from src.config import STTConfig


class STTError(RuntimeError):
    """Raised when the local Whisper model fails to load or transcribe."""


_WHISPER_SAMPLE_RATE = 16000
_AVIATION_INITIAL_PROMPT = (
    "Air traffic control radio transmission. Callsigns, runways, taxiways, "
    "altimeter, squawk, heading, flight level, cleared for takeoff, hold short, "
    "contact tower, ground, approach, departure, center, roger, wilco."
)


class LocalSTT:
    """Transcribes in-memory PCM float32 audio arrays using faster-whisper."""

    def __init__(self, config: STTConfig, download_root: Path) -> None:
        self._config = config
        self._download_root = download_root
        self._model = None

    def load(self) -> None:
        """Load the faster-whisper model into memory (downloading on first run)."""
        if self._model is not None:
            return

        self._download_root.mkdir(parents=True, exist_ok=True)
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise STTError(
                "faster-whisper is not installed. Run setup.bat or `pip install faster-whisper`."
            ) from exc

        try:
            self._model = WhisperModel(
                self._config.model_size,
                device=self._config.device,
                compute_type=self._config.compute_type,
                download_root=str(self._download_root),
            )
        except Exception as exc:
            raise STTError(
                f"Failed to load faster-whisper model '{self._config.model_size}' "
                f"(device={self._config.device}, compute_type={self._config.compute_type}): {exc}"
            ) from exc

    @staticmethod
    def _ensure_16khz_float32(audio: np.ndarray, sample_rate: int) -> np.ndarray:
        """Convert mono PCM audio to 16 kHz float32 in-memory without FFmpeg."""
        pcm = np.asarray(audio, dtype=np.float32).reshape(-1)
        if sample_rate == _WHISPER_SAMPLE_RATE or pcm.size == 0:
            return pcm
        divisor = gcd(sample_rate, _WHISPER_SAMPLE_RATE)
        up = _WHISPER_SAMPLE_RATE // divisor
        down = sample_rate // divisor
        return resample_poly(pcm, up, down).astype(np.float32, copy=False)

    def transcribe(self, audio: np.ndarray, sample_rate: int = _WHISPER_SAMPLE_RATE) -> str:
        """Transcribe a 1D float32 audio array and return the recognized pilot text."""
        if self._model is None:
            self.load()

        pcm_16k = self._ensure_16khz_float32(audio, sample_rate)
        if pcm_16k.size == 0:
            return ""

        try:
            segments, _info = self._model.transcribe(
                pcm_16k,
                language=self._config.language,
                beam_size=5,
                vad_filter=True,
                initial_prompt=_AVIATION_INITIAL_PROMPT,
            )
            text = " ".join(segment.text.strip() for segment in segments).strip()
            return text
        except Exception as exc:
            raise STTError(f"Speech transcription failed: {exc}") from exc
