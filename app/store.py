"""SQLite storage for coverage-survey points."""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

from .wifi import coverage_zone, signal_quality

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "wifi.db"


class SurveyStore:
    def __init__(self, path: Path = DB_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute("""
                CREATE TABLE IF NOT EXISTS survey (
                    id INTEGER PRIMARY KEY,
                    time REAL NOT NULL,
                    location TEXT NOT NULL,
                    rssi REAL, noise REAL, snr REAL, tx_rate_mbps REAL,
                    band TEXT, channel INTEGER
                )""")
            self._db.commit()

    def add(self, location: str, m: dict) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO survey (time, location, rssi, noise, snr, tx_rate_mbps, band, channel)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (time.time(), location, m["rssi"], m["noise"], m["snr"],
                 m["tx_rate_mbps"], m["band"], m["channel"]))
            self._db.commit()

    def summary(self) -> list[dict]:
        """One row per location: averages over all samples taken there."""
        with self._lock:
            rows = self._db.execute("""
                SELECT location, COUNT(*) AS samples,
                       ROUND(AVG(rssi), 1) AS rssi, ROUND(MIN(rssi), 1) AS worst_rssi,
                       ROUND(AVG(snr), 1) AS snr, ROUND(AVG(tx_rate_mbps), 0) AS tx_rate_mbps,
                       MAX(time) AS last_time
                FROM survey GROUP BY location ORDER BY rssi DESC""").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["zone"] = coverage_zone(d["rssi"], d["snr"])
            d["signal"] = signal_quality(int(d["rssi"])) if d["rssi"] is not None else "unknown"
            out.append(d)
        return out

    def delete(self, location: str | None = None) -> int:
        with self._lock:
            if location is None:
                cur = self._db.execute("DELETE FROM survey")
            else:
                cur = self._db.execute("DELETE FROM survey WHERE location = ?", (location,))
            self._db.commit()
            return cur.rowcount
