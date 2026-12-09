"""Local Text-to-Speech via Piper TTS (with Windows SAPI5 fallback) and VHF radio filter."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

import numpy as np
from scipy.signal import butter, sosfilt

from src.config import TTSConfig
from src.model_downloader import ensure_voice_model


class TTSError(RuntimeError):
    """Raised when local TTS fails to load or synthesize audio."""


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


def _decode_wav_bytes(wav_bytes: bytes) -> tuple[np.ndarray, int]:
    """Decode in-memory PCM WAV bytes into a mono float32 numpy array and sample rate."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wav_in:
        sample_rate = wav_in.getframerate()
        channels = wav_in.getnchannels()
        sampwidth = wav_in.getsampwidth()
        raw_bytes = wav_in.readframes(wav_in.getnframes())

    if sampwidth == 2:
        pcm = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 1:
        pcm = (np.frombuffer(raw_bytes, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise TTSError(f"Unsupported WAV sample width: {sampwidth} bytes.")

    if channels > 1:
        pcm = pcm.reshape(-1, channels).mean(axis=1)

    return pcm.astype(np.float32, copy=False), sample_rate


def _synthesize_windows_sapi(
    text: str,
    sapi_voice: str | None = None,
    length_scale: float = 0.95,
) -> tuple[np.ndarray, int]:
    """Synthesize speech offline using Windows' built-in signed System.Speech SAPI5 engine."""
    if sys.platform != "win32":
        raise TTSError("Windows SAPI5 TTS fallback is only available on Windows.")

    # Map Piper-like length_scale (<1.0 faster, >1.0 slower) onto SAPI5 Rate (-10..10).
    rate = int(round((1.0 - length_scale) * 10.0))
    rate = max(-5, min(5, rate))

    ps_script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "if ($env:PYPIT_SAPI_VOICE) { try { $s.SelectVoice($env:PYPIT_SAPI_VOICE) } catch {} }; "
        "$s.Rate = [int]$env:PYPIT_SAPI_RATE; "
        "$ms = New-Object System.IO.MemoryStream; "
        "$s.SetOutputToWaveStream($ms); "
        "$s.Speak($env:PYPIT_TTS_TEXT); "
        "$s.Dispose(); "
        "$bytes = $ms.ToArray(); "
        "[Console]::OpenStandardOutput().Write($bytes, 0, $bytes.Length)"
    )

    env = os.environ.copy()
    env["PYPIT_TTS_TEXT"] = text
    env["PYPIT_SAPI_VOICE"] = sapi_voice or ""
    env["PYPIT_SAPI_RATE"] = str(rate)

    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            env=env,
            timeout=30,
            check=False,
        )
    except Exception as exc:
        raise TTSError(f"Windows SAPI5 synthesis failed to start: {exc}") from exc

    if proc.returncode != 0 or not proc.stdout:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise TTSError(f"Windows SAPI5 synthesis failed: {err or 'empty audio output'}")

    return _decode_wav_bytes(proc.stdout)


class LocalTTS:
    """Synthesizes ATC speech locally using Piper TTS (or Windows SAPI5 fallback) + VHF filter."""

    def __init__(self, config: TTSConfig, voices_dir: Path) -> None:
        self._config = config
        self._voices_dir = voices_dir
        self._voice: Any = None
        self._sample_rate: int = 22050
        self._active_backend: str = config.backend

    @property
    def active_backend(self) -> str:
        """Return the currently active TTS backend ('piper' or 'windows')."""
        return self._active_backend

    def load(self) -> None:
        """Prepare the configured TTS backend (with automatic Windows SAPI5 fallback)."""
        if self._config.backend == "windows":
            self._active_backend = "windows"
            return

        if self._voice is not None:
            self._active_backend = "piper"
            return

        try:
            onnx_path, json_path = ensure_voice_model(self._config.voice_name, self._voices_dir)
            from piper.voice import PiperVoice

            self._voice = PiperVoice.load(str(onnx_path), config_path=str(json_path))
            if hasattr(self._voice, "config") and hasattr(self._voice.config, "sample_rate"):
                self._sample_rate = int(self._voice.config.sample_rate)
            self._active_backend = "piper"
        except Exception as exc:
            if self._config.backend == "auto" and sys.platform == "win32":
                print(
                    f"[TTS] Piper TTS unavailable ({exc}). "
                    "Falling back to built-in Windows SAPI5 voice.",
                    flush=True,
                )
                self._active_backend = "windows"
                self._voice = None
                return
            raise TTSError(f"Failed to load Piper voice '{self._config.voice_name}': {exc}") from exc

    def _synthesize_piper_pcm(self, text: str) -> tuple[np.ndarray, int]:
        """Synthesize text into a mono float32 array and sample rate across Piper versions."""
        if hasattr(self._voice, "synthesize_wav"):
            wav_buffer = io.BytesIO()
            with wave.open(wav_buffer, "wb") as wav_out:
                try:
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
            return _decode_wav_bytes(wav_buffer.getvalue())

        if hasattr(self._voice, "synthesize_stream_raw"):
            chunks = list(self._voice.synthesize_stream_raw(text))
            raw_bytes = b"".join(chunks)
            pcm_int16 = np.frombuffer(raw_bytes, dtype=np.int16)
            return pcm_int16.astype(np.float32) / 32768.0, self._sample_rate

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

        if self._active_backend == "auto":
            self.load()

        audio: np.ndarray
        sample_rate: int

        if self._active_backend == "windows":
            audio, sample_rate = _synthesize_windows_sapi(
                cleaned,
                sapi_voice=self._config.sapi_voice,
                length_scale=self._config.length_scale,
            )
        else:
            if self._voice is None:
                self.load()
            if self._active_backend == "windows":
                audio, sample_rate = _synthesize_windows_sapi(
                    cleaned,
                    sapi_voice=self._config.sapi_voice,
                    length_scale=self._config.length_scale,
                )
            else:
                try:
                    audio, sample_rate = self._synthesize_piper_pcm(cleaned)
                except Exception as exc:
                    # Piper often imports espeakbridge lazily on first synthesis call.
                    if self._config.backend == "auto" and sys.platform == "win32":
                        print(
                            f"[TTS] Piper TTS synthesis blocked/failed ({exc}). "
                            "Switching to built-in Windows SAPI5 voice.",
                            flush=True,
                        )
                        self._active_backend = "windows"
                        self._voice = None
                        audio, sample_rate = _synthesize_windows_sapi(
                            cleaned,
                            sapi_voice=self._config.sapi_voice,
                            length_scale=self._config.length_scale,
                        )
                    else:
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
