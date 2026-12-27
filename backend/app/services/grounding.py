from __future__ import annotations

import math
import re
from typing import Any

from backend.app.schemas.chat import Intent, Period, ResolvedLocation, WeatherData

NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?")
DATE_OR_TIME_PART_PATTERN = re.compile(r"\d+")


def build_compact_facts(
    *,
    location: ResolvedLocation,
    intent: Intent,
    period: Period,
    weather: WeatherData,
) -> dict[str, Any]:
    """Build a compact JSON-serializable facts dict from Open-Meteo data (no coordinates)."""
    facts: dict[str, Any] = {
        "location": {
            "name": location.name,
            "admin1": location.admin1,
            "country": location.country,
            "timezone": location.timezone,
        },
        "intent": intent.value,
        "period": {
            "label": period.label,
            "start": period.start,
            "end": period.end,
        },
    }

    if weather.current is not None:
        facts["current"] = {
            "time": weather.current.get("time"),
            "values": weather.current.get("values", {}),
            "units": weather.current.get("units", {}),
        }

    if weather.daily:
        facts["daily"] = [
            {
                "time": row.get("time"),
                "values": row.get("values", {}),
                "units": row.get("units", {}),
            }
            for row in weather.daily[:7]
        ]

    if weather.hourly:
        # Summarize hourly rain/temp/wind ranges and include up to 12 key hourly points
        probs = [
            r["values"].get("precipitation_probability")
            for r in weather.hourly
            if r.get("values", {}).get("precipitation_probability") is not None
        ]
        precips = [
            r["values"].get("precipitation")
            for r in weather.hourly
            if r.get("values", {}).get("precipitation") is not None
        ]
        temps = [
            r["values"].get("temperature_2m")
            for r in weather.hourly
            if r.get("values", {}).get("temperature_2m") is not None
        ]
        facts["hourly_summary"] = {
            "count": len(weather.hourly),
            "min_temp": min(temps) if temps else None,
            "max_temp": max(temps) if temps else None,
            "min_precip_prob": min(probs) if probs else None,
            "max_precip_prob": max(probs) if probs else None,
            "min_precip_mm": min(precips) if precips else None,
            "max_precip_mm": max(precips) if precips else None,
        }
    return facts


def verify_numbers_grounded(answer: str, facts: dict[str, Any]) -> bool:
    """Return True iff every number in `answer` is supported by `facts` (allowing rounding, dates, times)."""
    allowed_ints: set[int] = set()
    allowed_floats: list[float] = []

    def collect(node: Any) -> None:
        if isinstance(node, bool):
            return
        if isinstance(node, (int, float)):
            val = float(node)
            allowed_floats.append(val)
            allowed_ints.add(int(val))
            allowed_ints.add(round(val))
            allowed_ints.add(math.floor(val))
            allowed_ints.add(math.ceil(val))
        elif isinstance(node, str):
            # Extract date/time numeric components (e.g. 2026-12-28T05:30 -> 2026, 12, 28, 5, 30)
            for token in DATE_OR_TIME_PART_PATTERN.findall(node):
                allowed_ints.add(int(token))
        elif isinstance(node, dict):
            for key, value in node.items():
                if key == "weather_code":
                    # WMO code is an enum, still allow if referenced, though usually described in words
                    collect(value)
                else:
                    collect(value)
        elif isinstance(node, list):
            allowed_ints.add(len(node))
            for item in node:
                collect(item)

    collect(facts)

    for raw in NUMBER_PATTERN.findall(answer):
        if "." in raw:
            num = float(raw)
            if not any(abs(num - allowed) <= 0.15 for allowed in allowed_floats):
                return False
        else:
            num_int = int(raw)
            if num_int not in allowed_ints and not any(
                abs(num_int - allowed) <= 0.5 for allowed in allowed_floats
            ):
                return False
    return True
