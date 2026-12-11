"""Local Ollama ATC brain with FAA/ICAO phraseology and sliding-window memory."""

from __future__ import annotations

from collections import deque
from urllib.parse import urlparse

import requests

from src.config import LLMConfig
from src.telemetry import AircraftTelemetry


class LLMError(RuntimeError):
    """Raised when Ollama is unreachable, missing the model, or returns an error."""


def _build_system_prompt(phraseology: str, telemetry_block: str) -> str:
    """Build a concise, realistic ATC system prompt enriched with live telemetry."""
    style_note = (
        "Use standard FAA (United States) ATC phraseology (e.g., 'altimeter', 'flight level', 'taxi via')."
        if phraseology == "FAA"
        else "Use standard ICAO international ATC phraseology (e.g., 'QNH', 'flight level', 'line up and wait')."
    )
    return (
        "You are a professional Air Traffic Controller (ATC) speaking on live VHF aviation radio "
        "in Microsoft Flight Simulator 2024.\n"
        f"{style_note}\n"
        "STRICT RULES:\n"
        "- Respond ONLY with the spoken radio transmission. Never include explanations, markdown, "
        "asterisks, stage directions, emojis, or assistant chatter.\n"
        "- Keep transmissions crisp, realistic, and brief (1 to 3 short sentences maximum).\n"
        "- Address the pilot by their callsign and respond appropriately to their phase of flight "
        "(Clearance, Ground, Tower, Departure, Approach, or Center) using the live aircraft telemetry below.\n"
        "- Always use the exact airport ICAO/name, runways, active runway, tuned COM1 facility/station, "
        "wind, and altimeter/QNH reported in the live telemetry below. Never invent or substitute a different airport or runway.\n"
        "- If a pilot transmission is unclear or incomplete, respond with 'Say again' and their callsign.\n"
        "\n"
        "LIVE AIRCRAFT TELEMETRY:\n"
        f"{telemetry_block}"
    )


class OllamaATC:
    """Client for Ollama's /api/chat endpoint with bounded conversation history."""

    def __init__(self, config: LLMConfig, aircraft_callsign: str) -> None:
        self._config = config
        self._callsign = aircraft_callsign
        # Each turn consists of 1 pilot message + 1 ATC reply.
        self._history: deque[dict[str, str]] = deque(maxlen=config.max_history_turns * 2)

    def _base_url(self) -> str:
        parsed = urlparse(self._config.ollama_url)
        return f"{parsed.scheme}://{parsed.netloc}"

    def check_connection(self) -> None:
        """Verify that Ollama is running and the configured model is available locally."""
        tags_url = f"{self._base_url()}/api/tags"
        try:
            response = requests.get(tags_url, timeout=5)
            response.raise_for_status()
        except requests.RequestException as exc:
            raise LLMError(
                f"Cannot reach Ollama at {self._base_url()}. "
                "Make sure Ollama is installed and running (start the Ollama app or run `ollama serve`)."
            ) from exc

        try:
            payload = response.json()
            models = [m.get("name", "") for m in payload.get("models", [])]
        except ValueError:
            return

        target = self._config.model
        # Match exact tag or default ':latest' tag.
        available = any(
            name == target or (":" not in target and name == f"{target}:latest")
            for name in models
        )
        if not available:
            raise LLMError(
                f"Ollama is running, but model '{target}' is not installed locally. "
                f"Pull it first by running:\n  ollama pull {target}"
            )

    def clear_history(self) -> None:
        """Reset conversation history (e.g., when starting a new flight)."""
        self._history.clear()

    def generate_atc_reply(self, pilot_message: str, telemetry: AircraftTelemetry) -> str:
        """Send the pilot's radio call plus live telemetry to Ollama and return the ATC reply."""
        cleaned_pilot = pilot_message.strip()
        if not cleaned_pilot:
            return ""

        system_prompt = _build_system_prompt(
            self._config.phraseology,
            telemetry.to_prompt_context(self._callsign),
        )

        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        messages.extend(self._history)
        messages.append({"role": "user", "content": cleaned_pilot})

        body = {
            "model": self._config.model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": self._config.temperature,
                "num_predict": 120,
            },
        }

        try:
            response = requests.post(
                self._config.ollama_url,
                json=body,
                timeout=self._config.timeout_seconds,
            )
            response.raise_for_status()
            data = response.json()
        except requests.Timeout as exc:
            raise LLMError(
                f"Ollama timed out after {self._config.timeout_seconds}s. "
                "Consider using a smaller model (e.g., qwen2.5:3b) or increasing timeout_seconds."
            ) from exc
        except requests.RequestException as exc:
            raise LLMError(f"Ollama request failed ({self._config.ollama_url}): {exc}") from exc
        except ValueError as exc:
            raise LLMError(f"Ollama returned invalid JSON: {exc}") from exc

        reply = str(data.get("message", {}).get("content", "")).strip()
        # Strip accidental markdown formatting or quotes if the model emits them.
        reply = reply.replace("*", "").replace("`", "").strip().strip('"')

        if reply:
            self._history.append({"role": "user", "content": cleaned_pilot})
            self._history.append({"role": "assistant", "content": reply})

        return reply
