"""Interactive GUI Setup Wizard for PypitATC (uses Python standard library only).

Runs before `.venv` or third-party pip packages are installed so new users get a
guided, clickable Windows installation experience.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk

PROJECT_ROOT = Path(__file__).resolve().parent.parent
APP_VERSION = "0.1.0"

# Dark cockpit palette matching settings_ui.py.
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
_ERR = "#f85149"

_OLLAMA_MODELS = [
    "qwen2.5:1.5b",
    "qwen2.5:3b",
    "llama3.2:3b",
    "(Skip - I will pull a model later)",
]


def _find_ollama() -> str | None:
    """Return path to ollama executable if installed."""
    found = shutil.which("ollama")
    if found:
        return found
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        candidate = Path(local_app) / "Programs" / "Ollama" / "ollama.exe"
        if candidate.exists():
            return str(candidate)
    return None


def _find_winget() -> str | None:
    return shutil.which("winget")


def _create_windows_shortcut(
    shortcut_path: Path,
    target_path: Path,
    working_dir: Path,
    description: str,
    arguments: str = "",
    icon_path: Path | None = None,
) -> None:
    """Create a Windows .lnk shortcut using built-in PowerShell WScript.Shell."""
    if sys.platform != "win32":
        return
    shortcut_path.parent.mkdir(parents=True, exist_ok=True)
    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        "$sc = $ws.CreateShortcut($env:PYPIT_SC_PATH); "
        "$sc.TargetPath = $env:PYPIT_SC_TARGET; "
        "$sc.WorkingDirectory = $env:PYPIT_SC_WORKDIR; "
        "$sc.Description = $env:PYPIT_SC_DESC; "
        "if ($env:PYPIT_SC_ARGS) { $sc.Arguments = $env:PYPIT_SC_ARGS }; "
        "if ($env:PYPIT_SC_ICON) { $sc.IconLocation = $env:PYPIT_SC_ICON }; "
        "$sc.Save()"
    )
    env = os.environ.copy()
    env["PYPIT_SC_PATH"] = str(shortcut_path)
    env["PYPIT_SC_TARGET"] = str(target_path)
    env["PYPIT_SC_WORKDIR"] = str(working_dir)
    env["PYPIT_SC_DESC"] = description
    env["PYPIT_SC_ARGS"] = arguments
    env["PYPIT_SC_ICON"] = f"{icon_path},0" if icon_path and icon_path.exists() else ""
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
        env=env,
        capture_output=True,
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def _update_config_json(
    callsign: str,
    phraseology: str,
    llm_model: str | None,
) -> Path:
    """Create or update config.json with wizard selections without clobbering other fields."""
    cfg_path = PROJECT_ROOT / "config.json"
    example_path = PROJECT_ROOT / "config.example.json"

    if cfg_path.exists():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    elif example_path.exists():
        data = json.loads(example_path.read_text(encoding="utf-8"))
    else:
        data = {}

    if not isinstance(data, dict):
        data = {}

    data["aircraft_callsign"] = callsign.strip() or "N172SP"
    llm_section = data.get("llm")
    if not isinstance(llm_section, dict):
        llm_section = {}
    llm_section["phraseology"] = phraseology.upper()
    if llm_model:
        llm_section["model"] = llm_model
    data["llm"] = llm_section

    cfg_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return cfg_path


class InstallerWizard:
    """Multi-step GUI Setup Wizard for PypitATC."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self._installing = False
        self._install_succeeded = False
        self._log_queue: queue.Queue[tuple[str, object]] = queue.Queue()

        self._configure_window()
        self._configure_styles()
        self._init_vars()
        self._build_layout()
        self._check_prerequisites()
        self._show_step(0)

    def _configure_window(self) -> None:
        self.root.title(f"PypitATC v{APP_VERSION} — Setup Wizard")
        self.root.geometry("720x560")
        self.root.minsize(660, 500)
        self.root.configure(bg=_BG)
        if sys.platform == "win32":
            icon_path = PROJECT_ROOT / "installer" / "pypit_atc.ico"
            if icon_path.exists():
                try:
                    self.root.iconbitmap(default=str(icon_path))
                except Exception:
                    pass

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
        style.configure("Bg.TLabel", background=_BG, foreground=_FG)
        style.configure("Title.TLabel", background=_BG, foreground=_FG, font=("Segoe UI", 15, "bold"))
        style.configure("Subtitle.TLabel", background=_BG, foreground=_MUTED, font=("Segoe UI", 9))
        style.configure("Section.TLabel", background=_SURFACE, foreground=_ACCENT, font=("Segoe UI", 10, "bold"))
        style.configure("Muted.TLabel", background=_SURFACE, foreground=_MUTED, font=("Segoe UI", 9))
        style.configure("Ok.TLabel", background=_SURFACE, foreground="#3fb950", font=("Segoe UI", 9, "bold"))
        style.configure("Warn.TLabel", background=_SURFACE, foreground=_WARN, font=("Segoe UI", 9, "bold"))
        style.configure(
            "TEntry",
            fieldbackground=_INPUT_BG,
            foreground=_FG,
            insertcolor=_FG,
            bordercolor=_BORDER,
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
        )
        style.configure("TCheckbutton", background=_SURFACE, foreground=_FG)
        style.map("TCheckbutton", background=[("active", _SURFACE)], foreground=[("active", _FG)])
        style.configure(
            "TButton",
            background=_BORDER,
            foreground=_FG,
            borderwidth=0,
            padding=[12, 6],
            font=("Segoe UI", 9, "bold"),
        )
        style.map("TButton", background=[("active", "#3b4758")])
        style.configure(
            "Primary.TButton",
            background=_SUCCESS,
            foreground="#ffffff",
            padding=[14, 7],
            font=("Segoe UI", 9, "bold"),
        )
        style.map("Primary.TButton", background=[("active", _SUCCESS_HOVER)])
        style.configure(
            "Accent.TButton",
            background=_ACCENT,
            foreground="#0b1117",
            padding=[14, 7],
            font=("Segoe UI", 9, "bold"),
        )
        style.map("Accent.TButton", background=[("active", _ACCENT_HOVER)])
        style.configure(
            "Horizontal.TProgressbar",
            troughcolor=_INPUT_BG,
            background=_ACCENT,
            bordercolor=_BORDER,
            lightcolor=_ACCENT,
            darkcolor=_ACCENT,
        )

    def _init_vars(self) -> None:
        self.var_python_status = tk.StringVar(value="Checking...")
        self.var_ollama_status = tk.StringVar(value="Checking...")
        self.var_install_dir = tk.StringVar(value=str(PROJECT_ROOT))

        self.var_callsign = tk.StringVar(value="N172SP")
        self.var_phraseology = tk.StringVar(value="FAA")
        self.var_llm_model = tk.StringVar(value="qwen2.5:1.5b")
        self.var_download_airports = tk.BooleanVar(value=True)
        self.var_download_voice = tk.BooleanVar(value=True)
        self.var_desktop_shortcuts = tk.BooleanVar(value=True)
        self.var_startmenu_shortcuts = tk.BooleanVar(value=True)

        self.var_progress_text = tk.StringVar(value="Ready to install...")
        self.var_progress_val = tk.DoubleVar(value=0.0)
        self.var_finish_summary = tk.StringVar(value="")

        # Pre-fill from existing config.json if present.
        cfg_path = PROJECT_ROOT / "config.json"
        if cfg_path.exists():
            try:
                existing = json.loads(cfg_path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    if existing.get("aircraft_callsign"):
                        self.var_callsign.set(str(existing["aircraft_callsign"]))
                    llm = existing.get("llm", {})
                    if isinstance(llm, dict):
                        if llm.get("phraseology") in ("FAA", "ICAO"):
                            self.var_phraseology.set(llm["phraseology"])
                        if llm.get("model"):
                            self.var_llm_model.set(str(llm["model"]))
            except Exception:
                pass

    def _build_layout(self) -> None:
        outer = ttk.Frame(self.root, padding=(18, 14, 18, 14))
        outer.pack(fill="both", expand=True)

        # Header
        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 12))
        self._logo_img: tk.PhotoImage | None = None
        logo_png = PROJECT_ROOT / "installer" / "pypit_atc_logo.png"
        if logo_png.exists():
            try:
                self._logo_img = tk.PhotoImage(file=str(logo_png))
                tk.Label(header, image=self._logo_img, bg=_BG).pack(side="left", padx=(0, 12))
            except Exception:
                self._logo_img = None

        header_text = ttk.Frame(header)
        header_text.pack(side="left", fill="x", expand=True)
        ttk.Label(header_text, text="PypitATC Setup Wizard", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            header_text,
            text="Local offline AI Air Traffic Control companion for Microsoft Flight Simulator 2024",
            style="Subtitle.TLabel",
        ).pack(anchor="w")

        # Content container for steps
        self._content = ttk.Frame(outer, style="Card.TFrame", padding=18)
        self._content.pack(fill="both", expand=True)

        self._pages: list[ttk.Frame] = [
            self._build_page_welcome(),
            self._build_page_options(),
            self._build_page_progress(),
            self._build_page_finish(),
        ]

        # Footer navigation
        footer = ttk.Frame(outer, padding=(0, 12, 0, 0))
        footer.pack(fill="x")

        self._step_label = ttk.Label(footer, text="Step 1 of 4", style="Subtitle.TLabel")
        self._step_label.pack(side="left")

        nav = ttk.Frame(footer)
        nav.pack(side="right")
        self._btn_back = ttk.Button(nav, text="Back", command=self._on_back)
        self._btn_back.pack(side="left", padx=(0, 8))
        self._btn_next = ttk.Button(nav, text="Next", style="Accent.TButton", command=self._on_next)
        self._btn_next.pack(side="left")

    def _build_page_welcome(self) -> ttk.Frame:
        page = ttk.Frame(self._content, style="Card.TFrame")
        page.columnconfigure(1, weight=1)

        ttk.Label(page, text="Welcome to PypitATC", style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 6)
        )
        ttk.Label(
            page,
            text=(
                "This wizard will set up PypitATC in a self-contained virtual environment, "
                "install required Python packages, download the default voice and worldwide "
                "airport database, and create Windows shortcuts."
            ),
            style="Muted.TLabel",
            wraplength=620,
            justify="left",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 16))

        ttk.Label(page, text="Install Folder:", style="TLabel").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Label(page, textvariable=self.var_install_dir, style="Muted.TLabel").grid(
            row=2, column=1, columnspan=2, sticky="w", padx=(10, 0), pady=4
        )

        ttk.Label(page, text="System Prerequisites", style="Section.TLabel").grid(
            row=3, column=0, columnspan=3, sticky="w", pady=(16, 8)
        )

        ttk.Label(page, text="Python:").grid(row=4, column=0, sticky="w", pady=6)
        self._lbl_python = ttk.Label(page, textvariable=self.var_python_status, style="Ok.TLabel")
        self._lbl_python.grid(row=4, column=1, sticky="w", padx=(10, 0), pady=6)

        ttk.Label(page, text="Ollama (Local LLM):").grid(row=5, column=0, sticky="w", pady=6)
        self._lbl_ollama = ttk.Label(page, textvariable=self.var_ollama_status, style="Warn.TLabel")
        self._lbl_ollama.grid(row=5, column=1, sticky="w", padx=(10, 0), pady=6)

        ollama_btns = ttk.Frame(page, style="Card.TFrame")
        ollama_btns.grid(row=6, column=1, columnspan=2, sticky="w", padx=(10, 0), pady=(2, 8))
        self._btn_install_ollama = ttk.Button(
            ollama_btns, text="Install Ollama (winget)", command=self._install_ollama_winget
        )
        self._btn_install_ollama.pack(side="left", padx=(0, 6))
        ttk.Button(
            ollama_btns,
            text="Open ollama.com",
            command=lambda: webbrowser.open("https://ollama.com/download"),
        ).pack(side="left", padx=(0, 6))
        ttk.Button(ollama_btns, text="Re-check", command=self._check_prerequisites).pack(side="left")

        return page

    def _build_page_options(self) -> ttk.Frame:
        page = ttk.Frame(self._content, style="Card.TFrame")
        page.columnconfigure(1, weight=1)

        ttk.Label(page, text="Initial Configuration", style="Section.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8)
        )

        ttk.Label(page, text="Aircraft Callsign:").grid(row=1, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Entry(page, textvariable=self.var_callsign).grid(row=1, column=1, sticky="ew", pady=6)

        ttk.Label(page, text="ATC Phraseology:").grid(row=2, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Combobox(
            page,
            textvariable=self.var_phraseology,
            values=["FAA", "ICAO"],
            state="readonly",
            width=14,
        ).grid(row=2, column=1, sticky="w", pady=6)

        ttk.Label(page, text="Ollama ATC Model:").grid(row=3, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Combobox(
            page,
            textvariable=self.var_llm_model,
            values=_OLLAMA_MODELS,
        ).grid(row=3, column=1, sticky="ew", pady=6)
        ttk.Label(
            page,
            text="qwen2.5:1.5b is fast & lightweight (~1 GB). qwen2.5:3b is more accurate (~2 GB).",
            style="Muted.TLabel",
        ).grid(row=4, column=1, sticky="w", pady=(0, 12))

        ttk.Label(page, text="Components & Shortcuts", style="Section.TLabel").grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(6, 6)
        )

        ttk.Checkbutton(
            page,
            text="Download offline worldwide Airport Database (runways & frequencies, ~15 MB)",
            variable=self.var_download_airports,
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=4)

        ttk.Checkbutton(
            page,
            text="Download default Piper TTS voice model (en_US-lessac-medium)",
            variable=self.var_download_voice,
        ).grid(row=7, column=0, columnspan=2, sticky="w", pady=4)

        ttk.Checkbutton(
            page,
            text="Create Desktop shortcuts (PypitATC & PypitATC Settings)",
            variable=self.var_desktop_shortcuts,
        ).grid(row=8, column=0, columnspan=2, sticky="w", pady=4)

        ttk.Checkbutton(
            page,
            text="Create Start Menu shortcuts",
            variable=self.var_startmenu_shortcuts,
        ).grid(row=9, column=0, columnspan=2, sticky="w", pady=4)

        return page

    def _build_page_progress(self) -> ttk.Frame:
        page = ttk.Frame(self._content, style="Card.TFrame")
        page.columnconfigure(0, weight=1)
        page.rowconfigure(2, weight=1)

        ttk.Label(page, textvariable=self.var_progress_text, style="Section.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )
        ttk.Progressbar(
            page,
            variable=self.var_progress_val,
            maximum=100.0,
            mode="determinate",
        ).grid(row=1, column=0, sticky="ew", pady=(0, 10))

        log_frame = ttk.Frame(page, style="Card.TFrame")
        log_frame.grid(row=2, column=0, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)

        self._log_text = tk.Text(
            log_frame,
            bg=_INPUT_BG,
            fg=_FG,
            insertbackground=_FG,
            relief="flat",
            font=("Consolas", 9),
            wrap="word",
            state="disabled",
        )
        self._log_text.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self._log_text.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self._log_text.configure(yscrollcommand=scroll.set)

        return page

    def _build_page_finish(self) -> ttk.Frame:
        page = ttk.Frame(self._content, style="Card.TFrame")
        page.columnconfigure(0, weight=1)

        ttk.Label(page, text="Installation Complete!", style="Section.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 10)
        )
        ttk.Label(
            page,
            textvariable=self.var_finish_summary,
            style="TLabel",
            wraplength=620,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(0, 18))

        actions = ttk.Frame(page, style="Card.TFrame")
        actions.grid(row=2, column=0, sticky="w", pady=(6, 0))
        ttk.Button(
            actions,
            text="Open Settings UI",
            style="Primary.TButton",
            command=self._launch_settings,
        ).pack(side="left", padx=(0, 10))
        ttk.Button(
            actions,
            text="Launch PypitATC",
            style="Accent.TButton",
            command=self._launch_app,
        ).pack(side="left")

        return page

    # --- Navigation & Checks ---

    def _show_step(self, index: int) -> None:
        self._current_step = index
        for i, page in enumerate(self._pages):
            if i == index:
                page.pack(fill="both", expand=True)
            else:
                page.pack_forget()

        self._step_label.configure(text=f"Step {index + 1} of {len(self._pages)}")

        if index == 0:
            self._btn_back.configure(state="disabled")
            self._btn_next.configure(text="Next", state="normal")
        elif index == 1:
            self._btn_back.configure(state="normal")
            self._btn_next.configure(text="Install", state="normal")
        elif index == 2:
            self._btn_back.configure(state="disabled")
            self._btn_next.configure(text="Installing...", state="disabled")
        elif index == 3:
            self._btn_back.configure(state="disabled")
            self._btn_next.configure(text="Close", state="normal")

    def _on_back(self) -> None:
        if self._current_step > 0 and not self._installing:
            self._show_step(self._current_step - 1)

    def _on_next(self) -> None:
        if self._current_step == 0:
            self._show_step(1)
        elif self._current_step == 1:
            self._show_step(2)
            self._start_install()
        elif self._current_step == 3:
            self.root.destroy()

    def _check_prerequisites(self) -> None:
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        if sys.version_info >= (3, 10):
            self.var_python_status.set(f"Found Python {py_ver} (OK)")
            self._lbl_python.configure(style="Ok.TLabel")
        else:
            self.var_python_status.set(f"Python {py_ver} found (Python 3.12 recommended)")
            self._lbl_python.configure(style="Warn.TLabel")

        ollama = _find_ollama()
        if ollama:
            self.var_ollama_status.set(f"Installed ({ollama})")
            self._lbl_ollama.configure(style="Ok.TLabel")
            self._btn_install_ollama.configure(state="disabled")
        else:
            self.var_ollama_status.set("Not found — required for local ATC AI")
            self._lbl_ollama.configure(style="Warn.TLabel")
            self._btn_install_ollama.configure(
                state="normal" if _find_winget() else "disabled"
            )

    def _install_ollama_winget(self) -> None:
        winget = _find_winget()
        if not winget:
            webbrowser.open("https://ollama.com/download")
            return
        self.var_ollama_status.set("Installing Ollama via winget...")
        self._btn_install_ollama.configure(state="disabled")

        def _worker() -> None:
            subprocess.run(
                [
                    winget,
                    "install",
                    "--id",
                    "Ollama.Ollama",
                    "-e",
                    "--source",
                    "winget",
                    "--accept-package-agreements",
                    "--accept-source-agreements",
                ],
                check=False,
            )
            self.root.after(0, self._check_prerequisites)

        threading.Thread(target=_worker, daemon=True).start()

    # --- Installation Pipeline ---

    def _append_log(self, line: str) -> None:
        self._log_text.configure(state="normal")
        self._log_text.insert("end", line + "\n")
        self._log_text.see("end")
        self._log_text.configure(state="disabled")

    def _run_logged_cmd(self, cmd: list[str], cwd: Path | None = None) -> int:
        self._log_queue.put(("log", f"> {' '.join(cmd)}"))
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd or PROJECT_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.rstrip()
            if line:
                self._log_queue.put(("log", line))
        return proc.wait()

    def _start_install(self) -> None:
        self._installing = True
        self._install_succeeded = False
        self.var_progress_val.set(0.0)
        threading.Thread(target=self._install_worker, daemon=True).start()
        self.root.after(100, self._poll_log_queue)

    def _poll_log_queue(self) -> None:
        try:
            while True:
                kind, payload = self._log_queue.get_nowait()
                if kind == "log":
                    self._append_log(str(payload))
                elif kind == "status":
                    pct, text = payload  # type: ignore[misc]
                    self.var_progress_val.set(float(pct))
                    self.var_progress_text.set(str(text))
                elif kind == "done":
                    success, summary = payload  # type: ignore[misc]
                    self._installing = False
                    self._install_succeeded = bool(success)
                    if success:
                        self.var_finish_summary.set(str(summary))
                        self._show_step(3)
                    else:
                        self._btn_back.configure(state="normal")
                        self._btn_next.configure(text="Retry", state="normal")
                        messagebox.showerror("Installation Error", str(summary), parent=self.root)
                    return
        except queue.Empty:
            pass
        if self._installing:
            self.root.after(100, self._poll_log_queue)

    def _install_worker(self) -> None:
        try:
            venv_dir = PROJECT_ROOT / ".venv"
            venv_python = (
                venv_dir / "Scripts" / "python.exe"
                if sys.platform == "win32"
                else venv_dir / "bin" / "python"
            )

            # Step 1: Create virtual environment
            self._log_queue.put(("status", (10, "Step 1/6 — Creating Python virtual environment...")))
            if not venv_python.exists():
                rc = self._run_logged_cmd([sys.executable, "-m", "venv", str(venv_dir)])
                if rc != 0:
                    raise RuntimeError("Failed to create .venv virtual environment.")
            else:
                self._log_queue.put(("log", "Existing .venv found. Reusing it."))

            # Step 2: Install Python dependencies
            self._log_queue.put(("status", (30, "Step 2/6 — Installing Python dependencies...")))
            self._run_logged_cmd([str(venv_python), "-m", "pip", "install", "--upgrade", "pip"])
            rc = self._run_logged_cmd(
                [str(venv_python), "-m", "pip", "install", "-r", str(PROJECT_ROOT / "requirements.txt")]
            )
            if rc != 0:
                raise RuntimeError("pip install -r requirements.txt failed. Check the log above.")

            # Step 3: Write config.json
            self._log_queue.put(("status", (50, "Step 3/6 — Saving initial configuration...")))
            chosen_model = self.var_llm_model.get().strip()
            pull_model = None if chosen_model.startswith("(Skip") or not chosen_model else chosen_model
            cfg_path = _update_config_json(
                callsign=self.var_callsign.get(),
                phraseology=self.var_phraseology.get(),
                llm_model=pull_model,
            )
            self._log_queue.put(("log", f"Saved configuration to {cfg_path}"))

            # Step 4: Download Piper voice
            if self.var_download_voice.get():
                self._log_queue.put(("status", (65, "Step 4/6 — Downloading Piper TTS voice model...")))
                rc = self._run_logged_cmd([str(venv_python), "-m", "src.model_downloader"])
                if rc != 0:
                    self._log_queue.put(("log", "[WARNING] Voice download failed; Windows SAPI5 fallback will still work."))
            else:
                self._log_queue.put(("log", "Skipped Piper voice download."))

            # Step 5: Download & index offline Airport DB
            if self.var_download_airports.get():
                self._log_queue.put(("status", (78, "Step 5/6 — Downloading & indexing worldwide Airport Database...")))
                rc = self._run_logged_cmd(
                    [
                        str(venv_python),
                        "-c",
                        (
                            "from pathlib import Path; "
                            "from src.airport_db import AirportDatabase; "
                            "ok = AirportDatabase(Path('models/airports')).ensure_ready(allow_download=True); "
                            "print('Airport DB ready:', ok)"
                        ),
                    ]
                )
                if rc != 0:
                    self._log_queue.put(("log", "[WARNING] Airport DB setup failed; will retry on first run."))
            else:
                self._log_queue.put(("log", "Skipped Airport Database download."))

            # Step 6: Pull Ollama model & create shortcuts
            ollama_exe = _find_ollama()
            if pull_model and ollama_exe:
                self._log_queue.put(("status", (88, f"Step 6/6 — Pulling Ollama model ({pull_model})...")))
                rc = self._run_logged_cmd([ollama_exe, "pull", pull_model])
                if rc != 0:
                    self._log_queue.put(
                        ("log", f"[WARNING] Could not pull '{pull_model}'. Make sure Ollama is running and run: ollama pull {pull_model}")
                    )
            elif pull_model and not ollama_exe:
                self._log_queue.put(
                    ("log", f"[NOTE] Ollama is not installed yet. After installing Ollama, run: ollama pull {pull_model}")
                )

            created_shortcuts: list[str] = []
            if sys.platform == "win32":
                self._log_queue.put(("status", (95, "Creating Windows shortcuts...")))
                launcher_exe = PROJECT_ROOT / "PypitATC.exe"
                setup_exe = PROJECT_ROOT / "PypitATC-Setup.exe"
                venv_pythonw = PROJECT_ROOT / ".venv" / "Scripts" / "pythonw.exe"
                icon_ico = PROJECT_ROOT / "installer" / "pypit_atc.ico"

                if launcher_exe.exists():
                    main_target, main_args = launcher_exe, ""
                elif venv_pythonw.exists():
                    main_target, main_args = venv_pythonw, "-m src.settings_ui"
                else:
                    main_target, main_args = PROJECT_ROOT / "settings.bat", ""

                if setup_exe.exists():
                    setup_target, setup_args = setup_exe, ""
                elif venv_pythonw.exists():
                    setup_target, setup_args = venv_pythonw, "-m src.installer_ui"
                else:
                    setup_target, setup_args = PROJECT_ROOT / "install.bat", ""

                if self.var_desktop_shortcuts.get():
                    desktop = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
                    _create_windows_shortcut(
                        desktop / "PypitATC.lnk",
                        main_target,
                        PROJECT_ROOT,
                        "Open PypitATC Launcher & Local AI ATC Companion",
                        arguments=main_args,
                        icon_path=icon_ico,
                    )
                    created_shortcuts.append("Desktop")

                if self.var_startmenu_shortcuts.get():
                    appdata = os.environ.get("APPDATA", "")
                    if appdata:
                        start_dir = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "PypitATC"
                        _create_windows_shortcut(
                            start_dir / "PypitATC.lnk",
                            main_target,
                            PROJECT_ROOT,
                            "Open PypitATC Launcher & Local AI ATC Companion",
                            arguments=main_args,
                            icon_path=icon_ico,
                        )
                        _create_windows_shortcut(
                            start_dir / "PypitATC Setup Wizard.lnk",
                            setup_target,
                            PROJECT_ROOT,
                            "Re-run PypitATC Setup & Model Downloader",
                            arguments=setup_args,
                            icon_path=icon_ico,
                        )
                        created_shortcuts.append("Start Menu")

            self._log_queue.put(("status", (100, "Installation complete!")))
            shortcut_note = (
                f"Shortcuts created on: {', '.join(created_shortcuts)}.\n"
                if created_shortcuts
                else ""
            )
            summary = (
                f"PypitATC has been installed in:\n{PROJECT_ROOT}\n\n"
                f"Callsign: {self.var_callsign.get().strip() or 'N172SP'} ({self.var_phraseology.get()})\n"
                f"{shortcut_note}\n"
                "Launch the PypitATC Launcher anytime from your Desktop or Start Menu shortcut."
            )
            self._log_queue.put(("done", (True, summary)))
        except Exception as exc:
            self._log_queue.put(("log", f"[ERROR] {exc}"))
            self._log_queue.put(("done", (False, str(exc))))

    # --- Launch Helpers ---

    def _launch_settings(self) -> None:
        if sys.platform == "win32":
            launcher_exe = PROJECT_ROOT / "PypitATC.exe"
            venv_pythonw = PROJECT_ROOT / ".venv" / "Scripts" / "pythonw.exe"
            if launcher_exe.exists():
                subprocess.Popen([str(launcher_exe)], cwd=str(PROJECT_ROOT))
            elif venv_pythonw.exists():
                subprocess.Popen([str(venv_pythonw), "-m", "src.settings_ui"], cwd=str(PROJECT_ROOT))
            else:
                subprocess.Popen(["cmd", "/c", "start", "", str(PROJECT_ROOT / "settings.bat")], cwd=str(PROJECT_ROOT))
        self.root.destroy()

    def _launch_app(self) -> None:
        self._launch_settings()


def main() -> int:
    root = tk.Tk()
    InstallerWizard(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
