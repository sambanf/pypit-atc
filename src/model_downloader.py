"""Automated downloader for official Piper TTS voice models (.onnx & .onnx.json)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import requests

from src.config import load_config

PIPER_VOICES_BASE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main"


class ModelDownloadError(RuntimeError):
    """Raised when a Piper voice model cannot be parsed or downloaded."""


def build_piper_voice_urls(voice_name: str) -> tuple[str, str]:
    """Build Hugging Face download URLs for a standard Piper voice name.

    Example: ``en_US-lessac-medium`` ->
    ``.../en/en_US/lessac/medium/en_US-lessac-medium.onnx`` and ``.onnx.json``.
    """
    parts = voice_name.strip().split("-")
    if len(parts) < 3:
        raise ModelDownloadError(
            f"Invalid Piper voice name '{voice_name}'. "
            "Expected format '<locale>-<speaker>-<quality>', e.g., 'en_US-lessac-medium'."
        )

    locale = parts[0]  # e.g., en_US
    quality = parts[-1]  # e.g., medium
    speaker = "-".join(parts[1:-1])  # supports hyphenated speaker names
    lang_family = locale.split("_")[0].lower()  # e.g., en

    rel_base = f"{lang_family}/{locale}/{speaker}/{quality}/{voice_name}"
    onnx_url = f"{PIPER_VOICES_BASE_URL}/{rel_base}.onnx"
    json_url = f"{PIPER_VOICES_BASE_URL}/{rel_base}.onnx.json"
    return onnx_url, json_url


def _download_file(url: str, dest: Path, timeout: int = 120) -> None:
    """Download a file atomically using a temporary .part file."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(dest.suffix + ".part")

    print(f"[Downloader] Downloading {dest.name} ...", flush=True)
    try:
        with requests.get(url, stream=True, timeout=timeout) as resp:
            if resp.status_code == 404:
                raise ModelDownloadError(
                    f"Voice file not found on Hugging Face (404): {url}\n"
                    "Verify that tts.voice_name in config.json matches an official Piper voice."
                )
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            downloaded = 0

            with tmp_path.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    downloaded += len(chunk)
                    if total > 0:
                        pct = (downloaded / total) * 100.0
                        print(f"\r[Downloader] {dest.name}: {pct:5.1f}%", end="", flush=True)
            if total > 0:
                print()
        tmp_path.replace(dest)
    except Exception as exc:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        if isinstance(exc, ModelDownloadError):
            raise
        raise ModelDownloadError(f"Failed to download {url}: {exc}") from exc


def ensure_voice_model(voice_name: str, voices_dir: Path) -> tuple[Path, Path]:
    """Ensure the Piper ``.onnx`` and ``.onnx.json`` files exist locally, downloading if needed."""
    voices_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = voices_dir / f"{voice_name}.onnx"
    json_path = voices_dir / f"{voice_name}.onnx.json"

    if onnx_path.exists() and json_path.exists():
        return onnx_path, json_path

    onnx_url, json_url = build_piper_voice_urls(voice_name)
    if not onnx_path.exists():
        _download_file(onnx_url, onnx_path)
    if not json_path.exists():
        _download_file(json_url, json_path)

    return onnx_path, json_path


def main() -> int:
    """CLI entry point for downloading the configured (or specified) Piper TTS voice."""
    parser = argparse.ArgumentParser(description="Download Piper TTS voice models for PypitATC.")
    parser.add_argument(
        "--voice",
        type=str,
        default=None,
        help="Piper voice name (defaults to tts.voice_name in config.json).",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Optional path to config.json.",
    )
    args = parser.parse_args()

    try:
        cfg = load_config(args.config)
        voice_name = args.voice or cfg.tts.voice_name
        voices_dir = cfg.resolve_path(cfg.tts.voices_dir)
        onnx_path, json_path = ensure_voice_model(voice_name, voices_dir)
        print(f"[Downloader] Ready: {onnx_path.name} and {json_path.name}")
        return 0
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
