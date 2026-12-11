"""Offline worldwide airport, runway, and frequency database (OurAirports -> SQLite).

Downloads OurAirports public-domain CSVs once into ``models/airports/`` and builds a
compact indexed SQLite database so every PTT lookup finishes in < 1 ms completely offline.
"""

from __future__ import annotations

import csv
import math
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import requests

OURAIRPORTS_BASE_URL = "https://davidmegginson.github.io/ourairports-data"
_AIRPORTS_CSV = "airports.csv"
_RUNWAYS_CSV = "runways.csv"
_FREQUENCIES_CSV = "airport-frequencies.csv"
_SQLITE_NAME = "airports.sqlite"

_EARTH_RADIUS_NM = 3440.065
_SCHEMA_VERSION = 1

# Keep real aviation airports (exclude closed fields, heliports, balloonports).
_INCLUDED_AIRPORT_TYPES = frozenset(
    {"large_airport", "medium_airport", "small_airport", "seaplane_base"}
)


@dataclass(frozen=True, slots=True)
class RunwayInfo:
    """Single runway strip with both ends and true headings."""

    le_ident: str
    he_ident: str
    length_ft: int
    surface: str
    le_heading_deg: float | None = None
    he_heading_deg: float | None = None

    def label(self) -> str:
        pair = f"{self.le_ident}/{self.he_ident}" if self.he_ident else self.le_ident
        if self.length_ft > 0:
            return f"{pair} ({self.length_ft:,} ft)"
        return pair


@dataclass(frozen=True, slots=True)
class FrequencyInfo:
    """Radio frequency entry for an airport."""

    freq_type: str
    description: str
    frequency_mhz: float

    def label(self) -> str:
        return f"{self.freq_type} {self.frequency_mhz:.3f}"


@dataclass(slots=True)
class AirportRecord:
    """Full airport details resolved from the local offline database."""

    icao: str
    name: str
    municipality: str
    country: str
    airport_type: str
    latitude: float
    longitude: float
    elevation_ft: float | None
    distance_nm: float
    bearing_deg: float
    runways: list[RunwayInfo] = field(default_factory=list)
    frequencies: list[FrequencyInfo] = field(default_factory=list)

    def match_frequency(self, freq_mhz: float, tolerance_mhz: float = 0.015) -> FrequencyInfo | None:
        """Return the closest matching airport frequency within tolerance, if any."""
        best: FrequencyInfo | None = None
        best_diff = tolerance_mhz
        for entry in self.frequencies:
            diff = abs(entry.frequency_mhz - freq_mhz)
            if diff <= best_diff:
                best_diff = diff
                best = entry
        return best

    def suggest_active_runways(self, wind_dir_deg: float | None) -> list[str]:
        """Return runway end(s) best aligned into the wind (headwind component)."""
        if not self.runways:
            return []

        candidates: list[tuple[float, int, str]] = []
        for rwy in self.runways:
            ends: list[tuple[str, float | None]] = [(rwy.le_ident, rwy.le_heading_deg)]
            if rwy.he_ident:
                ends.append((rwy.he_ident, rwy.he_heading_deg))

            for ident, hdg in ends:
                if not ident:
                    continue
                if wind_dir_deg is None:
                    candidates.append((0.0, rwy.length_ft, ident))
                    continue
                eff_hdg = hdg if hdg is not None else _heading_from_runway_ident(ident)
                if eff_hdg is None:
                    continue
                diff_rad = math.radians(((wind_dir_deg - eff_hdg + 180.0) % 360.0) - 180.0)
                headwind_score = math.cos(diff_rad)
                candidates.append((headwind_score, rwy.length_ft, ident))

        if not candidates:
            return []

        candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        top_score = candidates[0][0]
        # Include parallel runways within ~15 deg of the best headwind alignment.
        chosen: list[str] = []
        for score, _length, ident in candidates:
            if score >= top_score - 0.04 and ident not in chosen:
                chosen.append(ident)
            if len(chosen) >= 3:
                break
        return chosen


def _heading_from_runway_ident(ident: str) -> float | None:
    """Estimate magnetic/true heading from a runway number like '07L' -> 70 deg."""
    digits = "".join(ch for ch in ident if ch.isdigit())
    if not digits:
        return None
    try:
        num = int(digits[:2])
        if 1 <= num <= 36:
            return float((num * 10) % 360)
    except ValueError:
        pass
    return None


def _haversine_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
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
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dlam = math.radians(lon2 - lon1)
    x = math.sin(dlam) * math.cos(phi2)
    y = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlam)
    return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0


def _parse_float(value: str) -> float | None:
    text = value.strip()
    if not text:
        return None
    try:
        val = float(text)
        return val if math.isfinite(val) else None
    except ValueError:
        return None


def _parse_int(value: str) -> int:
    fval = _parse_float(value)
    return int(round(fval)) if fval is not None else 0


def _download_csv(filename: str, dest: Path, timeout: int = 60) -> None:
    """Download an OurAirports CSV atomically using a temporary .part file."""
    url = f"{OURAIRPORTS_BASE_URL}/{filename}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(dest.suffix + ".part")

    print(f"[Airports] Downloading {filename} ...", flush=True)
    try:
        with requests.get(url, stream=True, timeout=timeout) as resp:
            resp.raise_for_status()
            with tmp_path.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        fh.write(chunk)
        tmp_path.replace(dest)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def build_sqlite_from_csvs(
    airports_csv: Path,
    runways_csv: Path,
    frequencies_csv: Path,
    sqlite_path: Path,
) -> int:
    """Compile OurAirports CSV files into an indexed SQLite database.

    Returns the number of airports indexed.
    """
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = sqlite_path.with_suffix(".sqlite.part")
    if tmp_db.exists():
        tmp_db.unlink()

    conn = sqlite3.connect(str(tmp_db))
    try:
        cur = conn.cursor()
        cur.executescript(
            """
            PRAGMA journal_mode = OFF;
            PRAGMA synchronous = OFF;

            CREATE TABLE meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE airports (
                ident TEXT PRIMARY KEY,
                icao TEXT NOT NULL,
                name TEXT NOT NULL,
                municipality TEXT NOT NULL,
                country TEXT NOT NULL,
                airport_type TEXT NOT NULL,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                elevation_ft REAL
            );

            CREATE TABLE runways (
                airport_ident TEXT NOT NULL,
                le_ident TEXT NOT NULL,
                he_ident TEXT NOT NULL,
                length_ft INTEGER NOT NULL,
                surface TEXT NOT NULL,
                le_heading_deg REAL,
                he_heading_deg REAL
            );

            CREATE TABLE frequencies (
                airport_ident TEXT NOT NULL,
                freq_type TEXT NOT NULL,
                description TEXT NOT NULL,
                frequency_mhz REAL NOT NULL
            );
            """
        )

        valid_idents: set[str] = set()
        airport_rows: list[tuple[object, ...]] = []
        with airports_csv.open("r", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                apt_type = (row.get("type") or "").strip()
                if apt_type not in _INCLUDED_AIRPORT_TYPES:
                    continue
                ident = (row.get("ident") or "").strip().upper()
                if not ident:
                    continue
                lat = _parse_float(row.get("latitude_deg") or "")
                lon = _parse_float(row.get("longitude_deg") or "")
                if lat is None or lon is None:
                    continue
                icao = (row.get("icao_code") or row.get("gps_code") or ident).strip().upper()
                name = (row.get("name") or ident).strip()
                municipality = (row.get("municipality") or "").strip()
                country = (row.get("iso_country") or "").strip().upper()
                elev = _parse_float(row.get("elevation_ft") or "")
                valid_idents.add(ident)
                airport_rows.append(
                    (ident, icao, name, municipality, country, apt_type, lat, lon, elev)
                )

        cur.executemany(
            "INSERT OR REPLACE INTO airports VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            airport_rows,
        )

        if runways_csv.exists():
            rwy_rows: list[tuple[object, ...]] = []
            with runways_csv.open("r", encoding="utf-8", newline="") as fh:
                for row in csv.DictReader(fh):
                    if (row.get("closed") or "").strip() == "1":
                        continue
                    apt_ident = (row.get("airport_ident") or "").strip().upper()
                    if apt_ident not in valid_idents:
                        continue
                    le_ident = (row.get("le_ident") or "").strip().upper()
                    he_ident = (row.get("he_ident") or "").strip().upper()
                    if not le_ident and not he_ident:
                        continue
                    length_ft = _parse_int(row.get("length_ft") or "")
                    surface = (row.get("surface") or "").strip()
                    le_hdg = _parse_float(row.get("le_heading_degT") or "")
                    he_hdg = _parse_float(row.get("he_heading_degT") or "")
                    rwy_rows.append(
                        (apt_ident, le_ident, he_ident, length_ft, surface, le_hdg, he_hdg)
                    )
            cur.executemany("INSERT INTO runways VALUES (?, ?, ?, ?, ?, ?, ?)", rwy_rows)

        if frequencies_csv.exists():
            freq_rows: list[tuple[object, ...]] = []
            with frequencies_csv.open("r", encoding="utf-8", newline="") as fh:
                for row in csv.DictReader(fh):
                    apt_ident = (row.get("airport_ident") or "").strip().upper()
                    if apt_ident not in valid_idents:
                        continue
                    freq_mhz = _parse_float(row.get("frequency_mhz") or "")
                    if freq_mhz is None or not (108.0 <= freq_mhz <= 137.0):
                        continue
                    freq_type = (row.get("type") or "COM").strip().upper()
                    desc = (row.get("description") or "").strip()
                    freq_rows.append((apt_ident, freq_type, desc, freq_mhz))
            cur.executemany("INSERT INTO frequencies VALUES (?, ?, ?, ?)", freq_rows)

        cur.executescript(
            """
            CREATE INDEX idx_airports_lat_lon ON airports (latitude, longitude);
            CREATE INDEX idx_runways_airport ON runways (airport_ident);
            CREATE INDEX idx_frequencies_airport ON frequencies (airport_ident);
            """
        )
        cur.execute("INSERT INTO meta VALUES ('schema_version', ?)", (str(_SCHEMA_VERSION),))
        conn.commit()
    finally:
        conn.close()

    tmp_db.replace(sqlite_path)
    return len(airport_rows)


class AirportDatabase:
    """Fast local SQLite lookup for nearest airports, runways, and radio frequencies."""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = Path(data_dir)
        self._sqlite_path = self._data_dir / _SQLITE_NAME

    @property
    def is_ready(self) -> bool:
        return self._sqlite_path.exists()

    def ensure_ready(self, allow_download: bool = True) -> bool:
        """Ensure the local SQLite airport database exists, downloading once if needed."""
        if self._sqlite_path.exists():
            return True

        airports_csv = self._data_dir / _AIRPORTS_CSV
        runways_csv = self._data_dir / _RUNWAYS_CSV
        frequencies_csv = self._data_dir / _FREQUENCIES_CSV

        if not (airports_csv.exists() and runways_csv.exists() and frequencies_csv.exists()):
            if not allow_download:
                return False
            try:
                _download_csv(_AIRPORTS_CSV, airports_csv)
                _download_csv(_RUNWAYS_CSV, runways_csv)
                _download_csv(_FREQUENCIES_CSV, frequencies_csv)
            except Exception as exc:
                print(
                    f"[Airports] Warning: Could not download offline airport database ({exc}). "
                    "Will fall back to SimConnect airport data.",
                    flush=True,
                )
                return False

        try:
            print("[Airports] Indexing local airport database (one-time setup)...", flush=True)
            count = build_sqlite_from_csvs(
                airports_csv, runways_csv, frequencies_csv, self._sqlite_path
            )
            print(f"[Airports] Ready ({count:,} airports indexed locally).", flush=True)
            # Clean up raw CSVs after indexing to keep disk usage compact.
            for csv_file in (airports_csv, runways_csv, frequencies_csv):
                csv_file.unlink(missing_ok=True)
            return True
        except Exception as exc:
            print(f"[Airports] Warning: Failed to index airport database: {exc}", flush=True)
            return False

    def find_nearest(
        self,
        latitude: float,
        longitude: float,
        max_distance_nm: float = 60.0,
        limit: int = 3,
    ) -> list[AirportRecord]:
        """Find up to ``limit`` nearest airports with runways and frequencies."""
        if not self._sqlite_path.exists():
            return []

        lat_delta = max_distance_nm / 60.0
        cos_lat = max(0.1, math.cos(math.radians(latitude)))
        lon_delta = lat_delta / cos_lat

        conn = sqlite3.connect(str(self._sqlite_path))
        try:
            cur = conn.cursor()
            rows = cur.execute(
                """
                SELECT ident, icao, name, municipality, country, airport_type,
                       latitude, longitude, elevation_ft
                FROM airports
                WHERE latitude BETWEEN ? AND ?
                  AND longitude BETWEEN ? AND ?
                """,
                (
                    latitude - lat_delta,
                    latitude + lat_delta,
                    longitude - lon_delta,
                    longitude + lon_delta,
                ),
            ).fetchall()

            ranked: list[tuple[float, tuple[object, ...]]] = []
            for row in rows:
                dist = _haversine_nm(latitude, longitude, float(row[6]), float(row[7]))
                if dist <= max_distance_nm:
                    ranked.append((dist, row))

            if not ranked:
                return []

            ranked.sort(key=lambda item: item[0])
            results: list[AirportRecord] = []
            for idx, (dist, row) in enumerate(ranked[:limit]):
                ident = str(row[0])
                brg = _initial_bearing_deg(latitude, longitude, float(row[6]), float(row[7]))
                record = AirportRecord(
                    icao=str(row[1]),
                    name=str(row[2]),
                    municipality=str(row[3]),
                    country=str(row[4]),
                    airport_type=str(row[5]),
                    latitude=float(row[6]),
                    longitude=float(row[7]),
                    elevation_ft=float(row[8]) if row[8] is not None else None,
                    distance_nm=dist,
                    bearing_deg=brg,
                )
                # Load runways & frequencies for the primary nearest airport.
                if idx == 0:
                    rwy_rows = cur.execute(
                        """
                        SELECT le_ident, he_ident, length_ft, surface, le_heading_deg, he_heading_deg
                        FROM runways
                        WHERE airport_ident = ?
                        ORDER BY length_ft DESC
                        """,
                        (ident,),
                    ).fetchall()
                    record.runways = [
                        RunwayInfo(
                            le_ident=str(r[0]),
                            he_ident=str(r[1]),
                            length_ft=int(r[2]),
                            surface=str(r[3]),
                            le_heading_deg=float(r[4]) if r[4] is not None else None,
                            he_heading_deg=float(r[5]) if r[5] is not None else None,
                        )
                        for r in rwy_rows
                    ]

                    freq_rows = cur.execute(
                        """
                        SELECT freq_type, description, frequency_mhz
                        FROM frequencies
                        WHERE airport_ident = ?
                        ORDER BY freq_type, frequency_mhz
                        """,
                        (ident,),
                    ).fetchall()
                    record.frequencies = [
                        FrequencyInfo(
                            freq_type=str(f[0]),
                            description=str(f[1]),
                            frequency_mhz=float(f[2]),
                        )
                        for f in freq_rows
                    ]
                results.append(record)
            return results
        finally:
            conn.close()
