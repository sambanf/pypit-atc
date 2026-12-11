<p align="center">
  <img src="installer/logo.jpg" alt="PypitATC — Local AI Flight Simulator ATC" width="260" />
</p>

# PypitATC — Local AI ATC Companion for MSFS 2024

**PypitATC** is a 100% local, offline AI Air Traffic Control (ATC) companion for **Microsoft Flight Simulator 2024**. Hold your Push-to-Talk (PTT) key, speak naturally to ATC, and hear crisp, realistic aviation radio responses powered entirely by local AI models running on your own PC — no subscriptions, no cloud API keys, and no external FFmpeg installation required.

---

## 1. Overview & Key Features

* **100% Local & Offline:** Speech recognition (`faster-whisper`), ATC reasoning (`Ollama`), and voice synthesis (`Piper TTS`) all run locally on your Windows PC. Once models are downloaded, no internet connection is needed to fly.
* **Cross-Aircraft Compatibility (MSFS 2024):** Reads universal core SimVars over SimConnect (`latitude`, `longitude`, `indicated altitude`, `indicated airspeed`, `true heading`, `on ground`, `COM1 active frequency`, and `transponder squawk`) so it works seamlessly with default and third-party aircraft alike.
* **Authentic VHF Radio Audio Filter:** Applies a real-time 300 Hz – 3400 Hz bandpass filter, subtle transceiver compression, and faint VHF static to Piper TTS output so ATC sounds like a real cockpit radio.
* **FAA & ICAO Phraseology:** Tuned with a concise ATC system prompt and a sliding conversation memory window (last 8 exchanges by default) to keep radio calls short, realistic, and aware of your flight context.
* **Easy Setup & Offline Test Mode:** Includes one-click `setup.bat` / `run.bat` scripts and a `--mock-sim` mode so you can test the full voice pipeline even when MSFS 2024 is closed.

---

## 2. System Architecture

```text
+-------------+      +----------------+      +----------------------+
|   Mic PTT   | ---> | Faster-Whisper | ---> |  SimConnect + Ollama |
| (sounddev)  |      |   (Local STT)  |      | (Live Telemetry+LLM) |
+-------------+      +----------------+      +----------------------+
                                                        |
                                                        v
+-------------+      +----------------+      +----------------------+
|   Headset   | <--- |   VHF Filter   | <--- |      Piper TTS       |
| (sounddev)  |      | (300-3400 Hz)  |      |     (Local Voice)    |
+-------------+      +----------------+      +----------------------+
```

* **No External FFmpeg Needed:** Audio is captured from your microphone as in-memory PCM (`numpy` arrays), transcribed directly by `faster-whisper`, synthesized to in-memory PCM by `piper-tts`, filtered with `scipy.signal`, and played directly to your headset via `sounddevice`.

---

## 3. System Prerequisites

Before installing PypitATC, make sure you have:

1. **Windows 10 or Windows 11** (64-bit)
2. **Python 3.12 (64-bit):** Download from [python.org/downloads](https://www.python.org/downloads/). During installation, make sure to check **"Add python.exe to PATH"**.
3. **Ollama:** Download and install from [ollama.com](https://ollama.com).
4. **Microsoft Flight Simulator 2024** *(optional if you only want to test using `--mock-sim`)*.

---

## 4. Quick Installation Guide

### Option A: Guided GUI Setup Wizard (Recommended)

1. **Download the latest `.zip` release** (`PypitATC-*-Windows.zip`) from the **GitHub Releases** page (or clone this repository) and **extract** the `PypitATC` folder to a permanent location on your PC (for example, `C:\Users\<YourName>\PypitATC`).
2. **Double-click `install.bat`** inside the extracted folder to open the **PypitATC Setup Wizard**:
   * Checks prerequisites (Python 3.12 & Ollama, with one-click `winget` install if missing).
   * Lets you pick your Aircraft Callsign, FAA/ICAO phraseology, and Ollama ATC model (`qwen2.5:1.5b` or `qwen2.5:3b`).
   * Automatically creates `.venv`, installs dependencies, downloads the Piper voice and offline worldwide Airport Database (runways & frequencies), pulls the Ollama model, and creates **Desktop & Start Menu shortcuts** with the PypitATC icon.
3. **Launch PypitATC** from your Desktop or Start Menu shortcut:
   * Opens the **PypitATC Launcher** GUI — works even when MSFS 2024, Ollama, or models are offline so you can check readiness status, download missing models via **Setup / Models**, and customize all settings before clicking **Launch ATC**.

### Option B: Command-Line Setup (`setup.bat`)

1. **Double-click `setup.bat`** to create `.venv`, install Python dependencies, create `config.json`, download the default Piper TTS voice, and index the offline Airport Database.
2. **Download an Ollama ATC model:**
   ```powershell
   ollama pull qwen2.5:1.5b
   ```
3. **Configure & Launch:**
   * Double-click **`settings.bat`** to open the PypitATC Launcher & Settings UI, or launch **`run.bat`** directly while in MSFS 2024.

---

## 5. Usage & Configuration

### Useful Launch Commands

Run these from a terminal inside the `PypitATC` folder:

| Command | What it does |
| :--- | :--- |
| `install.bat` | Opens the interactive GUI Setup Wizard (dependencies, airport DB, voice, Ollama model, shortcuts). |
| `settings.bat` | Opens the **PypitATC Launcher** GUI (live readiness status, visual `config.json` editor, and **Launch ATC**). |
| `run.bat` | Starts PypitATC connected to live MSFS 2024 telemetry (fetches from SimConnect only when PTT is pushed). |
| `run.bat --settings` | Opens the Settings UI first, with a **Save & Launch ATC** button. |
| `run.bat --mock-sim` | Runs with simulated aircraft telemetry (parked at KSEA) so you can test Mic -> STT -> Ollama -> TTS without opening MSFS 2024. |
| `run.bat --list-devices` | Prints all detected microphones and speakers/headsets with their device index numbers. |
| `run.bat --mock-sim --text-mode` | Lets you type radio calls in the terminal (no microphone or MSFS needed) to test Ollama + Piper TTS + VHF radio audio. |
| `run.bat --model qwen2.5:3b` | Overrides the Ollama model for this session (e.g., switch between `qwen2.5:1.5b` and `qwen2.5:3b`). |

### Understanding `config.json`

After running `setup.bat`, edit `config.json` with Notepad or any text editor to customize PypitATC:

```json
{
  "ptt_key": "right_ctrl",
  "aircraft_callsign": "N172SP",
  "audio": {
    "input_device": null,
    "output_device": null,
    "sample_rate": 16000,
    "min_recording_seconds": 0.4,
    "max_recording_seconds": 30.0
  },
  "stt": {
    "model_size": "base.en",
    "device": "auto",
    "compute_type": "int8",
    "language": "en",
    "download_root": "models/whisper"
  },
  "llm": {
    "ollama_url": "http://localhost:11434/api/chat",
    "model": "qwen2.5:1.5b",
    "timeout_seconds": 60,
    "temperature": 0.3,
    "max_history_turns": 8,
    "phraseology": "FAA"
  },
  "tts": {
    "backend": "auto",
    "voice_name": "en_US-lessac-medium",
    "voices_dir": "voices",
    "sapi_voice": null,
    "length_scale": 0.95,
    "vhf_filter_enabled": true,
    "vhf_lowcut_hz": 300.0,
    "vhf_highcut_hz": 3400.0,
    "vhf_noise_level": 0.008
  },
  "simconnect": {
    "poll_timeout_seconds": 2.0,
    "mock_mode": false
  }
}
```

#### Key Settings Explained

* **`ptt_key`**: The keyboard key you hold to talk. Supported examples:
  * Modifier / special keys: `"right_ctrl"`, `"left_ctrl"`, `"right_alt"`, `"caps_lock"`, `"scroll_lock"`, `"space"`, `"tab"`, `"insert"`, `"pause"`, `"f8"`, `"f12"`
  * Single letter keys: `"v"`, `"t"` *(pick a key not bound to a conflicting cockpit action in MSFS)*
* **`aircraft_callsign`**: Your default callsign (e.g., `"N172SP"`, `"Skyhawk 421"`, `"Speedbird 117"`).
* **`audio.input_device` / `audio.output_device`**: Leave as `null` to use your Windows default microphone and headset, or set to a specific device index number shown by `run.bat --list-devices` (e.g., `2`).
* **`stt.model_size`**: `"tiny.en"` (fastest), `"base.en"` (recommended balance), or `"small.en"` (higher accuracy). Models are downloaded automatically into `models/whisper/`.
* **`llm.model`**: Any Ollama chat model you have pulled locally (e.g., `"qwen2.5:1.5b"` for lightweight PCs, or `"qwen2.5:3b"` / `"gemma3:4b"` for stronger hardware). You can also override it per run with `--model`.
* **`llm.phraseology`**: Set to `"FAA"` (US style) or `"ICAO"` (international style).
* **`llm.max_history_turns`**: Number of recent pilot/ATC exchanges remembered (default `8`, recommended `6`–`10`).
* **`tts.backend`**: `"auto"` (default — uses Piper TTS and automatically falls back to Windows' built-in signed SAPI5 voice if Application Control blocks Piper's native `espeakbridge` DLL), `"piper"`, or `"windows"`.
* **`tts.voice_name`** / **`tts.sapi_voice`**: Piper voice name (e.g., `"en_US-lessac-medium"`, `"en_US-lessac-low"`) or Windows SAPI5 voice name (e.g., `"Microsoft Zira Desktop"`, `"Microsoft Hazel Desktop"`). Missing Piper voices are downloaded automatically into `voices/`.
* **`tts.vhf_filter_enabled` / `tts.vhf_noise_level`**: Toggle the 300–3400 Hz VHF radio effect or adjust static level (`0.0` for clean bandpass audio with no static).

---

## 6. Common Troubleshooting

### "Could not connect to Microsoft Flight Simulator 2024 via SimConnect"
* Make sure **MSFS 2024 is running** and you are loaded into the cockpit (not stuck on the main menu).
* If you just want to test PypitATC without launching the simulator, run `run.bat --mock-sim`.

### "Cannot reach Ollama at http://localhost:11434" or "model is not installed"
* Ensure the **Ollama** application is running in your Windows system tray, or start it manually with `ollama serve`.
* Pull the model configured in `config.json`:
  ```powershell
  ollama pull qwen2.5:3b
  ```
* Verify installed models with `ollama list`.

### Wrong Microphone or ATC Audio Playing on Speakers Instead of Headset
1. Run `run.bat --list-devices` to see all audio devices and their index numbers:
   ```text
   [ 1] Headset Microphone (IN:1, DEFAULT_IN)
   [ 4] Headset Earphone (OUT:2, DEFAULT_OUT)
   ```
2. Open `config.json` and set `"input_device": 1` and `"output_device": 4` (using your own numbers).

### Push-to-Talk Key Does Not Trigger While MSFS Is Focused
* PypitATC uses `pynput`, which normally works without Administrator privileges. However, if you run MSFS 2024 **as Administrator**, Windows blocks non-elevated apps from seeing global keystrokes. Either run MSFS 2024 normally (non-admin) or launch `run.bat` from an elevated terminal.

### Piper Voice Download Failed During `setup.bat`
* Make sure you have an active internet connection for the initial download, then retry:
  ```powershell
  .venv\Scripts\python.exe -m src.model_downloader
  ```

---

## Project Structure

```text
PypitATC/
├── .gitignore
├── README.md
├── requirements.txt
├── install.bat                 # Guided GUI Setup Wizard launcher
├── setup.bat                   # Command-line setup script
├── settings.bat                # PypitATC Launcher & Settings UI
├── run.bat                     # Direct CLI launch for live ATC session
├── config.example.json
├── installer/
│   ├── build_zip.ps1           # Builds Smart-App-Control-friendly Windows .zip
│   ├── build_launchers.bat     # Builds .NET 10 PypitATC.exe & PypitATC-Setup.exe
│   ├── build_installer.bat     # Compiles Inno Setup .exe installer
│   ├── build_logo_assets.ps1   # Generates pypit_atc.ico & UI logo PNG from logo.jpg
│   ├── PypitATC.iss            # Inno Setup 6 installer script
│   ├── PypitATC.Launcher/      # .NET 10 Launcher .csproj
│   └── PypitATC.Setup/         # .NET 10 Setup Launcher .csproj
├── models/                     # Local Whisper & offline Airport DB (gitignored)
├── voices/                     # Piper TTS .onnx & .onnx.json files (gitignored)
└── src/
    ├── __init__.py
    ├── main.py                 # Entry point & PTT -> STT -> Telemetry -> LLM -> TTS loop
    ├── settings_ui.py          # PypitATC Launcher & Settings GUI
    ├── installer_ui.py         # Interactive GUI Setup & Model Downloader Wizard
    ├── airport_db.py           # Offline worldwide OurAirports SQLite database
    ├── config.py               # Configuration loader & validator
    ├── telemetry.py            # MSFS 2024 SimConnect telemetry reader + mock mode
    ├── audio_io.py             # Push-to-Talk recorder & audio playback (sounddevice/pynput)
    ├── stt.py                  # Local Speech-to-Text (faster-whisper, no FFmpeg)
    ├── llm_atc.py              # Local Ollama client with FAA/ICAO ATC prompt & history
    ├── tts.py                  # Local Piper TTS + Windows SAPI5 fallback + VHF filter
    └── model_downloader.py     # Automatic Piper TTS voice downloader
```

---

## License & Code Signing Policy

* **License:** PypitATC is open-source software licensed under the [MIT License](LICENSE).
* **Code Signing:** Free code signing for official Windows releases is provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).
* **Team & Privacy:** Maintained by `sambanf` (commit & release approval). PypitATC runs 100% locally and does not send any user audio, telemetry, or personal data to external servers.
