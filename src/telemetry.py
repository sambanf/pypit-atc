"""Aircraft telemetry reader for MSFS 2024 via SimConnect (with mock mode)."""

from __future__ import annotations

import ctypes
import math
import struct
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from src.airport_db import AirportDatabase
from src.config import SimConnectConfig

_EARTH_RADIUS_NM = 3440.065
_METERS_TO_FEET = 3.280839895
_HPA_TO_INHG = 0.0295299830714
_FACILITY_REFRESH_SECONDS = 30.0
_FACILITY_REFRESH_DISTANCE_NM = 10.0


class TelemetryError(RuntimeError):
    """Raised when SimConnect fails to connect or read aircraft telemetry."""


@dataclass(frozen=True, slots=True)
class AirportFacility:
    """An airport entry reported by MSFS 2024 SimConnect facilities list."""

    icao: str
    latitude: float
    longitude: float
    elevation_ft: float


def _haversine_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance between two lat/lon points in nautical miles."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
    )
    return 2.0 * _EARTH_RADIUS_NM * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _initial_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute initial true bearing in degrees [0, 360) from point 1 to point 2."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dlam = math.radians(lon2 - lon1)
    x = math.sin(dlam) * math.cos(phi2)
    y = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlam)
    return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0


def parse_airport_list_payload(payload: bytes, array_size: int) -> list[AirportFacility]:
    """Parse raw SIMCONNECT_DATA_FACILITY_AIRPORT entries from a facilities packet.

    Automatically derives the struct stride from payload length and array_size so it
    works with both 1-byte-packed (33-byte) and 8-byte-aligned (40-byte) structs,
    as well as both FSX (Icao[9]) and MSFS 2020/2024 (Ident[6] + Region[3]) layouts.
    """
    if array_size <= 0 or not payload:
        return []
    stride = len(payload) // array_size
    if stride < 33:
        return []

    airports: list[AirportFacility] = []
    for idx in range(array_size):
        chunk = payload[idx * stride : (idx + 1) * stride]
        if len(chunk) < 33:
            break
        raw_icao = chunk[:9].split(b"\x00", 1)[0]
        icao = raw_icao.decode("ascii", errors="ignore").strip().upper()
        if not icao or not (2 <= len(icao) <= 6) or not icao.isalnum():
            continue
        lat, lon, alt_m = struct.unpack("<ddd", chunk[stride - 24 : stride])
        if not (
            math.isfinite(lat)
            and math.isfinite(lon)
            and math.isfinite(alt_m)
            and -90.0 <= lat <= 90.0
            and -180.0 <= lon <= 180.0
        ):
            continue
        airports.append(
            AirportFacility(
                icao=icao,
                latitude=lat,
                longitude=lon,
                elevation_ft=alt_m * _METERS_TO_FEET,
            )
        )
    return airports


class _NoOpFacilityParent:
    """Prevents python-simconnect's dispatch loop from printing raw facility dumps."""

    def dump(self, _p_list: Any) -> None:
        return


class _AirportFacilityCollector:
    """Listens for SIMCONNECT_RECV_ID_AIRPORT_LIST packets from MSFS 2024."""

    def __init__(self, sm: Any) -> None:
        self._sm = sm
        self.REQUEST_ID = sm.new_request_id()
        self.parent = _NoOpFacilityParent()
        self._lock = threading.Lock()
        self._done_event = threading.Event()
        self._airports: list[AirportFacility] = []
        self._in_progress: list[AirportFacility] = []
        self._last_refresh_time: float = 0.0
        self._last_refresh_pos: tuple[float, float] | None = None
        sm.Facilities.append(self)

    def dump(self, p_data: Any) -> None:
        """Called by python-simconnect's dispatch thread on AIRPORT_LIST packets."""
        try:
            from SimConnect.Enum import SIMCONNECT_RECV_FACILITIES_LIST

            header = ctypes.cast(p_data, ctypes.POINTER(SIMCONNECT_RECV_FACILITIES_LIST)).contents
            dw_size = int(header.dwSize)
            array_size = int(header.dwArraySize)
            entry_number = int(header.dwEntryNumber)
            out_of = int(header.dwOutOf)
            header_size = ctypes.sizeof(SIMCONNECT_RECV_FACILITIES_LIST)

            parsed: list[AirportFacility] = []
            if array_size > 0 and dw_size > header_size:
                payload = ctypes.string_at(
                    ctypes.addressof(header) + header_size,
                    dw_size - header_size,
                )
                parsed = parse_airport_list_payload(payload, array_size)

            with self._lock:
                if entry_number == 0:
                    self._in_progress = []
                self._in_progress.extend(parsed)
                if out_of <= 1 or entry_number >= out_of - 1:
                    self._airports = list(self._in_progress)
                    self._last_refresh_time = time.monotonic()
                    self._done_event.set()
        except Exception:
            self._done_event.set()

    def needs_refresh(self, lat: float, lon: float) -> bool:
        """Return True if the cached airport list is empty, stale, or aircraft moved far."""
        with self._lock:
            if not self._airports:
                return True
            if (time.monotonic() - self._last_refresh_time) >= _FACILITY_REFRESH_SECONDS:
                return True
            if self._last_refresh_pos is not None:
                moved = _haversine_nm(
                    self._last_refresh_pos[0], self._last_refresh_pos[1], lat, lon
                )
                if moved >= _FACILITY_REFRESH_DISTANCE_NM:
                    return True
        return False

    def refresh(self, lat: float, lon: float, timeout_seconds: float = 0.8) -> None:
        """Request the live airport list in the simulator's reality bubble."""
        try:
            from SimConnect.Enum import SIMCONNECT_FACILITY_LIST_TYPE

            self._done_event.clear()
            with self._lock:
                self._last_refresh_pos = (lat, lon)
            self._sm.dll.RequestFacilitiesList(
                self._sm.hSimConnect,
                SIMCONNECT_FACILITY_LIST_TYPE.SIMCONNECT_FACILITY_LIST_TYPE_AIRPORT,
                self.REQUEST_ID.value,
            )
            self._done_event.wait(timeout=max(0.1, timeout_seconds))
        except Exception:
            pass

    def find_nearest(
        self, lat: float, lon: float, limit: int = 3
    ) -> list[tuple[AirportFacility, float, float]]:
        """Return up to `limit` nearest airports as (airport, distance_nm, bearing_deg)."""
        with self._lock:
            airports = list(self._airports)
        if not airports:
            return []

        ranked = [
            (apt, _haversine_nm(lat, lon, apt.latitude, apt.longitude))
            for apt in airports
        ]
        ranked.sort(key=lambda item: item[1])
        return [
            (apt, dist_nm, _initial_bearing_deg(lat, lon, apt.latitude, apt.longitude))
            for apt, dist_nm in ranked[:limit]
        ]


@dataclass(slots=True)
class AircraftTelemetry:
    """Snapshot of core aircraft, airport, radio, and weather telemetry from MSFS 2024."""

    latitude: float
    longitude: float
    indicated_altitude_ft: float
    airspeed_indicated_kts: float
    heading_true_deg: float
    on_ground: bool
    com1_active_freq_mhz: float
    transponder_code: str
    is_mock: bool = False
    nearest_airport_icao: str = ""
    nearest_airport_name: str = ""
    nearest_airport_distance_nm: float | None = None
    nearest_airport_bearing_deg: float | None = None
    nearest_airport_elevation_ft: float | None = None
    nearest_airport_runways: list[str] = field(default_factory=list)
    active_runways: list[str] = field(default_factory=list)
    nearest_airport_frequencies: list[str] = field(default_factory=list)
    nearby_airports: list[str] = field(default_factory=list)
    com1_station_name: str = ""
    com1_station_ident: str = ""
    com1_station_type: str = ""
    wind_direction_deg: float | None = None
    wind_speed_kts: float | None = None
    sea_level_pressure_hpa: float | None = None
    gps_approach_airport: str = ""
    gps_next_waypoint: str = ""

    def _effective_airport_icao(self) -> str:
        """Return the best available airport ICAO from game facilities or COM1 station."""
        return self.nearest_airport_icao or self.com1_station_ident

    def _format_com1_station(self) -> str:
        """Format tuned COM1 station info (name, type, ident) if reported by the sim."""
        parts: list[str] = []
        if self.com1_station_name:
            parts.append(self.com1_station_name)
        if self.com1_station_type:
            parts.append(self.com1_station_type)
        label = " ".join(parts).strip()
        if self.com1_station_ident and self.com1_station_ident not in label:
            label = f"{label} ({self.com1_station_ident})" if label else self.com1_station_ident
        return label

    def to_prompt_context(self, callsign: str) -> str:
        """Format telemetry as a compact block for injection into the ATC prompt."""
        phase = "ON GROUND" if self.on_ground else "AIRBORNE"
        hdg = int(round(self.heading_true_deg)) % 360 or 360

        lines = [f"Callsign: {callsign}"]

        airport_icao = self._effective_airport_icao()
        if airport_icao:
            details: list[str] = []
            if self.nearest_airport_distance_nm is not None:
                if self.nearest_airport_distance_nm < 1.5 and self.on_ground:
                    details.append("at airport")
                else:
                    brg_str = ""
                    if self.nearest_airport_bearing_deg is not None:
                        brg = int(round(self.nearest_airport_bearing_deg)) % 360 or 360
                        brg_str = f", bearing {brg:03d} deg"
                    details.append(f"{self.nearest_airport_distance_nm:.1f} NM away{brg_str}")
            if self.nearest_airport_elevation_ft is not None:
                details.append(f"field elevation {int(round(self.nearest_airport_elevation_ft))} ft")
            suffix = f" ({', '.join(details)})" if details else ""
            name_part = f" - {self.nearest_airport_name}" if self.nearest_airport_name else ""
            lines.append(f"Current/Nearest Airport: {airport_icao}{name_part}{suffix}")

        if self.nearest_airport_runways:
            lines.append(f"Airport Runways: {', '.join(self.nearest_airport_runways)}")
        if self.active_runways:
            lines.append(f"Active Runway (into wind): {', '.join(self.active_runways)}")
        if self.nearest_airport_frequencies:
            lines.append(f"Airport Frequencies: {', '.join(self.nearest_airport_frequencies)}")

        if self.nearby_airports:
            lines.append(f"Other Nearby Airports: {', '.join(self.nearby_airports)}")

        station_label = self._format_com1_station()
        if station_label:
            lines.append(
                f"Tuned COM1 Station: {station_label} on {self.com1_active_freq_mhz:.3f} MHz"
            )
        else:
            lines.append(f"COM1 Active Frequency: {self.com1_active_freq_mhz:.3f} MHz")

        if self.gps_approach_airport or self.gps_next_waypoint:
            fp_parts: list[str] = []
            if self.gps_next_waypoint:
                fp_parts.append(f"Next Waypoint {self.gps_next_waypoint}")
            if self.gps_approach_airport:
                fp_parts.append(f"Approach Airport {self.gps_approach_airport}")
            lines.append(f"Active GPS/Flight Plan: {', '.join(fp_parts)}")

        lines.extend(
            [
                f"Position: {self.latitude:.4f}, {self.longitude:.4f} ({phase})",
                f"Indicated Altitude: {int(round(self.indicated_altitude_ft))} ft",
                f"Indicated Airspeed: {int(round(self.airspeed_indicated_kts))} kts",
                f"Heading (True): {hdg:03d} deg",
            ]
        )

        if self.wind_direction_deg is not None and self.wind_speed_kts is not None:
            w_kts = int(round(self.wind_speed_kts))
            if w_kts <= 1:
                lines.append("Surface/Ambient Wind: Calm")
            else:
                w_dir = int(round(self.wind_direction_deg)) % 360 or 360
                lines.append(f"Surface/Ambient Wind: {w_dir:03d} deg at {w_kts} kts")

        if self.sea_level_pressure_hpa is not None:
            inhg = self.sea_level_pressure_hpa * _HPA_TO_INHG
            lines.append(
                f"Altimeter / QNH: {inhg:.2f} inHg (QNH {int(round(self.sea_level_pressure_hpa))} hPa)"
            )

        lines.append(f"Transponder Squawk: {self.transponder_code}")
        return "\n".join(lines)

    def summary_line(self) -> str:
        """Return a single-line status string for terminal logging."""
        state = "GND" if self.on_ground else "AIR"
        hdg = int(round(self.heading_true_deg)) % 360 or 360
        tag = "[MOCK] " if self.is_mock else ""

        apt = self._effective_airport_icao()
        if apt and self.nearest_airport_distance_nm is not None:
            apt_part = f"APT {apt} ({self.nearest_airport_distance_nm:.1f}NM) | "
        elif apt:
            apt_part = f"APT {apt} | "
        else:
            apt_part = ""

        station_label = self._format_com1_station()
        com_part = (
            f"COM1 {self.com1_active_freq_mhz:.3f} ({station_label})"
            if station_label
            else f"COM1 {self.com1_active_freq_mhz:.3f}"
        )

        return (
            f"{tag}{state} | {apt_part}ALT {int(round(self.indicated_altitude_ft))} ft | "
            f"IAS {int(round(self.airspeed_indicated_kts))} kt | HDG {hdg:03d} | "
            f"{com_part} | XPDR {self.transponder_code}"
        )


class TelemetryReader:
    """Reads cross-aircraft SimVars and live airport facilities from MSFS 2024."""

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
        "wind_dir": "AMBIENT_WIND_DIRECTION",
        "wind_speed": "AMBIENT_WIND_VELOCITY",
        "sea_level_pressure": "SEA_LEVEL_PRESSURE",
        "kohlsman_hg": "KOHLSMAN_SETTING_HG",
        "gps_approach_airport": "GPS_APPROACH_AIRPORT_ID",
        "gps_next_waypoint": "GPS_WP_NEXT_ID",
    }

    # MSFS 2020/2024 Radio SimVars not listed in python-simconnect's legacy RequestList.
    _CUSTOM_STRING_SIMVARS: dict[str, bytes] = {
        "com1_station_name": b"COM ACTIVE FREQ NAME:1",
        "com1_station_ident": b"COM ACTIVE FREQ IDENT:1",
        "com1_station_type": b"COM ACTIVE FREQ TYPE:1",
    }

    def __init__(
        self,
        config: SimConnectConfig,
        mock_mode: bool | None = None,
        airport_db: AirportDatabase | None = None,
    ) -> None:
        self._config = config
        self.mock_mode = config.mock_mode if mock_mode is None else mock_mode
        self._airport_db = airport_db
        self._sm: Any = None
        self._aq: Any = None
        self._heading_in_radians: bool = False
        self._airport_collector: _AirportFacilityCollector | None = None
        self._custom_requests: dict[str, Any] = {}
        self._custom_failures: dict[str, int] = {}

    def connect(self) -> None:
        """Establish a SimConnect session with MSFS 2024 (no-op in mock mode)."""
        if self.mock_mode:
            return

        try:
            from SimConnect import AircraftRequests, Request, SimConnect
        except ImportError as exc:
            raise TelemetryError(
                "SimConnect package is not installed. Run setup.bat or `pip install SimConnect`."
            ) from exc

        try:
            self._sm = SimConnect()
            # Short cache TTL (500ms) so every PTT press reads fresh on-demand telemetry.
            self._aq = AircraftRequests(self._sm, _time=500)
            self._heading_in_radians = self._detect_heading_unit_is_radians()
            self._airport_collector = _AirportFacilityCollector(self._sm)
            self._custom_requests = {
                key: Request((simvar, b"String"), self._sm, _time=500, _attemps=10)
                for key, simvar in self._CUSTOM_STRING_SIMVARS.items()
            }
            self._custom_failures = {key: 0 for key in self._CUSTOM_STRING_SIMVARS}
        except Exception as exc:
            self._sm = None
            self._aq = None
            self._airport_collector = None
            self._custom_requests.clear()
            raise TelemetryError(
                "Could not connect to Microsoft Flight Simulator 2024 via SimConnect. "
                "Make sure MSFS 2024 is running and you are loaded into a flight, "
                "or launch PypitATC with --mock-sim to test offline."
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
        """Safely query a single numeric SimVar from AircraftRequests."""
        if self._aq is None:
            return default
        try:
            val = self._aq.get(name)
            if val is None:
                return default
            return float(val)
        except Exception:
            return default

    def _get_optional_float(self, name: str) -> float | None:
        """Safely query an optional numeric SimVar, returning None if unavailable."""
        if self._aq is None:
            return None
        try:
            val = self._aq.get(name)
            if val is None:
                return None
            fval = float(val)
            return fval if math.isfinite(fval) else None
        except Exception:
            return None

    def _get_string_var(self, name: str) -> str:
        """Safely query a string SimVar from AircraftRequests."""
        if self._aq is None:
            return ""
        try:
            val = self._aq.get(name)
            return self._decode_sim_string(val)
        except Exception:
            return ""

    def _get_custom_string(self, key: str) -> str:
        """Safely query a custom MSFS 2020/2024 string SimVar."""
        if self._custom_failures.get(key, 0) >= 2:
            return ""
        req = self._custom_requests.get(key)
        if req is None:
            return ""
        try:
            val = req.get()
            if val is None:
                self._custom_failures[key] = self._custom_failures.get(key, 0) + 1
                return ""
            self._custom_failures[key] = 0
            return self._decode_sim_string(val)
        except Exception:
            self._custom_failures[key] = self._custom_failures.get(key, 0) + 1
            return ""

    @staticmethod
    def _decode_sim_string(raw: Any) -> str:
        """Decode bytes or string values returned by SimConnect."""
        if raw is None:
            return ""
        if isinstance(raw, bytes):
            return raw.split(b"\x00", 1)[0].decode("utf-8", errors="ignore").strip()
        return str(raw).strip()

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
        """Read current aircraft, airport, radio, and weather telemetry."""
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

        # Live weather / altimeter from MSFS 2024.
        wind_dir = self._get_optional_float(self._SIMVARS["wind_dir"])
        wind_speed = self._get_optional_float(self._SIMVARS["wind_speed"])
        if wind_speed is not None and wind_speed < 0.0:
            wind_speed = 0.0
        wind_dir_norm = wind_dir % 360.0 if wind_dir is not None else None

        slp_hpa = self._get_optional_float(self._SIMVARS["sea_level_pressure"])
        if slp_hpa is None or not (850.0 <= slp_hpa <= 1100.0):
            kohlsman_hg = self._get_optional_float(self._SIMVARS["kohlsman_hg"])
            if kohlsman_hg is not None and 25.0 <= kohlsman_hg <= 33.0:
                slp_hpa = kohlsman_hg / _HPA_TO_INHG
            else:
                slp_hpa = None

        # Live COM1 station info (name/ident/type) from MSFS 2024.
        com1_name = self._get_custom_string("com1_station_name")
        com1_ident = self._get_custom_string("com1_station_ident").upper()
        com1_type = self._get_custom_string("com1_station_type").upper()

        # Airport data: prefer fast local offline database (includes name, runways, frequencies),
        # falling back to SimConnect's RequestFacilitiesList only if DB is unavailable.
        nearest_icao = ""
        nearest_name = ""
        nearest_dist_nm: float | None = None
        nearest_brg_deg: float | None = None
        nearest_elev_ft: float | None = None
        nearest_runways: list[str] = []
        active_runways: list[str] = []
        nearest_freqs: list[str] = []
        nearby_labels: list[str] = []

        if lat != 0.0 or lon != 0.0:
            db_matches = (
                self._airport_db.find_nearest(lat, lon, max_distance_nm=60.0, limit=3)
                if self._airport_db is not None and self._airport_db.is_ready
                else []
            )
            if db_matches:
                primary = db_matches[0]
                nearest_icao = primary.icao
                nearest_name = primary.name
                nearest_dist_nm = primary.distance_nm
                nearest_brg_deg = primary.bearing_deg
                nearest_elev_ft = primary.elevation_ft
                nearest_runways = [rwy.label() for rwy in primary.runways[:6]]
                active_runways = primary.suggest_active_runways(wind_dir_norm)
                nearest_freqs = [freq.label() for freq in primary.frequencies[:8]]

                # If SimConnect did not report the COM1 station name/type, match from DB frequencies.
                matched_freq = primary.match_frequency(com1)
                if matched_freq is not None:
                    if not com1_type:
                        com1_type = matched_freq.freq_type
                    if not com1_name:
                        com1_name = matched_freq.description or primary.name
                    if not com1_ident:
                        com1_ident = primary.icao

                for other in db_matches[1:]:
                    if other.distance_nm <= 30.0:
                        nearby_labels.append(f"{other.icao} ({other.distance_nm:.1f} NM)")
            elif self._airport_collector is not None:
                if self._airport_collector.needs_refresh(lat, lon):
                    self._airport_collector.refresh(
                        lat, lon, timeout_seconds=min(0.8, self._config.poll_timeout_seconds)
                    )
                nearest = self._airport_collector.find_nearest(lat, lon, limit=3)
                if nearest:
                    apt, dist_nm, brg_deg = nearest[0]
                    nearest_icao = apt.icao
                    nearest_dist_nm = dist_nm
                    nearest_brg_deg = brg_deg
                    nearest_elev_ft = apt.elevation_ft
                    for other_apt, other_dist, _ in nearest[1:]:
                        if other_dist <= 30.0:
                            nearby_labels.append(f"{other_apt.icao} ({other_dist:.1f} NM)")

        gps_approach = self._get_string_var(self._SIMVARS["gps_approach_airport"]).upper()
        gps_next_wp = self._get_string_var(self._SIMVARS["gps_next_waypoint"]).upper()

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
            nearest_airport_icao=nearest_icao,
            nearest_airport_name=nearest_name,
            nearest_airport_distance_nm=nearest_dist_nm,
            nearest_airport_bearing_deg=nearest_brg_deg,
            nearest_airport_elevation_ft=nearest_elev_ft,
            nearest_airport_runways=nearest_runways,
            active_runways=active_runways,
            nearest_airport_frequencies=nearest_freqs,
            nearby_airports=nearby_labels,
            com1_station_name=com1_name,
            com1_station_ident=com1_ident,
            com1_station_type=com1_type,
            wind_direction_deg=wind_dir_norm,
            wind_speed_kts=wind_speed,
            sea_level_pressure_hpa=slp_hpa,
            gps_approach_airport=gps_approach,
            gps_next_waypoint=gps_next_wp,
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
            nearest_airport_icao="KSEA",
            nearest_airport_name="Seattle-Tacoma International Airport",
            nearest_airport_distance_nm=0.2,
            nearest_airport_bearing_deg=160.0,
            nearest_airport_elevation_ft=433.0,
            nearest_airport_runways=["16L/34R (11,901 ft)", "16C/34C (9,426 ft)", "16R/34L (8,500 ft)"],
            active_runways=["16L", "16C", "16R"],
            nearest_airport_frequencies=["ATIS 118.000", "GND 121.700", "TWR 119.900", "APP 119.200"],
            nearby_airports=["KBFI (4.8 NM)", "KRNT (5.3 NM)"],
            com1_station_name="SEATTLE",
            com1_station_ident="KSEA",
            com1_station_type="GROUND",
            wind_direction_deg=170.0,
            wind_speed_kts=6.0,
            sea_level_pressure_hpa=1013.2,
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
            self._airport_collector = None
            self._custom_requests.clear()
