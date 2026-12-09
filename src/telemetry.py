"""Aircraft telemetry reader for MSFS 2024 via SimConnect (with mock mode)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from src.config import SimConnectConfig


class TelemetryError(RuntimeError):
    """Raised when SimConnect fails to connect or read aircraft telemetry."""


@dataclass(slots=True)
class AircraftTelemetry:
    """Snapshot of core aircraft telemetry from MSFS 2024."""

    latitude: float
    longitude: float
    indicated_altitude_ft: float
    airspeed_indicated_kts: float
    heading_true_deg: float
    on_ground: bool
    com1_active_freq_mhz: float
    transponder_code: str
    is_mock: bool = False

    def to_prompt_context(self, callsign: str) -> str:
        """Format telemetry as a compact block for injection into the ATC prompt."""
        phase = "ON GROUND" if self.on_ground else "AIRBORNE"
        hdg = int(round(self.heading_true_deg)) % 360
        if hdg == 0:
            hdg = 360
        return (
            f"Callsign: {callsign}\n"
            f"Position: {self.latitude:.4f}, {self.longitude:.4f} ({phase})\n"
            f"Indicated Altitude: {int(round(self.indicated_altitude_ft))} ft\n"
            f"Indicated Airspeed: {int(round(self.airspeed_indicated_kts))} kts\n"
            f"Heading (True): {hdg:03d} deg\n"
            f"COM1 Active Frequency: {self.com1_active_freq_mhz:.3f} MHz\n"
            f"Transponder Squawk: {self.transponder_code}"
        )

    def summary_line(self) -> str:
        """Return a single-line status string for terminal logging."""
        state = "GND" if self.on_ground else "AIR"
        hdg = int(round(self.heading_true_deg)) % 360 or 360
        tag = "[MOCK] " if self.is_mock else ""
        return (
            f"{tag}{state} | ALT {int(round(self.indicated_altitude_ft))} ft | "
            f"IAS {int(round(self.airspeed_indicated_kts))} kt | HDG {hdg:03d} | "
            f"COM1 {self.com1_active_freq_mhz:.3f} | XPDR {self.transponder_code}"
        )


class TelemetryReader:
    """Reads cross-aircraft SimVars from MSFS 2024 or returns mock data."""

    # Mapping of friendly keys to python-simconnect SimVar identifiers.
    _SIMVARS: dict[str, str] = {
        "latitude": "PLANE_LATITUDE",
        "longitude": "PLANE_LONGITUDE",
        "altitude": "INDICATED_ALTITUDE",
        "airspeed": "AIRSPEED_INDICATED",
        "heading": "PLANE_HEADING_DEGREES_TRUE",
        "on_ground": "SIM_ON_GROUND",
        "com1_freq": "COM_ACTIVE_FREQUENCY:1",
        "transponder": "TRANSPONDER_CODE:1",
    }

    def __init__(self, config: SimConnectConfig, mock_mode: bool | None = None) -> None:
        self._config = config
        self.mock_mode = config.mock_mode if mock_mode is None else mock_mode
        self._sm: Any = None
        self._aq: Any = None
        self._heading_in_radians: bool = False

    def connect(self) -> None:
        """Establish a SimConnect session with MSFS 2024 (no-op in mock mode)."""
        if self.mock_mode:
            return

        try:
            from SimConnect import AircraftRequests, SimConnect
        except ImportError as exc:
            raise TelemetryError(
                "SimConnect package is not installed. Run setup.bat or `pip install SimConnect`."
            ) from exc

        try:
            self._sm = SimConnect()
            timeout_ms = max(250, int(self._config.poll_timeout_seconds * 1000))
            self._aq = AircraftRequests(self._sm, _time=timeout_ms)
            self._heading_in_radians = self._detect_heading_unit_is_radians()
        except Exception as exc:
            self._sm = None
            self._aq = None
            raise TelemetryError(
                "Could not connect to Microsoft Flight Simulator 2024 via SimConnect. "
                "Make sure MSFS 2024 is running and you are loaded into a flight, "
                "or launch PipitATC with --mock-sim to test offline."
            ) from exc

    def _detect_heading_unit_is_radians(self) -> bool:
        """Inspect SimConnect's SimVar definition to check whether heading is in radians."""
        if self._aq is None:
            return False
        try:
            req = self._aq.find("PLANE_HEADING_DEGREES_TRUE")
            if req is not None and hasattr(req, "definitions"):
                for definition in req.definitions:
                    if len(definition) >= 2 and b"radian" in bytes(definition[1]).lower():
                        return True
        except Exception:
            pass
        return False

    def _get_var(self, name: str, default: float) -> float:
        """Safely query a single SimVar from AircraftRequests."""
        if self._aq is None:
            return default
        try:
            val = self._aq.get(name)
            if val is None:
                return default
            return float(val)
        except Exception:
            return default

    @staticmethod
    def _format_squawk(raw_value: float) -> str:
        """Format a SimConnect transponder value as a 4-digit octal squawk code."""
        code = int(round(raw_value))
        if code < 0:
            return "1200"
        # Some SimConnect wrappers return raw BCO16 (hex-encoded decimal digits).
        if code > 7777:
            hex_str = f"{code:04x}"
            if all(ch in "01234567" for ch in hex_str):
                return hex_str
        return f"{code:04d}"[-4:]

    def read(self) -> AircraftTelemetry:
        """Read current aircraft telemetry (or return realistic mock telemetry)."""
        if self.mock_mode:
            return self._mock_telemetry()

        if self._aq is None:
            self.connect()

        lat = self._get_var(self._SIMVARS["latitude"], 0.0)
        lon = self._get_var(self._SIMVARS["longitude"], 0.0)
        alt = self._get_var(self._SIMVARS["altitude"], 0.0)
        ias = self._get_var(self._SIMVARS["airspeed"], 0.0)
        hdg = self._get_var(self._SIMVARS["heading"], 0.0)
        if self._heading_in_radians:
            hdg = math.degrees(hdg) % 360.0

        on_ground_raw = self._get_var(self._SIMVARS["on_ground"], 1.0)
        com1 = self._get_var(self._SIMVARS["com1_freq"], 118.300)
        xpdr_raw = self._get_var(self._SIMVARS["transponder"], 1200.0)

        return AircraftTelemetry(
            latitude=lat,
            longitude=lon,
            indicated_altitude_ft=alt,
            airspeed_indicated_kts=max(0.0, ias),
            heading_true_deg=hdg % 360.0,
            on_ground=bool(round(on_ground_raw)),
            com1_active_freq_mhz=com1,
            transponder_code=self._format_squawk(xpdr_raw),
            is_mock=False,
        )

    @staticmethod
    def _mock_telemetry() -> AircraftTelemetry:
        """Return realistic mock telemetry parked at Seattle-Tacoma (KSEA)."""
        return AircraftTelemetry(
            latitude=47.4489,
            longitude=-122.3094,
            indicated_altitude_ft=433.0,
            airspeed_indicated_kts=0.0,
            heading_true_deg=160.0,
            on_ground=True,
            com1_active_freq_mhz=121.700,
            transponder_code="1200",
            is_mock=True,
        )

    def close(self) -> None:
        """Release the SimConnect handle cleanly."""
        if self._sm is not None:
            try:
                self._sm.exit()
            except Exception:
                pass
            self._sm = None
            self._aq = None
