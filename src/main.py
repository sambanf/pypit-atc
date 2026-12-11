"""Main entry point and Push-to-Talk ATC loop for PypitATC."""

from __future__ import annotations

import argparse
import signal
import sys
import threading
import time

from src import __version__
from src.airport_db import AirportDatabase
from src.audio_io import AudioIO, AudioIOError, list_audio_devices
from src.config import AppConfig, ConfigError, load_config
from src.llm_atc import LLMError, OllamaATC
from src.model_downloader import ModelDownloadError
from src.stt import LocalSTT, STTError
from src.telemetry import TelemetryError, TelemetryReader
from src.tts import LocalTTS, TTSError


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        prog="pypit-atc",
        description="PypitATC — Local offline AI ATC companion for Microsoft Flight Simulator 2024.",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to config.json (defaults to ./config.json).",
    )
    parser.add_argument(
        "--mock-sim",
        action="store_true",
        help="Run with simulated aircraft telemetry (no MSFS 2024 required).",
    )
    parser.add_argument(
        "--list-devices",
        action="store_true",
        help="List available microphone and speaker/headset devices and exit.",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Override Ollama model name (e.g., qwen2.5:1.5b or qwen2.5:3b).",
    )
    parser.add_argument(
        "--text-mode",
        action="store_true",
        help="Type pilot transmissions in the terminal instead of using Push-to-Talk microphone.",
    )
    parser.add_argument(
        "--settings",
        action="store_true",
        help="Open the desktop Settings UI to edit config.json before launching.",
    )
    return parser.parse_args(argv)


def _print_banner(cfg: AppConfig, mock_sim: bool, text_mode: bool) -> None:
    """Print startup summary so the pilot can verify active settings at a glance."""
    sim_label = "MOCK MODE (--mock-sim)" if mock_sim else "MSFS 2024 (SimConnect)"
    input_label = "Terminal text input (--text-mode)" if text_mode else f"Hold [{cfg.ptt_key}]"
    print("=" * 64)
    print(f"  PypitATC v{__version__} — Local AI ATC Companion")
    print("=" * 64)
    print(f"  Callsign    : {cfg.aircraft_callsign} ({cfg.llm.phraseology})")
    print(f"  Telemetry   : {sim_label}")
    print(f"  Input       : {input_label}")
    print(f"  STT Model   : faster-whisper ({cfg.stt.model_size}, {cfg.stt.device})")
    print(f"  ATC Brain   : Ollama ({cfg.llm.model})")
    print(f"  TTS Voice   : {cfg.tts.voice_name} (VHF filter: {'ON' if cfg.tts.vhf_filter_enabled else 'OFF'})")
    print("=" * 64)
    print("  Press Ctrl+C at any time to exit.\n", flush=True)


def run_app(args: argparse.Namespace) -> int:
    """Initialize all local subsystems and execute the main ATC interaction loop."""
    if args.list_devices:
        print(list_audio_devices())
        return 0

    if args.settings:
        from src.settings_ui import open_settings_ui

        should_launch = open_settings_ui(config_path=args.config, allow_launch=True)
        if not should_launch:
            return 0

    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        print(f"[CONFIG ERROR] {exc}", file=sys.stderr)
        return 1

    if args.model:
        cfg.llm.model = args.model.strip()

    mock_sim = bool(args.mock_sim or cfg.simconnect.mock_mode)
    _print_banner(cfg, mock_sim=mock_sim, text_mode=args.text_mode)

    stop_event = threading.Event()

    def _handle_sigint(_signum: int, _frame: object) -> None:
        stop_event.set()
        print("\n[PypitATC] Shutting down...", flush=True)

    signal.signal(signal.SIGINT, _handle_sigint)

    airport_db = AirportDatabase(cfg.resolve_path("models/airports"))
    telemetry_reader = TelemetryReader(
        cfg.simconnect, mock_mode=mock_sim, airport_db=airport_db
    )
    atc_brain = OllamaATC(cfg.llm, aircraft_callsign=cfg.aircraft_callsign)
    tts_engine = LocalTTS(cfg.tts, voices_dir=cfg.resolve_path(cfg.tts.voices_dir))
    stt_engine = LocalSTT(cfg.stt, download_root=cfg.resolve_path(cfg.stt.download_root))

    try:
        audio_io = AudioIO(cfg.audio, ptt_key=cfg.ptt_key)

        print("[Init] Checking offline airport database...", flush=True)
        airport_db.ensure_ready(allow_download=True)

        print("[Init] Checking Ollama connection...", flush=True)
        atc_brain.check_connection()

        print("[Init] Connecting telemetry...", flush=True)
        telemetry_reader.connect()
        print("[Init] Telemetry connected (fetches from MSFS only when PTT is pressed).", flush=True)

        if not args.text_mode:
            print("[Init] Loading faster-whisper STT model...", flush=True)
            stt_engine.load()

        print("[Init] Loading Piper TTS voice model...", flush=True)
        tts_engine.load()
    except (AudioIOError, TelemetryError, LLMError, STTError, TTSError, ModelDownloadError) as exc:
        print(f"\n[STARTUP ERROR] {exc}", file=sys.stderr)
        telemetry_reader.close()
        return 1

    print("\n[Ready] Radio tuned and standing by.", flush=True)
    if args.text_mode:
        print("[Ready] Type a radio call and press Enter (type 'quit' to exit, 'reset' to clear history).\n")
    else:
        print(f"[Ready] Hold [{cfg.ptt_key}] to speak to ATC.\n", flush=True)

    try:
        while not stop_event.is_set():
            pilot_text = ""
            telemetry = None

            if args.text_mode:
                try:
                    pilot_text = input("PILOT > ").strip()
                except EOFError:
                    break
                if not pilot_text:
                    continue
                if pilot_text.lower() in {"quit", "exit"}:
                    break
                if pilot_text.lower() == "reset":
                    atc_brain.clear_history()
                    print("[PypitATC] Conversation history cleared.\n", flush=True)
                    continue
                try:
                    telemetry = telemetry_reader.read()
                    print(f"[SIM]   {telemetry.summary_line()}", flush=True)
                except TelemetryError as exc:
                    print(f"[TELEMETRY ERROR] {exc}", file=sys.stderr)
                    continue
            else:
                ptt_snapshot: list[object] = [None]
                ptt_error: list[TelemetryError | None] = [None]
                ptt_thread: list[threading.Thread | None] = [None]

                def _fetch_on_ptt_press() -> None:
                    def _worker() -> None:
                        try:
                            ptt_snapshot[0] = telemetry_reader.read()
                        except TelemetryError as exc:
                            ptt_error[0] = exc

                    thread = threading.Thread(target=_worker, daemon=True)
                    ptt_thread[0] = thread
                    thread.start()

                try:
                    audio = audio_io.record_push_to_talk(
                        stop_event=stop_event,
                        on_ptt_press=_fetch_on_ptt_press,
                    )
                except AudioIOError as exc:
                    print(f"[AUDIO ERROR] {exc}", file=sys.stderr)
                    time.sleep(1.0)
                    continue

                if stop_event.is_set():
                    break
                if audio is None:
                    continue

                t0 = time.monotonic()
                try:
                    pilot_text = stt_engine.transcribe(audio, sample_rate=cfg.audio.sample_rate)
                except STTError as exc:
                    print(f"[STT ERROR] {exc}", file=sys.stderr)
                    continue

                if not pilot_text:
                    print("[STT] No speech detected. Please try again.\n", flush=True)
                    continue
                print(f"[PILOT] ({time.monotonic() - t0:.2f}s) {pilot_text}", flush=True)

                if ptt_thread[0] is not None:
                    ptt_thread[0].join(timeout=max(2.0, cfg.simconnect.poll_timeout_seconds))
                if ptt_error[0] is not None:
                    print(f"[TELEMETRY ERROR] {ptt_error[0]}", file=sys.stderr)
                    continue
                if ptt_snapshot[0] is None:
                    print("[TELEMETRY ERROR] Timed out reading telemetry on PTT press.", file=sys.stderr)
                    continue
                telemetry = ptt_snapshot[0]
                print(f"[SIM]   {telemetry.summary_line()}", flush=True)

            # Query local Ollama ATC brain.
            t_llm = time.monotonic()
            try:
                atc_reply = atc_brain.generate_atc_reply(pilot_text, telemetry)
            except LLMError as exc:
                print(f"[LLM ERROR] {exc}", file=sys.stderr)
                continue

            if not atc_reply:
                print("[ATC] (No response generated)\n", flush=True)
                continue
            print(f"[ATC]   ({time.monotonic() - t_llm:.2f}s) {atc_reply}", flush=True)

            # Synthesize and play VHF-filtered radio audio.
            try:
                speech_pcm, speech_sr = tts_engine.synthesize(atc_reply)
                audio_io.play_audio(speech_pcm, speech_sr)
            except (TTSError, AudioIOError) as exc:
                print(f"[TTS/AUDIO ERROR] {exc}", file=sys.stderr)

            print(flush=True)
    except KeyboardInterrupt:
        print("\n[PypitATC] Shutting down...", flush=True)
    finally:
        telemetry_reader.close()

    print("[PypitATC] Radio off. Fly safe!", flush=True)
    return 0


def main() -> int:
    """CLI entry point."""
    return run_app(parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
