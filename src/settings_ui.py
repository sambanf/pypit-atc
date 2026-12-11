"""Desktop Settings UI for configuring all PypitATC config.json options."""

from __future__ import annotations

import argparse
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import urlparse

import requests

from src import __version__
from src.audio_io import AudioIOError, parse_ptt_key
from src.config import (
    DEFAULT_CONFIG_PATH,
    AppConfig,
    AudioConfig,
    ConfigError,
    LLMConfig,
    SimConnectConfig,
    STTConfig,
    TTSConfig,
    load_config,
    save_config,
)

# Dark cockpit-inspired palette.
_BG = "#141920"
_SURFACE = "#1c232d"
_INPUT_BG = "#10151c"
_BORDER = "#2d3748"
_FG = "#e6edf3"
_MUTED = "#8b98a9"
_ACCENT = "#38bdf8"
_ACCENT_HOVER = "#0ea5e9"
_SUCCESS = "#238636"
_SUCCESS_HOVER = "#2ea043"
_WARN = "#d29922"
_DANGER = "#da3633"
_OK_TEXT = "#3fb950"
_WARN_TEXT = "#e3b341"
_ERR_TEXT = "#f85149"

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_ICON_PATH = _PROJECT_ROOT / "installer" / "pypit_atc.ico"
_LOGO_PNG_PATH = _PROJECT_ROOT / "installer" / "pypit_atc_logo.png"
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

_DEFAULT_AUDIO_LABEL = "(System Default)"
_DEFAULT_SAPI_LABEL = "(System Default)"

_COMMON_PTT_KEYS = [
    "right_ctrl",
    "left_ctrl",
    "right_alt",
    "left_alt",
    "right_shift",
    "caps_lock",
    "scroll_lock",
    "space",
    "f8",
    "f9",
    "f10",
    "f12",
    "v",
]

_TK_KEYSYM_TO_PTT: dict[str, str] = {
    "Control_R": "right_ctrl",
    "Control_L": "left_ctrl",
    "Alt_R": "right_alt",
    "Alt_L": "left_alt",
    "Shift_R": "right_shift",
    "Shift_L": "left_shift",
    "Caps_Lock": "caps_lock",
    "Scroll_Lock": "scroll_lock",
    "space": "space",
    "Tab": "tab",
    "Insert": "insert",
    "Pause": "pause",
}

_WHISPER_MODELS = [
    "tiny.en",
    "base.en",
    "small.en",
    "medium.en",
    "tiny",
    "base",
    "small",
    "medium",
    "large-v3",
]

_SAMPLE_RATES = ["8000", "16000", "22050", "44100", "48000"]
_STT_DEVICES = ["auto", "cpu", "cuda"]
_COMPUTE_TYPES = ["int8", "int8_float16", "float16", "float32"]
_PHRASEOLOGIES = ["FAA", "ICAO"]
_TTS_BACKENDS = ["auto", "piper", "windows"]
_SUGGESTED_LLM_MODELS = ["qwen2.5:1.5b", "qwen2.5:3b", "llama3.2:3b", "mistral:7b"]


def _query_audio_devices() -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """Return (input_devices, output_devices) as lists of (index, label)."""
    inputs: list[tuple[int, str]] = []
    outputs: list[tuple[int, str]] = []
    try:
        import sounddevice as sd

        devices = sd.query_devices()
        default_in, default_out = sd.default.device
        for idx, dev in enumerate(devices):
            name = str(dev.get("name", f"Device {idx}")).strip()
            if dev.get("max_input_channels", 0) > 0:
                suffix = " [Default]" if idx == default_in else ""
                inputs.append((idx, f"[{idx}] {name}{suffix}"))
            if dev.get("max_output_channels", 0) > 0:
                suffix = " [Default]" if idx == default_out else ""
                outputs.append((idx, f"[{idx}] {name}{suffix}"))
    except Exception:
        pass
    return inputs, outputs


def _check_ollama_status(ollama_url: str) -> tuple[bool, list[str]]:
    """Return (is_reachable, installed_model_names) from Ollama /api/tags."""
    try:
        parsed = urlparse(ollama_url.strip())
        if not parsed.scheme or not parsed.netloc:
            return False, []
        tags_url = f"{parsed.scheme}://{parsed.netloc}/api/tags"
        resp = requests.get(tags_url, timeout=2.5)
        resp.raise_for_status()
        payload = resp.json()
        models = [
            str(m.get("name", "")).strip()
            for m in payload.get("models", [])
            if m.get("name")
        ]
        return True, models
    except Exception:
        return False, []


def _query_ollama_models(ollama_url: str) -> list[str]:
    """Fetch locally installed Ollama model names from /api/tags."""
    _, models = _check_ollama_status(ollama_url)
    return models


def _is_msfs_running() -> bool:
    """Return True if Microsoft Flight Simulator 2024 (or 2020) process is running."""
    if sys.platform != "win32":
        return False
    for image_name in ("FlightSimulator2024.exe", "FlightSimulator.exe"):
        try:
            proc = subprocess.run(
                ["tasklist", "/NH", "/FI", f"IMAGENAME eq {image_name}"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
                creationflags=_NO_WINDOW,
            )
            if proc.returncode == 0 and image_name.lower() in proc.stdout.lower():
                return True
        except Exception:
            pass
    return False


def _model_is_installed(requested: str, installed: list[str]) -> bool:
    """Match requested Ollama model name against installed tags."""
    req = requested.strip().lower()
    if not req:
        return False
    for name in installed:
        low = name.strip().lower()
        if low == req:
            return True
        if ":" not in req and low == f"{req}:latest":
            return True
    return False


def _apply_window_icon(root: tk.Tk) -> None:
    """Apply the PypitATC .ico icon to the Tk window if available."""
    if sys.platform != "win32":
        return
    try:
        if _ICON_PATH.exists():
            root.iconbitmap(default=str(_ICON_PATH))
    except Exception:
        pass


def _query_piper_voices(voices_dir: Path) -> list[str]:
    """Scan local voices directory for installed Piper .onnx voice models."""
    voices: list[str] = []
    try:
        if voices_dir.exists() and voices_dir.is_dir():
            for onnx_file in sorted(voices_dir.glob("*.onnx")):
                voices.append(onnx_file.stem)
    except Exception:
        pass
    if "en_US-lessac-medium" not in voices:
        voices.append("en_US-lessac-medium")
    return voices


def _query_sapi_voices() -> list[str]:
    """Return installed Windows SAPI5 voice names (empty on non-Windows)."""
    if sys.platform != "win32":
        return []
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                (
                    "Add-Type -AssemblyName System.Speech; "
                    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                    "$s.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name }"
                ),
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            creationflags=_NO_WINDOW,
        )
        if proc.returncode != 0:
            return []
        return [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    except Exception:
        return []


def _map_tk_keysym_to_ptt(keysym: str) -> str | None:
    """Convert a Tk KeyPress keysym into a pynput-compatible PTT key string."""
    if keysym in _TK_KEYSYM_TO_PTT:
        return _TK_KEYSYM_TO_PTT[keysym]
    low = keysym.lower()
    if low.startswith("f") and low[1:].isdigit():
        num = int(low[1:])
        if 1 <= num <= 20:
            return low
    if len(keysym) == 1 and keysym.isprintable() and not keysym.isspace():
        return keysym.lower()
    return None


class SettingsApp:
    """Tkinter settings editor for all PypitATC config.json sections."""

    def __init__(
        self,
        root: tk.Tk,
        config_path: str | Path | None = None,
        allow_launch: bool = True,
        launcher_mode: bool = True,
        default_mock_sim: bool = False,
        default_text_mode: bool = False,
    ) -> None:
        self.root = root
        self.config_path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
        self.allow_launch = allow_launch
        self.launcher_mode = launcher_mode
        self.default_mock_sim = default_mock_sim
        self.default_text_mode = default_text_mode
        self.should_launch = False
        self._capturing_ptt = False
        self._last_ollama_ok: bool | None = None
        self._last_ollama_models: list[str] = []
        self._last_msfs_running: bool | None = None

        self._input_device_map: dict[str, int | str | None] = {_DEFAULT_AUDIO_LABEL: None}
        self._output_device_map: dict[str, int | str | None] = {_DEFAULT_AUDIO_LABEL: None}

        try:
            self._cfg = load_config(self.config_path)
        except ConfigError as exc:
            messagebox.showwarning(
                "Config Warning",
                f"Could not load {self.config_path}:\n{exc}\n\nLoaded default settings instead.",
                parent=self.root,
            )
            self._cfg = AppConfig()

        self._configure_window()
        self._configure_styles()
        self._init_vars()
        self._build_layout()
        self._load_into_vars(self._cfg)
        self._refresh_audio_devices()
        self._refresh_piper_voices()
        self._start_async_discovery()

    def _configure_window(self) -> None:
        title_suffix = "Launcher" if self.launcher_mode else "Settings"
        self.root.title(f"PypitATC v{__version__} — {title_suffix}")
        self.root.geometry("800x660" if self.launcher_mode else "760x600")
        self.root.minsize(700, 560)
        self.root.configure(bg=_BG)
        _apply_window_icon(self.root)

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(".", background=_BG, foreground=_FG, font=("Segoe UI", 10))
        style.configure("TFrame", background=_BG)
        style.configure("Card.TFrame", background=_SURFACE)
        style.configure("TLabel", background=_SURFACE, foreground=_FG)
        style.configure("Header.TLabel", background=_BG, foreground=_FG, font=("Segoe UI", 14, "bold"))
        style.configure("Subheader.TLabel", background=_BG, foreground=_MUTED, font=("Segoe UI", 9))
        style.configure("Section.TLabel", background=_SURFACE, foreground=_ACCENT, font=("Segoe UI", 10, "bold"))
        style.configure("Hint.TLabel", background=_SURFACE, foreground=_MUTED, font=("Segoe UI", 8))
        style.configure("Status.TLabel", background=_BG, foreground=_MUTED, font=("Segoe UI", 9))

        style.configure(
            "TNotebook",
            background=_BG,
            borderwidth=0,
            tabmargins=[0, 4, 0, 0],
        )
        style.configure(
            "TNotebook.Tab",
            background=_SURFACE,
            foreground=_MUTED,
            padding=[14, 7],
            borderwidth=0,
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", _BORDER), ("active", "#26303d")],
            foreground=[("selected", _ACCENT), ("active", _FG)],
        )

        style.configure(
            "TEntry",
            fieldbackground=_INPUT_BG,
            foreground=_FG,
            insertcolor=_FG,
            bordercolor=_BORDER,
            lightcolor=_BORDER,
            darkcolor=_BORDER,
            padding=5,
        )
        style.configure(
            "TCombobox",
            fieldbackground=_INPUT_BG,
            background=_SURFACE,
            foreground=_FG,
            arrowcolor=_ACCENT,
            bordercolor=_BORDER,
            padding=4,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", _INPUT_BG)],
            foreground=[("readonly", _FG)],
            selectbackground=[("readonly", _ACCENT)],
            selectforeground=[("readonly", _BG)],
        )
        style.configure(
            "TSpinbox",
            fieldbackground=_INPUT_BG,
            background=_SURFACE,
            foreground=_FG,
            arrowcolor=_ACCENT,
            bordercolor=_BORDER,
            padding=4,
        )
        style.configure(
            "TCheckbutton",
            background=_SURFACE,
            foreground=_FG,
            indicatorbackground=_INPUT_BG,
            indicatorforeground=_ACCENT,
        )
        style.map(
            "TCheckbutton",
            background=[("active", _SURFACE)],
            foreground=[("active", _FG)],
        )
        style.configure(
            "TScale",
            background=_SURFACE,
            troughcolor=_INPUT_BG,
            sliderrelief="flat",
        )
        style.configure(
            "TButton",
            background=_BORDER,
            foreground=_FG,
            borderwidth=0,
            padding=[12, 6],
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "TButton",
            background=[("active", "#3b4758")],
            foreground=[("active", _FG)],
        )
        style.configure(
            "Primary.TButton",
            background=_SUCCESS,
            foreground="#ffffff",
            padding=[14, 7],
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "Primary.TButton",
            background=[("active", _SUCCESS_HOVER)],
            foreground=[("active", "#ffffff")],
        )
        style.configure(
            "Accent.TButton",
            background=_ACCENT,
            foreground="#0b1117",
            padding=[14, 7],
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "Accent.TButton",
            background=[("active", _ACCENT_HOVER)],
            foreground=[("active", "#0b1117")],
        )

    def _init_vars(self) -> None:
        # General & SimConnect
        self.var_callsign = tk.StringVar()
        self.var_ptt_key = tk.StringVar()
        self.var_sim_timeout = tk.StringVar()
        self.var_mock_mode = tk.BooleanVar()

        # Audio
        self.var_input_device = tk.StringVar()
        self.var_output_device = tk.StringVar()
        self.var_sample_rate = tk.StringVar()
        self.var_min_rec = tk.StringVar()
        self.var_max_rec = tk.StringVar()

        # STT
        self.var_stt_model = tk.StringVar()
        self.var_stt_device = tk.StringVar()
        self.var_stt_compute = tk.StringVar()
        self.var_stt_lang = tk.StringVar()
        self.var_stt_dir = tk.StringVar()

        # LLM
        self.var_ollama_url = tk.StringVar()
        self.var_llm_model = tk.StringVar()
        self.var_phraseology = tk.StringVar()
        self.var_temperature = tk.DoubleVar(value=0.3)
        self.var_temp_label = tk.StringVar(value="0.30")
        self.var_max_history = tk.StringVar()
        self.var_llm_timeout = tk.StringVar()

        # TTS
        self.var_tts_backend = tk.StringVar()
        self.var_tts_voice = tk.StringVar()
        self.var_tts_dir = tk.StringVar()
        self.var_sapi_voice = tk.StringVar()
        self.var_length_scale = tk.DoubleVar(value=0.95)
        self.var_length_label = tk.StringVar(value="0.95")
        self.var_vhf_enabled = tk.BooleanVar()
        self.var_vhf_low = tk.StringVar()
        self.var_vhf_high = tk.StringVar()
        self.var_vhf_noise = tk.DoubleVar(value=0.008)
        self.var_vhf_noise_label = tk.StringVar(value="0.008")

        self.var_status = tk.StringVar(value=f"Editing: {self.config_path}")

    def _build_layout(self) -> None:
        outer = ttk.Frame(self.root, padding=(16, 14, 16, 12))
        outer.pack(fill="both", expand=True)

        # Header
        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 8))
        self._logo_img: tk.PhotoImage | None = None
        if _LOGO_PNG_PATH.exists():
            try:
                self._logo_img = tk.PhotoImage(file=str(_LOGO_PNG_PATH))
                tk.Label(header, image=self._logo_img, bg=_BG).pack(side="left", padx=(0, 12))
            except Exception:
                self._logo_img = None

        header_left = ttk.Frame(header)
        header_left.pack(side="left", fill="x", expand=True)
        ttk.Label(
            header_left,
            text="PypitATC Launcher" if self.launcher_mode else "PypitATC Configuration",
            style="Header.TLabel",
        ).pack(anchor="w")
        ttk.Label(
            header_left,
            text=(
                f"Customize settings anytime — even when MSFS 2024 or models are offline ({self.config_path.name})"
                if self.launcher_mode
                else f"Configure all settings saved to {self.config_path.name}"
            ),
            style="Subheader.TLabel",
        ).pack(anchor="w")

        if self.launcher_mode:
            header_right = ttk.Frame(header)
            header_right.pack(side="right", anchor="e")
            ttk.Button(
                header_right,
                text="Setup / Models",
                command=self._on_open_setup_wizard,
            ).pack(side="left", padx=(0, 6))
            ttk.Button(
                header_right,
                text="Refresh Status",
                command=self._refresh_system_status_async,
            ).pack(side="left")

            # Live readiness status card
            status_card = ttk.Frame(outer, style="Card.TFrame", padding=(12, 8))
            status_card.pack(fill="x", pady=(0, 10))
            self._status_labels: dict[str, tk.Label] = {}
            items = [
                ("msfs", "MSFS 2024"),
                ("ollama", "Ollama"),
                ("model", "ATC Model"),
                ("voice", "Voice"),
                ("airports", "Airports DB"),
            ]
            for idx, (key, title) in enumerate(items):
                cell = tk.Frame(status_card, bg=_SURFACE)
                cell.grid(row=0, column=idx, sticky="w", padx=(0, 14))
                tk.Label(
                    cell,
                    text=f"{title}:",
                    bg=_SURFACE,
                    fg=_MUTED,
                    font=("Segoe UI", 8, "bold"),
                ).pack(side="left", padx=(0, 4))
                val_lbl = tk.Label(
                    cell,
                    text="Checking...",
                    bg=_SURFACE,
                    fg=_MUTED,
                    font=("Segoe UI", 8, "bold"),
                )
                val_lbl.pack(side="left")
                self._status_labels[key] = val_lbl
        else:
            self._status_labels = {}

        # Notebook tabs
        self.notebook = ttk.Notebook(outer)
        self.notebook.pack(fill="both", expand=True)

        self._build_general_tab()
        self._build_audio_tab()
        self._build_stt_tab()
        self._build_llm_tab()
        self._build_tts_tab()

        # Bottom bar
        bottom = ttk.Frame(outer, padding=(0, 12, 0, 0))
        bottom.pack(fill="x")

        ttk.Label(bottom, textvariable=self.var_status, style="Status.TLabel").pack(
            side="left", fill="x", expand=True
        )

        btns = ttk.Frame(bottom)
        btns.pack(side="right")

        ttk.Button(btns, text="Reset Defaults", command=self._on_reset_defaults).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(btns, text="Reload", command=self._on_reload).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Save", style="Primary.TButton", command=self._on_save).pack(
            side="left", padx=(0, 6)
        )
        if self.allow_launch:
            ttk.Button(
                btns,
                text="Launch ATC" if self.launcher_mode else "Save & Launch ATC",
                style="Accent.TButton",
                command=self._on_save_and_launch,
            ).pack(side="left")

    def _make_tab(self, title: str) -> ttk.Frame:
        frame = ttk.Frame(self.notebook, style="Card.TFrame", padding=18)
        frame.columnconfigure(1, weight=1)
        self.notebook.add(frame, text=title)
        return frame

    def _add_section(self, parent: ttk.Frame, row: int, text: str) -> int:
        ttk.Label(parent, text=text, style="Section.TLabel").grid(
            row=row, column=0, columnspan=3, sticky="w", pady=(8 if row > 0 else 0, 6)
        )
        return row + 1

    def _add_hint(self, parent: ttk.Frame, row: int, text: str) -> int:
        ttk.Label(parent, text=text, style="Hint.TLabel").grid(
            row=row, column=1, columnspan=2, sticky="w", pady=(0, 6)
        )
        return row + 1

    def _build_general_tab(self) -> None:
        tab = self._make_tab("General & Sim")
        r = 0
        r = self._add_section(tab, r, "Pilot & Radio Controls")

        ttk.Label(tab, text="Aircraft Callsign:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Entry(tab, textvariable=self.var_callsign).grid(row=r, column=1, columnspan=2, sticky="ew", pady=6)
        r += 1
        r = self._add_hint(tab, r, "Examples: N172SP, PK-ABC, Skyhawk 172, Speedbird 42")

        ttk.Label(tab, text="Push-to-Talk Key:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ptt_combo = ttk.Combobox(tab, textvariable=self.var_ptt_key, values=_COMMON_PTT_KEYS)
        ptt_combo.grid(row=r, column=1, sticky="ew", pady=6)
        self._btn_capture_ptt = ttk.Button(tab, text="Capture Key...", command=self._start_ptt_capture)
        self._btn_capture_ptt.grid(row=r, column=2, sticky="e", padx=(8, 0), pady=6)
        r += 1
        r = self._add_hint(tab, r, "Hold this key while speaking. Click 'Capture Key...' and press any key.")

        r = self._add_section(tab, r, "MSFS 2024 SimConnect")

        ttk.Label(tab, text="Poll Timeout (sec):").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Spinbox(tab, from_=0.25, to=15.0, increment=0.25, textvariable=self.var_sim_timeout, width=12).grid(
            row=r, column=1, sticky="w", pady=6
        )
        r += 1

        ttk.Checkbutton(
            tab,
            text="Enable Mock Mode (run offline with simulated KSEA telemetry, no MSFS required)",
            variable=self.var_mock_mode,
        ).grid(row=r, column=0, columnspan=3, sticky="w", pady=(8, 4))

    def _build_audio_tab(self) -> None:
        tab = self._make_tab("Audio")
        r = 0
        r = self._add_section(tab, r, "Microphone & Speaker Devices")

        ttk.Label(tab, text="Input Device (Mic):").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        self._combo_input_dev = ttk.Combobox(tab, textvariable=self.var_input_device, state="readonly")
        self._combo_input_dev.grid(row=r, column=1, sticky="ew", pady=6)
        ttk.Button(tab, text="Refresh", command=self._refresh_audio_devices).grid(
            row=r, column=2, sticky="e", padx=(8, 0), pady=6
        )
        r += 1

        ttk.Label(tab, text="Output Device (Speaker):").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        self._combo_output_dev = ttk.Combobox(tab, textvariable=self.var_output_device, state="readonly")
        self._combo_output_dev.grid(row=r, column=1, columnspan=2, sticky="ew", pady=6)
        r += 1

        r = self._add_section(tab, r, "Recording Parameters")

        ttk.Label(tab, text="Sample Rate (Hz):").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Combobox(tab, textvariable=self.var_sample_rate, values=_SAMPLE_RATES, state="readonly", width=14).grid(
            row=r, column=1, sticky="w", pady=6
        )
        r += 1
        r = self._add_hint(tab, r, "16000 Hz is recommended for faster-whisper.")

        ttk.Label(tab, text="Min Recording (sec):").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Spinbox(tab, from_=0.1, to=5.0, increment=0.1, textvariable=self.var_min_rec, width=12).grid(
            row=r, column=1, sticky="w", pady=6
        )
        r += 1

        ttk.Label(tab, text="Max Recording (sec):").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Spinbox(tab, from_=5.0, to=120.0, increment=1.0, textvariable=self.var_max_rec, width=12).grid(
            row=r, column=1, sticky="w", pady=6
        )

    def _build_stt_tab(self) -> None:
        tab = self._make_tab("Speech-to-Text")
        r = 0
        r = self._add_section(tab, r, "faster-whisper Local Transcription")

        ttk.Label(tab, text="Whisper Model Size:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Combobox(tab, textvariable=self.var_stt_model, values=_WHISPER_MODELS).grid(
            row=r, column=1, columnspan=2, sticky="ew", pady=6
        )
        r += 1
        r = self._add_hint(tab, r, "'base.en' is fast & accurate on CPU; 'small.en' improves accuracy if you have headroom.")

        ttk.Label(tab, text="Compute Device:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Combobox(tab, textvariable=self.var_stt_device, values=_STT_DEVICES, state="readonly", width=16).grid(
            row=r, column=1, sticky="w", pady=6
        )
        r += 1

        ttk.Label(tab, text="Compute Type:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Combobox(tab, textvariable=self.var_stt_compute, values=_COMPUTE_TYPES, width=16).grid(
            row=r, column=1, sticky="w", pady=6
        )
        r += 1

        ttk.Label(tab, text="Language Code:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Entry(tab, textvariable=self.var_stt_lang, width=16).grid(row=r, column=1, sticky="w", pady=6)
        r += 1

        ttk.Label(tab, text="Model Cache Folder:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Entry(tab, textvariable=self.var_stt_dir).grid(row=r, column=1, sticky="ew", pady=6)
        ttk.Button(
            tab,
            text="Browse...",
            command=lambda: self._browse_folder(self.var_stt_dir),
        ).grid(row=r, column=2, sticky="e", padx=(8, 0), pady=6)

    def _build_llm_tab(self) -> None:
        tab = self._make_tab("ATC Brain (LLM)")
        r = 0
        r = self._add_section(tab, r, "Local Ollama Connection")

        ttk.Label(tab, text="Ollama Chat URL:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Entry(tab, textvariable=self.var_ollama_url).grid(row=r, column=1, sticky="ew", pady=6)
        ttk.Button(tab, text="Fetch Models", command=self._fetch_ollama_models_async).grid(
            row=r, column=2, sticky="e", padx=(8, 0), pady=6
        )
        r += 1

        ttk.Label(tab, text="Ollama Model:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        self._combo_llm_model = ttk.Combobox(tab, textvariable=self.var_llm_model, values=_SUGGESTED_LLM_MODELS)
        self._combo_llm_model.grid(row=r, column=1, columnspan=2, sticky="ew", pady=6)
        r += 1
        r = self._add_hint(tab, r, "Click 'Fetch Models' to list models installed in your local Ollama server.")

        r = self._add_section(tab, r, "ATC Behavior")

        ttk.Label(tab, text="Phraseology:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Combobox(tab, textvariable=self.var_phraseology, values=_PHRASEOLOGIES, state="readonly", width=14).grid(
            row=r, column=1, sticky="w", pady=6
        )
        r += 1

        ttk.Label(tab, text="Temperature:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Scale(
            tab,
            from_=0.0,
            to=2.0,
            variable=self.var_temperature,
            command=lambda v: self.var_temp_label.set(f"{float(v):.2f}"),
        ).grid(row=r, column=1, sticky="ew", pady=6)
        ttk.Label(tab, textvariable=self.var_temp_label, width=8).grid(row=r, column=2, sticky="w", padx=(8, 0))
        r += 1

        ttk.Label(tab, text="Memory Turns (1-30):").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Spinbox(tab, from_=1, to=30, increment=1, textvariable=self.var_max_history, width=12).grid(
            row=r, column=1, sticky="w", pady=6
        )
        r += 1

        ttk.Label(tab, text="Request Timeout (sec):").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Spinbox(tab, from_=5, to=300, increment=5, textvariable=self.var_llm_timeout, width=12).grid(
            row=r, column=1, sticky="w", pady=6
        )

    def _build_tts_tab(self) -> None:
        tab = self._make_tab("Voice & VHF Radio")
        r = 0
        r = self._add_section(tab, r, "Speech Synthesis")

        ttk.Label(tab, text="TTS Backend:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=5)
        ttk.Combobox(tab, textvariable=self.var_tts_backend, values=_TTS_BACKENDS, state="readonly", width=16).grid(
            row=r, column=1, sticky="w", pady=5
        )
        r += 1

        ttk.Label(tab, text="Piper Voice Name:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=5)
        self._combo_piper_voice = ttk.Combobox(tab, textvariable=self.var_tts_voice)
        self._combo_piper_voice.grid(row=r, column=1, columnspan=2, sticky="ew", pady=5)
        r += 1

        ttk.Label(tab, text="Piper Voices Folder:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=5)
        ttk.Entry(tab, textvariable=self.var_tts_dir).grid(row=r, column=1, sticky="ew", pady=5)
        ttk.Button(
            tab,
            text="Browse...",
            command=self._browse_voices_dir,
        ).grid(row=r, column=2, sticky="e", padx=(8, 0), pady=5)
        r += 1

        ttk.Label(tab, text="Windows SAPI5 Voice:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=5)
        self._combo_sapi_voice = ttk.Combobox(tab, textvariable=self.var_sapi_voice, values=[_DEFAULT_SAPI_LABEL])
        self._combo_sapi_voice.grid(row=r, column=1, columnspan=2, sticky="ew", pady=5)
        r += 1

        ttk.Label(tab, text="Speech Speed Scale:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=5)
        ttk.Scale(
            tab,
            from_=0.5,
            to=1.5,
            variable=self.var_length_scale,
            command=lambda v: self.var_length_label.set(f"{float(v):.2f}"),
        ).grid(row=r, column=1, sticky="ew", pady=5)
        ttk.Label(tab, textvariable=self.var_length_label, width=8).grid(row=r, column=2, sticky="w", padx=(8, 0))
        r += 1
        r = self._add_hint(tab, r, "Lower = faster speech (0.95 default), higher = slower.")

        r = self._add_section(tab, r, "VHF Radio Filter Effect")

        ttk.Checkbutton(
            tab,
            text="Enable VHF Aviation Radio Bandpass & Static Effect",
            variable=self.var_vhf_enabled,
        ).grid(row=r, column=0, columnspan=3, sticky="w", pady=(2, 6))
        r += 1

        ttk.Label(tab, text="Low-Cut Frequency (Hz):").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=4)
        ttk.Spinbox(tab, from_=50, to=2000, increment=50, textvariable=self.var_vhf_low, width=12).grid(
            row=r, column=1, sticky="w", pady=4
        )
        r += 1

        ttk.Label(tab, text="High-Cut Frequency (Hz):").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=4)
        ttk.Spinbox(tab, from_=1000, to=8000, increment=100, textvariable=self.var_vhf_high, width=12).grid(
            row=r, column=1, sticky="w", pady=4
        )
        r += 1

        ttk.Label(tab, text="Radio Static Level:").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=4)
        ttk.Scale(
            tab,
            from_=0.0,
            to=0.10,
            variable=self.var_vhf_noise,
            command=lambda v: self.var_vhf_noise_label.set(f"{float(v):.3f}"),
        ).grid(row=r, column=1, sticky="ew", pady=4)
        ttk.Label(tab, textvariable=self.var_vhf_noise_label, width=8).grid(row=r, column=2, sticky="w", padx=(8, 0))

    # --- Data Binding ---

    def _load_into_vars(self, cfg: AppConfig) -> None:
        self.var_callsign.set(cfg.aircraft_callsign)
        self.var_ptt_key.set(cfg.ptt_key)
        self.var_sim_timeout.set(str(cfg.simconnect.poll_timeout_seconds))
        self.var_mock_mode.set(bool(cfg.simconnect.mock_mode))

        self.var_sample_rate.set(str(cfg.audio.sample_rate))
        self.var_min_rec.set(str(cfg.audio.min_recording_seconds))
        self.var_max_rec.set(str(cfg.audio.max_recording_seconds))
        self._select_audio_device(self.var_input_device, self._input_device_map, cfg.audio.input_device)
        self._select_audio_device(self.var_output_device, self._output_device_map, cfg.audio.output_device)

        self.var_stt_model.set(cfg.stt.model_size)
        self.var_stt_device.set(cfg.stt.device)
        self.var_stt_compute.set(cfg.stt.compute_type)
        self.var_stt_lang.set(cfg.stt.language)
        self.var_stt_dir.set(cfg.stt.download_root)

        self.var_ollama_url.set(cfg.llm.ollama_url)
        self.var_llm_model.set(cfg.llm.model)
        self.var_phraseology.set(cfg.llm.phraseology)
        self.var_temperature.set(cfg.llm.temperature)
        self.var_temp_label.set(f"{cfg.llm.temperature:.2f}")
        self.var_max_history.set(str(cfg.llm.max_history_turns))
        self.var_llm_timeout.set(str(cfg.llm.timeout_seconds))

        self.var_tts_backend.set(cfg.tts.backend)
        self.var_tts_voice.set(cfg.tts.voice_name)
        self.var_tts_dir.set(cfg.tts.voices_dir)
        self.var_sapi_voice.set(cfg.tts.sapi_voice or _DEFAULT_SAPI_LABEL)
        self.var_length_scale.set(cfg.tts.length_scale)
        self.var_length_label.set(f"{cfg.tts.length_scale:.2f}")
        self.var_vhf_enabled.set(bool(cfg.tts.vhf_filter_enabled))
        self.var_vhf_low.set(str(cfg.tts.vhf_lowcut_hz))
        self.var_vhf_high.set(str(cfg.tts.vhf_highcut_hz))
        self.var_vhf_noise.set(cfg.tts.vhf_noise_level)
        self.var_vhf_noise_label.set(f"{cfg.tts.vhf_noise_level:.3f}")

    def _select_audio_device(
        self,
        var: tk.StringVar,
        mapping: dict[str, int | str | None],
        configured: int | str | None,
    ) -> None:
        if configured is None:
            var.set(_DEFAULT_AUDIO_LABEL)
            return
        for label, value in mapping.items():
            if value == configured:
                var.set(label)
                return
        # Keep custom/unplugged device value selectable.
        custom_label = f"Configured: {configured}"
        mapping[custom_label] = configured
        var.set(custom_label)

    def _build_config_from_vars(self) -> AppConfig:
        try:
            sim_timeout = float(self.var_sim_timeout.get().strip())
            sample_rate = int(self.var_sample_rate.get().strip())
            min_rec = float(self.var_min_rec.get().strip())
            max_rec = float(self.var_max_rec.get().strip())
            max_history = int(self.var_max_history.get().strip())
            llm_timeout = int(float(self.var_llm_timeout.get().strip()))
            vhf_low = float(self.var_vhf_low.get().strip())
            vhf_high = float(self.var_vhf_high.get().strip())
        except ValueError as exc:
            raise ConfigError(f"Invalid numeric value: {exc}") from exc

        ptt_key = self.var_ptt_key.get().strip()
        try:
            parse_ptt_key(ptt_key)
        except AudioIOError as exc:
            raise ConfigError(str(exc)) from exc

        sapi_raw = self.var_sapi_voice.get().strip()
        sapi_voice = None if (not sapi_raw or sapi_raw == _DEFAULT_SAPI_LABEL) else sapi_raw

        return AppConfig(
            ptt_key=ptt_key,
            aircraft_callsign=self.var_callsign.get().strip() or "N172SP",
            audio=AudioConfig(
                input_device=self._input_device_map.get(self.var_input_device.get()),
                output_device=self._output_device_map.get(self.var_output_device.get()),
                sample_rate=sample_rate,
                min_recording_seconds=min_rec,
                max_recording_seconds=max_rec,
            ),
            stt=STTConfig(
                model_size=self.var_stt_model.get().strip() or "base.en",
                device=self.var_stt_device.get().strip() or "auto",
                compute_type=self.var_stt_compute.get().strip() or "int8",
                language=self.var_stt_lang.get().strip() or "en",
                download_root=self.var_stt_dir.get().strip() or "models/whisper",
            ),
            llm=LLMConfig(
                ollama_url=self.var_ollama_url.get().strip(),
                model=self.var_llm_model.get().strip(),
                timeout_seconds=llm_timeout,
                temperature=round(float(self.var_temperature.get()), 2),
                max_history_turns=max_history,
                phraseology=self.var_phraseology.get().strip().upper(),
            ),
            tts=TTSConfig(
                backend=self.var_tts_backend.get().strip().lower(),
                voice_name=self.var_tts_voice.get().strip() or "en_US-lessac-medium",
                voices_dir=self.var_tts_dir.get().strip() or "voices",
                sapi_voice=sapi_voice,
                length_scale=round(float(self.var_length_scale.get()), 2),
                vhf_filter_enabled=bool(self.var_vhf_enabled.get()),
                vhf_lowcut_hz=vhf_low,
                vhf_highcut_hz=vhf_high,
                vhf_noise_level=round(float(self.var_vhf_noise.get()), 3),
            ),
            simconnect=SimConnectConfig(
                poll_timeout_seconds=sim_timeout,
                mock_mode=bool(self.var_mock_mode.get()),
            ),
        )

    # --- Dynamic Discovery & Helpers ---

    def _refresh_audio_devices(self) -> None:
        current_in = self._input_device_map.get(self.var_input_device.get(), self._cfg.audio.input_device)
        current_out = self._output_device_map.get(self.var_output_device.get(), self._cfg.audio.output_device)

        inputs, outputs = _query_audio_devices()
        self._input_device_map = {_DEFAULT_AUDIO_LABEL: None}
        for idx, label in inputs:
            self._input_device_map[label] = idx

        self._output_device_map = {_DEFAULT_AUDIO_LABEL: None}
        for idx, label in outputs:
            self._output_device_map[label] = idx

        self._select_audio_device(self.var_input_device, self._input_device_map, current_in)
        self._select_audio_device(self.var_output_device, self._output_device_map, current_out)

        self._combo_input_dev["values"] = list(self._input_device_map.keys())
        self._combo_output_dev["values"] = list(self._output_device_map.keys())

    def _refresh_piper_voices(self) -> None:
        voices_dir = self._cfg.resolve_path(self.var_tts_dir.get().strip() or "voices")
        self._combo_piper_voice["values"] = _query_piper_voices(voices_dir)

    def _start_async_discovery(self) -> None:
        self._refresh_system_status_async(silent=True)

        def _load_sapi() -> None:
            voices = _query_sapi_voices()
            if voices:
                values = [_DEFAULT_SAPI_LABEL, *voices]
                self.root.after(0, lambda: self._combo_sapi_voice.configure(values=values))

        threading.Thread(target=_load_sapi, daemon=True).start()

    def _set_pill(self, key: str, text: str, color: str) -> None:
        lbl = self._status_labels.get(key)
        if lbl is not None:
            lbl.configure(text=text, fg=color)

    def _refresh_system_status_async(self, silent: bool = False) -> None:
        url = self.var_ollama_url.get().strip()
        selected_model = self.var_llm_model.get().strip()
        tts_backend = self.var_tts_backend.get().strip().lower()
        voice_name = self.var_tts_voice.get().strip()
        voices_dir = Path(self.var_tts_dir.get().strip() or "voices")
        if not voices_dir.is_absolute():
            voices_dir = (_PROJECT_ROOT / voices_dir).resolve()
        airports_db_path = _PROJECT_ROOT / "models" / "airports" / "airports.sqlite"

        if not silent:
            self.var_status.set("Checking MSFS 2024, Ollama, models, and local assets...")

        def _worker() -> None:
            ollama_ok, found_models = _check_ollama_status(url)
            msfs_running = _is_msfs_running()
            model_ok = ollama_ok and _model_is_installed(selected_model, found_models)
            if tts_backend == "windows":
                voice_ok = True
                voice_label = "Windows SAPI"
            else:
                onnx_path = voices_dir / f"{voice_name}.onnx"
                voice_ok = onnx_path.exists()
                voice_label = "Ready" if voice_ok else "Not Downloaded"
            airports_ok = airports_db_path.exists()

            def _apply() -> None:
                self._last_ollama_ok = ollama_ok
                self._last_ollama_models = found_models
                self._last_msfs_running = msfs_running

                merged = list(dict.fromkeys([*found_models, *_SUGGESTED_LLM_MODELS]))
                self._combo_llm_model["values"] = merged

                self._set_pill(
                    "msfs",
                    "Running" if msfs_running else "Not Running",
                    _OK_TEXT if msfs_running else _WARN_TEXT,
                )
                self._set_pill(
                    "ollama",
                    "Online" if ollama_ok else "Offline",
                    _OK_TEXT if ollama_ok else _ERR_TEXT,
                )
                self._set_pill(
                    "model",
                    "Installed" if model_ok else ("Not Pulled" if ollama_ok else "Unavailable"),
                    _OK_TEXT if model_ok else _WARN_TEXT,
                )
                self._set_pill(
                    "voice",
                    voice_label,
                    _OK_TEXT if voice_ok else _WARN_TEXT,
                )
                self._set_pill(
                    "airports",
                    "Ready" if airports_ok else "Not Downloaded",
                    _OK_TEXT if airports_ok else _WARN_TEXT,
                )

                if not silent:
                    if ollama_ok:
                        self.var_status.set(
                            f"Status refreshed — Ollama online ({len(found_models)} model(s)), "
                            f"MSFS {'running' if msfs_running else 'not running'}."
                        )
                    else:
                        self.var_status.set(
                            "Status refreshed — Ollama offline. You can still edit settings or run Setup / Models."
                        )

            self.root.after(0, _apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _fetch_ollama_models_async(self, silent: bool = False) -> None:
        self._refresh_system_status_async(silent=silent)

    def _browse_folder(self, var: tk.StringVar) -> None:
        chosen = filedialog.askdirectory(parent=self.root, title="Select Folder")
        if chosen:
            var.set(chosen)

    def _browse_voices_dir(self) -> None:
        self._browse_folder(self.var_tts_dir)
        self._refresh_piper_voices()

    def _start_ptt_capture(self) -> None:
        if self._capturing_ptt:
            return
        self._capturing_ptt = True
        self._btn_capture_ptt.configure(text="Press any key...")
        self.var_status.set("Press the key you want to use for Push-to-Talk (Esc to cancel).")
        self.root.bind("<KeyPress>", self._on_ptt_key_captured)

    def _on_ptt_key_captured(self, event: tk.Event[tk.Misc]) -> None:
        self.root.unbind("<KeyPress>")
        self._capturing_ptt = False
        self._btn_capture_ptt.configure(text="Capture Key...")

        if event.keysym == "Escape":
            self.var_status.set("PTT key capture cancelled.")
            return

        mapped = _map_tk_keysym_to_ptt(event.keysym)
        if mapped:
            self.var_ptt_key.set(mapped)
            self.var_status.set(f"PTT key set to '{mapped}'. Click Save to apply.")
        else:
            self.var_status.set(f"Unsupported key '{event.keysym}'. Choose another key.")

    # --- Actions ---

    def _on_reset_defaults(self) -> None:
        if not messagebox.askyesno(
            "Reset Defaults",
            "Reset all fields in the editor to PypitATC default values?\n(Not saved until you click Save.)",
            parent=self.root,
        ):
            return
        self._cfg = AppConfig()
        self._load_into_vars(self._cfg)
        self.var_status.set("Loaded defaults (unsaved).")

    def _on_reload(self) -> None:
        try:
            self._cfg = load_config(self.config_path)
            self._load_into_vars(self._cfg)
            self._refresh_audio_devices()
            self._refresh_piper_voices()
            self.var_status.set(f"Reloaded from {self.config_path.name}.")
        except ConfigError as exc:
            messagebox.showerror("Reload Failed", str(exc), parent=self.root)

    def _save_current(self) -> bool:
        try:
            cfg = self._build_config_from_vars()
            saved = save_config(cfg, self.config_path)
            self._cfg = cfg
            self.var_status.set(f"Saved settings to {saved.name}.")
            return True
        except ConfigError as exc:
            messagebox.showerror("Invalid Configuration", str(exc), parent=self.root)
            return False
        except OSError as exc:
            messagebox.showerror("Save Error", f"Could not write {self.config_path}:\n{exc}", parent=self.root)
            return False

    def _on_save(self) -> None:
        if self._save_current() and self.launcher_mode:
            self._refresh_system_status_async(silent=True)

    def _on_open_setup_wizard(self) -> None:
        """Open the Setup / Model Downloader wizard in a separate window."""
        setup_exe = _PROJECT_ROOT / "PypitATC-Setup.exe"
        try:
            if setup_exe.exists():
                subprocess.Popen([str(setup_exe)], cwd=str(_PROJECT_ROOT))
            else:
                venv_pythonw = _PROJECT_ROOT / ".venv" / "Scripts" / "pythonw.exe"
                py_exe = str(venv_pythonw) if venv_pythonw.exists() else sys.executable
                subprocess.Popen(
                    [py_exe, "-m", "src.installer_ui"],
                    cwd=str(_PROJECT_ROOT),
                    creationflags=_NO_WINDOW,
                )
            self.var_status.set("Opened Setup / Models Wizard. Click Refresh Status when done.")
        except Exception as exc:
            messagebox.showerror("Setup Wizard Error", f"Could not open Setup Wizard:\n{exc}", parent=self.root)

    def _spawn_atc_console(self, mock_sim: bool) -> None:
        """Launch PypitATC live session in a dedicated visible console window."""
        venv_python = _PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
        py_exe = str(venv_python) if venv_python.exists() else sys.executable.replace("pythonw.exe", "python.exe")

        args: list[str] = [py_exe, "-m", "src.main"]
        if self.config_path != DEFAULT_CONFIG_PATH:
            args.extend(["--config", str(self.config_path)])
        if mock_sim or self.default_mock_sim:
            args.append("--mock-sim")
        if self.default_text_mode:
            args.append("--text-mode")

        if sys.platform == "win32":
            # Keep the console open if PypitATC exits with an error so the user can read it.
            cmd_line = subprocess.list2cmdline(args)
            wrapped = f'title PypitATC Live Radio && {cmd_line} || (echo. && echo [PypitATC stopped with an error] && pause)'
            subprocess.Popen(
                ["cmd.exe", "/c", wrapped],
                cwd=str(_PROJECT_ROOT),
                creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
        else:
            subprocess.Popen(args, cwd=str(_PROJECT_ROOT))

    def _on_save_and_launch(self) -> None:
        if not self._save_current():
            return

        if not self.launcher_mode:
            self.should_launch = True
            self.root.destroy()
            return

        # Launcher mode: check readiness cleanly before spawning ATC console.
        mock_sim = bool(self.var_mock_mode.get() or self.default_mock_sim)

        if self._last_ollama_ok is False:
            proceed = messagebox.askyesno(
                "Ollama Not Running",
                "Ollama does not appear to be running at the configured URL.\n\n"
                "Start Ollama first (or click 'Setup / Models' in the Launcher).\n"
                "Launch ATC anyway?",
                parent=self.root,
            )
            if not proceed:
                return
        elif self._last_ollama_ok is True and not _model_is_installed(
            self.var_llm_model.get(), self._last_ollama_models
        ):
            proceed = messagebox.askyesno(
                "ATC Model Not Installed",
                f"Ollama model '{self.var_llm_model.get().strip()}' was not found locally.\n\n"
                "You can download it via 'Setup / Models' or 'ollama pull'.\n"
                "Launch ATC anyway?",
                parent=self.root,
            )
            if not proceed:
                return

        if not mock_sim and self._last_msfs_running is False:
            choice = messagebox.askyesnocancel(
                "MSFS 2024 Not Detected",
                "Microsoft Flight Simulator 2024 does not appear to be running.\n\n"
                "• Yes    — Launch in Mock Sim Mode (test radio without MSFS)\n"
                "• No     — Launch Live MSFS 2024 Mode anyway\n"
                "• Cancel — Stay in Launcher",
                parent=self.root,
            )
            if choice is None:
                return
            if choice is True:
                mock_sim = True

        try:
            self._spawn_atc_console(mock_sim=mock_sim)
            mode_label = "Mock Sim Mode" if mock_sim else "Live MSFS 2024 Mode"
            self.var_status.set(f"Launched PypitATC ({mode_label}).")
        except Exception as exc:
            messagebox.showerror("Launch Error", f"Could not launch PypitATC:\n{exc}", parent=self.root)


def open_settings_ui(
    config_path: str | Path | None = None,
    allow_launch: bool = True,
    launcher_mode: bool = False,
    default_mock_sim: bool = False,
    default_text_mode: bool = False,
) -> bool:
    """Launch the PypitATC Settings / Launcher GUI.

    Returns True if the user clicked 'Save & Launch ATC' in non-launcher mode, False otherwise.
    """
    root = tk.Tk()
    app = SettingsApp(
        root,
        config_path=config_path,
        allow_launch=allow_launch,
        launcher_mode=launcher_mode,
        default_mock_sim=default_mock_sim,
        default_text_mode=default_text_mode,
    )
    root.mainloop()
    return app.should_launch


def main(argv: list[str] | None = None) -> int:
    """Standalone entry point for PypitATC Launcher / Settings UI."""
    parser = argparse.ArgumentParser(description="Open the PypitATC Launcher & Settings GUI.")
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to config.json (defaults to ./config.json).",
    )
    parser.add_argument(
        "--mock-sim",
        action="store_true",
        help="Launch PypitATC in mock simulator mode when clicking Launch ATC.",
    )
    parser.add_argument(
        "--text-mode",
        action="store_true",
        help="Launch PypitATC in terminal text mode when clicking Launch ATC.",
    )
    args = parser.parse_args(argv)
    open_settings_ui(
        config_path=args.config,
        allow_launch=True,
        launcher_mode=True,
        default_mock_sim=bool(args.mock_sim),
        default_text_mode=bool(args.text_mode),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
