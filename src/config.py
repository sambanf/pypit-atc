"""Configuration loader and validator for PypitATC."""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.json"
EXAMPLE_CONFIG_PATH = PROJECT_ROOT / "config.example.json"


class ConfigError(ValueError):
    """Raised when configuration values are invalid or unreadable."""


@dataclass(slots=True)
class AudioConfig:
    """Microphone capture and speaker playback settings."""

    input_device: int | str | None = None
    output_device: int | str | None = None
    sample_rate: int = 16000
    min_recording_seconds: float = 0.4
    max_recording_seconds: float = 30.0


@dataclass(slots=True)
class STTConfig:
    """Local Speech-to-Text (faster-whisper) settings."""

    model_size: str = "base.en"
    device: str = "auto"
    compute_type: str = "int8"
    language: str = "en"
    download_root: str = "models/whisper"


@dataclass(slots=True)
class LLMConfig:
    """Local Ollama ATC brain settings."""

    ollama_url: str = "http://localhost:11434/api/chat"
    model: str = "qwen2.5:1.5b"
    timeout_seconds: int = 60
    temperature: float = 0.3
    max_history_turns: int = 8
    phraseology: str = "FAA"


@dataclass(slots=True)
class TTSConfig:
    """Local Piper TTS (with Windows SAPI5 fallback) and VHF radio audio effect settings."""

    backend: str = "auto"
    voice_name: str = "en_US-lessac-medium"
    voices_dir: str = "voices"
    sapi_voice: str | None = None
    length_scale: float = 0.95
    vhf_filter_enabled: bool = True
    vhf_lowcut_hz: float = 300.0
    vhf_highcut_hz: float = 3400.0
    vhf_noise_level: float = 0.008


@dataclass(slots=True)
class SimConnectConfig:
    """MSFS 2024 SimConnect telemetry settings."""

    poll_timeout_seconds: float = 2.0
    mock_mode: bool = False


@dataclass(slots=True)
class AppConfig:
    """Top-level PypitATC application configuration."""

    ptt_key: str = "right_ctrl"
    aircraft_callsign: str = "N172SP"
    audio: AudioConfig = field(default_factory=AudioConfig)
    stt: STTConfig = field(default_factory=STTConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    tts: TTSConfig = field(default_factory=TTSConfig)
    simconnect: SimConnectConfig = field(default_factory=SimConnectConfig)

    def resolve_path(self, relative_or_absolute: str) -> Path:
        """Resolve a configured path relative to the repository root."""
        path = Path(relative_or_absolute)
        if path.is_absolute():
            return path
        return PROJECT_ROOT / path


def _merge_section(defaults: dict[str, Any], overrides: Any, section_name: str) -> dict[str, Any]:
    """Merge a JSON section into defaults, validating that it is a mapping."""
    if overrides is None:
        return dict(defaults)
    if not isinstance(overrides, dict):
        raise ConfigError(f"Config section '{section_name}' must be a JSON object.")
    merged = dict(defaults)
    for key, value in overrides.items():
        if key in merged:
            merged[key] = value
    return merged


def _validate_config(cfg: AppConfig) -> None:
    """Validate critical configuration constraints."""
    if not cfg.ptt_key or not isinstance(cfg.ptt_key, str):
        raise ConfigError("'ptt_key' must be a non-empty string (e.g., 'right_ctrl', 'v', 'f8').")

    if cfg.audio.sample_rate not in (8000, 16000, 22050, 44100, 48000):
        raise ConfigError(
            f"Unsupported audio.sample_rate={cfg.audio.sample_rate}. Recommended value is 16000."
        )
    if cfg.audio.min_recording_seconds <= 0:
        raise ConfigError("audio.min_recording_seconds must be greater than 0.")
    if cfg.audio.max_recording_seconds <= cfg.audio.min_recording_seconds:
        raise ConfigError("audio.max_recording_seconds must be greater than min_recording_seconds.")

    if not cfg.llm.ollama_url.startswith(("http://", "https://")):
        raise ConfigError("llm.ollama_url must start with 'http://' or 'https://'.")
    if not cfg.llm.model:
        raise ConfigError("llm.model must be a non-empty Ollama model name (e.g., 'qwen2.5:3b').")
    if not (1 <= cfg.llm.max_history_turns <= 30):
        raise ConfigError("llm.max_history_turns must be between 1 and 30.")
    if cfg.llm.phraseology.upper() not in ("FAA", "ICAO"):
        raise ConfigError("llm.phraseology must be either 'FAA' or 'ICAO'.")
    cfg.llm.phraseology = cfg.llm.phraseology.upper()

    if not (0.0 <= cfg.llm.temperature <= 2.0):
        raise ConfigError("llm.temperature must be between 0.0 and 2.0.")

    if cfg.tts.backend.lower() not in ("auto", "piper", "windows"):
        raise ConfigError("tts.backend must be 'auto', 'piper', or 'windows'.")
    cfg.tts.backend = cfg.tts.backend.lower()
    if cfg.tts.vhf_lowcut_hz <= 0 or cfg.tts.vhf_highcut_hz <= cfg.tts.vhf_lowcut_hz:
        raise ConfigError("tts.vhf_lowcut_hz must be > 0 and < tts.vhf_highcut_hz.")
    if not (0.0 <= cfg.tts.vhf_noise_level <= 0.25):
        raise ConfigError("tts.vhf_noise_level must be between 0.0 and 0.25.")


def load_config(config_path: str | Path | None = None) -> AppConfig:
    """Load and validate configuration from JSON.

    If ``config.json`` does not exist at the default path and ``config.example.json``
    is present, it is automatically copied to ``config.json`` on first run.
    """
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH

    if not path.exists():
        if config_path is None and EXAMPLE_CONFIG_PATH.exists():
            shutil.copy2(EXAMPLE_CONFIG_PATH, path)
        else:
            raise ConfigError(
                f"Configuration file not found: {path}. "
                f"Copy '{EXAMPLE_CONFIG_PATH.name}' to '{DEFAULT_CONFIG_PATH.name}' to get started."
            )

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in {path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigError(f"Configuration root in {path} must be a JSON object.")

    audio_defaults = asdict(AudioConfig())
    stt_defaults = asdict(STTConfig())
    llm_defaults = asdict(LLMConfig())
    tts_defaults = asdict(TTSConfig())
    sim_defaults = asdict(SimConnectConfig())

    cfg = AppConfig(
        ptt_key=str(raw.get("ptt_key", "right_ctrl")).strip(),
        aircraft_callsign=str(raw.get("aircraft_callsign", "N172SP")).strip() or "N172SP",
        audio=AudioConfig(**_merge_section(audio_defaults, raw.get("audio"), "audio")),
        stt=STTConfig(**_merge_section(stt_defaults, raw.get("stt"), "stt")),
        llm=LLMConfig(**_merge_section(llm_defaults, raw.get("llm"), "llm")),
        tts=TTSConfig(**_merge_section(tts_defaults, raw.get("tts"), "tts")),
        simconnect=SimConnectConfig(
            **_merge_section(sim_defaults, raw.get("simconnect"), "simconnect")
        ),
    )

    _validate_config(cfg)
    return cfg


def save_config(cfg: AppConfig, config_path: str | Path | None = None) -> Path:
    """Validate and write ``AppConfig`` to JSON, returning the saved path."""
    _validate_config(cfg)
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    payload = asdict(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path
