"""Local Text-to-Speech via Piper TTS with VHF aircraft radio bandpass filtering."""

from __future__ import annotations

import io
import wave
from pathlib import Path
from typing import Any

import numpy as np
from scipy.signal import butter, sosfilt

from src.config import TTSConfig
from src.model_downloader import ensure_voice_model


class TTSError(RuntimeError):
    """Raised when Piper TTS fails to load or synthesize audio."""


def apply_vhf_radio_effect(
    audio: np.ndarray,
    sample_rate: int,
    lowcut_hz: float = 300.0,
    highcut_hz: float = 3400.0,
    noise_level: float = 0.008,
) -> np.ndarray:
    """Apply a realistic VHF aviation radio effect (300-3400 Hz bandpass + light grit).

    Operates purely on in-memory float32 numpy arrays using ``scipy.signal``.
    """
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    if samples.size == 0:
        return samples

    nyquist = 0.5 * sample_rate
    low = max(20.0, min(lowcut_hz, nyquist * 0.85)) / nyquist
    high = max(low + 0.02, min(highcut_hz, nyquist * 0.95)) / nyquist

    sos = butter(4, [low, high], btype="bandpass", output="sos")
    filtered = sosfilt(sos, samples).astype(np.float32)

    # Subtle soft-clipping compression reminiscent of VHF voice transceivers.
    filtered = np.tanh(filtered * 1.6).astype(np.float32)

    # Add subtle band-limited static bed during transmission if enabled.
    if noise_level > 0.0:
        rng = np.random.default_rng()
        white_noise = rng.normal(0.0, 1.0, size=filtered.shape).astype(np.float32)
        radio_noise = sosfilt(sos, white_noise).astype(np.float32)
        noise_peak = float(np.max(np.abs(radio_noise)))
        if noise_peak > 1e-6:
            radio_noise = (radio_noise / noise_peak) * float(noise_level)
        filtered = filtered + radio_noise

    # Normalize peak to -1.5 dBFS (~0.85) so playback is crisp and never clips.
    peak = float(np.max(np.abs(filtered)))
    if peak > 1e-6:
        filtered = (filtered / peak) * 0.85

    return filtered.astype(np.float32, copy=False)


class LocalTTS:
    """Synthesizes ATC speech locally using Piper TTS and optional VHF radio filtering."""

    def __init__(self, config: TTSConfig, voices_dir: Path) -> None:
        self._config = config
        self._voices_dir = voices_dir
        self._voice: Any = None
        self._sample_rate: int = 22050

    def load(self) -> None:
        """Ensure the configured Piper voice model is downloaded and load it into memory."""
        if self._voice is not None:
            return

        onnx_path, json_path = ensure_voice_model(self._config.voice_name, self._voices_dir)

        try:
            from piper.voice import PiperVoice
        except ImportError as exc:
            raise TTSError(
                "piper-tts is not installed. Run setup.bat or `pip install piper-tts`."
            ) from exc

        try:
            self._voice = PiperVoice.load(str(onnx_path), config_path=str(json_path))
            if hasattr(self._voice, "config") and hasattr(self._voice.config, "sample_rate"):
                self._sample_rate = int(self._voice.config.sample_rate)
        except Exception as exc:
            raise TTSError(f"Failed to load Piper voice '{onnx_path.name}': {exc}") from exc

    def _synthesize_raw_pcm(self, text: str) -> tuple[np.ndarray, int]:
        """Synthesize text into a mono float32 array and sample rate across Piper versions."""
        # Preferred path: synthesize_wav into an in-memory WAV buffer (works in piper-tts 1.2 & 1.3+).
        if hasattr(self._voice, "synthesize_wav"):
            wav_buffer = io.BytesIO()
            with wave.open(wav_buffer, "wb") as wav_out:
                try:
                    # piper-tts 1.3+ supports SynthesisConfig; 1.2 accepts length_scale kwarg.
                    from piper.config import SynthesisConfig  # type: ignore[import-not-found]

                    syn_cfg = SynthesisConfig(length_scale=self._config.length_scale)
                    self._voice.synthesize_wav(text, wav_out, syn_config=syn_cfg)
                except (ImportError, TypeError):
                    try:
                        self._voice.synthesize_wav(
                            text, wav_out, length_scale=self._config.length_scale
                        )
                    except TypeError:
                        self._voice.synthesize_wav(text, wav_out)

            wav_buffer.seek(0)
            with wave.open(wav_buffer, "rb") as wav_in:
                sample_rate = wav_in.getframerate()
                raw_bytes = wav_in.readframes(wav_in.getnframes())
            pcm_int16 = np.frombuffer(raw_bytes, dtype=np.int16)
            return pcm_int16.astype(np.float32) / 32768.0, sample_rate

        # Fallback path: synthesize_stream_raw (older piper-tts 1.2 builds).
        if hasattr(self._voice, "synthesize_stream_raw"):
            chunks = list(self._voice.synthesize_stream_raw(text))
            raw_bytes = b"".join(chunks)
            pcm_int16 = np.frombuffer(raw_bytes, dtype=np.int16)
            return pcm_int16.astype(np.float32) / 32768.0, self._sample_rate

        # Fallback path: synthesize() yielding AudioChunk objects (piper-tts 1.3+).
        if hasattr(self._voice, "synthesize"):
            arrays: list[np.ndarray] = []
            sample_rate = self._sample_rate
            for chunk in self._voice.synthesize(text):
                if hasattr(chunk, "sample_rate"):
                    sample_rate = int(chunk.sample_rate)
                if hasattr(chunk, "audio_float_array"):
                    arrays.append(np.asarray(chunk.audio_float_array, dtype=np.float32))
                elif hasattr(chunk, "audio_int16_bytes"):
                    pcm = np.frombuffer(chunk.audio_int16_bytes, dtype=np.int16)
                    arrays.append(pcm.astype(np.float32) / 32768.0)
            if arrays:
                return np.concatenate(arrays), sample_rate

        raise TTSError("Installed piper-tts version exposes no supported synthesis method.")

    def synthesize(self, text: str) -> tuple[np.ndarray, int]:
        """Generate ATC speech audio (with optional VHF radio filter) from text."""
        cleaned = text.strip()
        if not cleaned:
            return np.zeros(0, dtype=np.float32), self._sample_rate

        if self._voice is None:
            self.load()

        try:
            audio, sample_rate = self._synthesize_raw_pcm(cleaned)
        except TTSError:
            raise
        except Exception as exc:
            raise TTSError(f"Piper TTS synthesis failed: {exc}") from exc

        if self._config.vhf_filter_enabled and audio.size > 0:
            audio = apply_vhf_radio_effect(
                audio,
                sample_rate=sample_rate,
                lowcut_hz=self._config.vhf_lowcut_hz,
                highcut_hz=self._config.vhf_highcut_hz,
                noise_level=self._config.vhf_noise_level,
            )

        return audio, sample_rate
