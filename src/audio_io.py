"""Push-to-Talk microphone recorder and audio output player via sounddevice & pynput."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import numpy as np
import sounddevice as sd
from pynput import keyboard

from src.config import AudioConfig


class AudioIOError(RuntimeError):
    """Raised when audio capture, playback, or PTT key binding fails."""


_SPECIAL_KEY_ALIASES: dict[str, str] = {
    "right_ctrl": "ctrl_r",
    "rctrl": "ctrl_r",
    "ctrl_r": "ctrl_r",
    "left_ctrl": "ctrl_l",
    "lctrl": "ctrl_l",
    "ctrl_l": "ctrl_l",
    "right_alt": "alt_r",
    "ralt": "alt_r",
    "alt_r": "alt_r",
    "left_alt": "alt_l",
    "lalt": "alt_l",
    "alt_l": "alt_l",
    "right_shift": "shift_r",
    "rshift": "shift_r",
    "shift_r": "shift_r",
    "left_shift": "shift_l",
    "lshift": "shift_l",
    "shift_l": "shift_l",
    "caps_lock": "caps_lock",
    "capslock": "caps_lock",
    "scroll_lock": "scroll_lock",
    "space": "space",
    "tab": "tab",
    "insert": "insert",
    "pause": "pause",
}


def parse_ptt_key(key_name: str) -> keyboard.Key | keyboard.KeyCode:
    """Resolve a human-friendly key name from config.json to a pynput key object."""
    normalized = key_name.strip().lower()
    alias = _SPECIAL_KEY_ALIASES.get(normalized, normalized)

    if hasattr(keyboard.Key, alias):
        return getattr(keyboard.Key, alias)

    if len(normalized) == 1:
        return keyboard.KeyCode.from_char(normalized)

    raise AudioIOError(
        f"Unrecognized PTT key '{key_name}'. Examples: 'right_ctrl', 'caps_lock', 'f8', 'v', 'space'."
    )


def list_audio_devices() -> str:
    """Return a formatted table of available input/output audio devices."""
    devices = sd.query_devices()
    default_in, default_out = sd.default.device
    lines = ["Available Audio Devices:", "-" * 72]
    for idx, dev in enumerate(devices):
        in_ch = dev.get("max_input_channels", 0)
        out_ch = dev.get("max_output_channels", 0)
        if in_ch == 0 and out_ch == 0:
            continue
        tags: list[str] = []
        if in_ch > 0:
            tags.append(f"IN:{in_ch}")
        if out_ch > 0:
            tags.append(f"OUT:{out_ch}")
        if idx == default_in:
            tags.append("DEFAULT_IN")
        if idx == default_out:
            tags.append("DEFAULT_OUT")
        lines.append(f"  [{idx:2d}] {dev['name']} ({', '.join(tags)})")
    lines.append("-" * 72)
    return "\n".join(lines)


class AudioIO:
    """Manages Push-to-Talk microphone capture and speaker playback."""

    def __init__(self, config: AudioConfig, ptt_key: str) -> None:
        self._config = config
        self.ptt_key_name = ptt_key
        self._target_key = parse_ptt_key(ptt_key)
        self._playback_lock = threading.Lock()

    def _keys_match(self, pressed_key: keyboard.Key | keyboard.KeyCode | None) -> bool:
        """Compare a pynput key event against the configured PTT key."""
        if pressed_key is None:
            return False
        if isinstance(self._target_key, keyboard.Key):
            return pressed_key == self._target_key
        if isinstance(pressed_key, keyboard.KeyCode) and pressed_key.char is not None:
            return pressed_key.char.lower() == (self._target_key.char or "").lower()
        return False

    def record_push_to_talk(
        self,
        stop_event: threading.Event | None = None,
        on_ptt_press: Callable[[], None] | None = None,
    ) -> np.ndarray | None:
        """Block until the user holds and releases the PTT key, returning mono float32 audio.

        If ``on_ptt_press`` is provided, it is invoked once immediately when PTT is pressed.
        Returns ``None`` if interrupted via ``stop_event`` or if the press was too short.
        """
        press_event = threading.Event()
        release_event = threading.Event()
        is_pressed = False

        def on_press(key: keyboard.Key | keyboard.KeyCode | None) -> None:
            nonlocal is_pressed
            if not is_pressed and self._keys_match(key):
                is_pressed = True
                press_event.set()

        def on_release(key: keyboard.Key | keyboard.KeyCode | None) -> None:
            nonlocal is_pressed
            if is_pressed and self._keys_match(key):
                is_pressed = False
                release_event.set()

        listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        listener.start()

        try:
            # Wait for PTT press (polling lightly so Ctrl+C / stop_event stays responsive).
            while not press_event.wait(timeout=0.1):
                if stop_event is not None and stop_event.is_set():
                    return None

            print(f"[PTT] Transmitting... (hold [{self.ptt_key_name}], release to send)", flush=True)
            if on_ptt_press is not None:
                on_ptt_press()
            chunks: list[np.ndarray] = []

            def audio_callback(
                indata: np.ndarray,
                _frames: int,
                _time_info: Any,
                status: sd.CallbackFlags,
            ) -> None:
                if status:
                    pass
                chunks.append(indata.copy())

            start_time = time.monotonic()
            try:
                with sd.InputStream(
                    samplerate=self._config.sample_rate,
                    channels=1,
                    dtype="float32",
                    device=self._config.input_device,
                    callback=audio_callback,
                ):
                    while not release_event.wait(timeout=0.05):
                        if stop_event is not None and stop_event.is_set():
                            return None
                        elapsed = time.monotonic() - start_time
                        if elapsed >= self._config.max_recording_seconds:
                            print(
                                f"[PTT] Max recording duration ({self._config.max_recording_seconds:.0f}s) reached.",
                                flush=True,
                            )
                            break
            except Exception as exc:
                raise AudioIOError(
                    f"Failed to open microphone (device={self._config.input_device!r}): {exc}. "
                    "Run with --list-devices to inspect available microphones."
                ) from exc

            duration = time.monotonic() - start_time
            if not chunks or duration < self._config.min_recording_seconds:
                print(
                    f"[PTT] Ignored short key press ({duration:.2f}s < {self._config.min_recording_seconds:.2f}s).",
                    flush=True,
                )
                return None

            audio = np.concatenate(chunks, axis=0).reshape(-1).astype(np.float32, copy=False)
            print(f"[PTT] Captured {duration:.2f}s of audio.", flush=True)
            return audio
        finally:
            listener.stop()

    def play_audio(self, samples: np.ndarray, sample_rate: int) -> None:
        """Play a mono float32 numpy array through the configured output device."""
        if samples.size == 0:
            return

        audio = np.asarray(samples, dtype=np.float32)
        if audio.ndim > 1:
            audio = audio.reshape(-1)

        with self._playback_lock:
            try:
                sd.play(audio, samplerate=sample_rate, device=self._config.output_device)
                sd.wait()
            except Exception as exc:
                raise AudioIOError(
                    f"Failed to play audio (device={self._config.output_device!r}): {exc}. "
                    "Run with --list-devices to inspect available output devices."
                ) from exc
