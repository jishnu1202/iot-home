"""Bounded newline framing and per-field freshness for the serial protocol."""

import json
import math
from dataclasses import dataclass

FIELDS = ("Energy1", "Energy2", "Energy3", "EnergyFan", "humidity", "temperature")
MAX_LINE = 4096
FRESH_SECONDS = 60


@dataclass(frozen=True)
class Reading:
    value: float | bool
    at: float


class Telemetry:
    def __init__(self):
        self.values: dict[str, Reading] = {}
        self.buffer = bytearray()
        self.discarding = False
        self.invalid = 0
        self.samples = 0

    def feed(self, chunk: bytes, now: float):
        while chunk:
            part, newline, chunk = chunk.partition(b"\n")
            if not self.discarding:
                if len(self.buffer) + len(part) > MAX_LINE:
                    self.invalid += 1
                    self.buffer.clear()
                    self.discarding = True
                else:
                    self.buffer.extend(part)
            if newline:
                if not self.discarding:
                    try:
                        self._record(json.loads(self.buffer.decode("utf-8")), now)
                    except (ValueError, OverflowError, RecursionError):
                        self.invalid += 1
                self.buffer.clear()
                self.discarding = False

    def _record(self, data, now):
        if not isinstance(data, dict):
            raise ValueError
        updates = {}
        for name in FIELDS:
            if name in data:
                value = data[name]
                if isinstance(value, bool) or not isinstance(value, (int, float, str)):
                    raise ValueError
                value = float(value)
                if not math.isfinite(value):
                    raise ValueError
                updates[name] = Reading(value, now)
        if "security" in data:
            mode = data["security"]
            if type(mode) not in (bool, int) or mode not in (0, 1):
                raise ValueError
            updates["security"] = Reading(bool(mode), now)
        if not updates:
            raise ValueError
        self.values.update(updates)
        if any(name in updates for name in FIELDS):
            self.samples += 1

    def get(self, name, now):
        reading = self.values.get(name)
        if reading and 0 <= now - reading.at < FRESH_SECONDS:
            return reading.value
        return None

    def fields(self, now):
        return {f"field{i}": value for i, name in enumerate(FIELDS, 1)
                if (value := self.get(name, now)) is not None}
