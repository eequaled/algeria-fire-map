"""Batch noon weather fetch from Open-Meteo for all wilaya reference points.

The Canadian FWI system expects local-noon temperature, relative humidity and
10 m wind plus precipitation accumulated during the preceding 24 hours. We use
60 past days to spin up the slow Drought Code, followed by today and two forecast
days. This remains point-based model weather, not an observation for a whole wilaya.
"""
from __future__ import annotations

import asyncio
from datetime import datetime

import httpx

from .wilayas import WILAYAS

OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
HOURLY = "temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation"
CHUNK = 10  # Longer hourly series make each multi-location response sizeable.


def _number(value, default: float) -> float:
    try:
        number = float(value)
        return number if number == number else default  # reject NaN
    except (TypeError, ValueError):
        return default


def _daily_noon(hourly: dict) -> dict[str, list]:
    times = hourly.get("time", [])
    temperatures = hourly.get("temperature_2m", [])
    humidities = hourly.get("relative_humidity_2m", [])
    winds = hourly.get("wind_speed_10m", [])
    precipitation = hourly.get("precipitation", [])

    out: dict[str, list] = {"time": [], "temp": [], "rh": [], "wind": [], "rain": []}
    for index, iso in enumerate(times):
        try:
            stamp = datetime.fromisoformat(iso)
        except (TypeError, ValueError):
            continue
        if stamp.hour != 12:
            continue
        # Require the three instantaneous inputs. Substituting climate-like
        # defaults would create plausible but false danger values.
        if index >= len(temperatures) or index >= len(humidities) or index >= len(winds):
            continue
        if temperatures[index] is None or humidities[index] is None or winds[index] is None:
            continue
        rain_start = max(0, index - 23)
        rain = sum(_number(value, 0.0) for value in precipitation[rain_start : index + 1])
        out["time"].append(stamp.date().isoformat())
        out["temp"].append(_number(temperatures[index], 0.0))
        out["rh"].append(_number(humidities[index], 40.0))
        out["wind"].append(_number(winds[index], 0.0))
        out["rain"].append(rain)
    return out


async def _fetch_chunk(client: httpx.AsyncClient, group: list[tuple]) -> list[dict]:
    params = {
        "latitude": ",".join(f"{w[2]}" for w in group),
        "longitude": ",".join(f"{w[3]}" for w in group),
        "hourly": HOURLY,
        "past_days": 60,
        "forecast_days": 3,
        "timezone": "Africa/Algiers",
    }
    response = await client.get(OPEN_METEO, params=params, timeout=45.0)
    response.raise_for_status()
    data = response.json()
    locations = data if isinstance(data, list) else [data]
    out: list[dict] = []
    for index, wilaya in enumerate(group):
        location = locations[index] if index < len(locations) else {}
        daily = _daily_noon(location.get("hourly", {}))
        out.append(
            {
                "code": wilaya[0],
                "name": wilaya[1],
                "lat": wilaya[2],
                "lng": wilaya[3],
                **daily,
            }
        )
    return out


async def fetch_wilaya_weather() -> list[dict]:
    """Return local-noon daily series for all wilaya reference points."""
    groups = [WILAYAS[index : index + CHUNK] for index in range(0, len(WILAYAS), CHUNK)]
    async with httpx.AsyncClient() as client:
        results = await asyncio.gather(*(_fetch_chunk(client, group) for group in groups))
    return [wilaya for group in results for wilaya in group]
