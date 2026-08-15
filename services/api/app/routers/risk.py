"""GET /risk — per-wilaya Fire Weather Index (FWI) fire-danger.

Fetches Open-Meteo weather for every wilaya, spins up the FWI moisture codes,
and returns each wilaya's current FWI + danger class. Cached ~1 h (weather is
hourly). No training data needed — FWI is a physically-based index.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Response

from ..cache import get_cache
from ..fuel import fetch_fuel_profiles, fuel_adjusted_fwi
from ..fwi import DayWeather, compute_fwi_forecast
from ..weather import fetch_wilaya_weather

router = APIRouter()

RISK_TTL = 3600  # 1 hour


def _num(x, default=0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _series_for(w: dict) -> list[DayWeather]:
    days: list[DayWeather] = []
    times = w.get("time", [])
    for i, iso in enumerate(times):
        try:
            month = datetime.fromisoformat(iso).month
        except ValueError:
            month = 7
        days.append(
            DayWeather(
                temp=_num(w["temp"][i] if i < len(w["temp"]) else 25, 25),
                rh=max(1.0, min(100.0, _num(w["rh"][i] if i < len(w["rh"]) else 40, 40))),
                wind=max(0.0, _num(w["wind"][i] if i < len(w["wind"]) else 10, 10)),
                rain=max(0.0, _num(w["rain"][i] if i < len(w["rain"]) else 0, 0)),
                month=month,
                lat=_num(w.get("lat"), 35.0),
            )
        )
    return days


@router.get("/risk")
async def get_risk() -> Response:
    cache = get_cache()
    body = await cache.get("risk:all:v4")
    if body is None:
        weather, fuel_profiles = await asyncio.gather(fetch_wilaya_weather(), fetch_fuel_profiles())
        wilayas = []
        for w in weather:
            series = _series_for(w)
            if not series:
                continue
            # Outlook: [today, +1d, +2d]
            forecast = compute_fwi_forecast(series, horizon=3)
            if not forecast:
                continue
            today = forecast[0]
            profile = fuel_profiles.get(w["code"])
            potential = fuel_adjusted_fwi(today["fwi"], profile)
            outlook = [
                {**day, "potential": fuel_adjusted_fwi(day["fwi"], profile)}
                for day in forecast
            ]
            tw = series[-3] if len(series) >= 3 else series[-1]  # today's weather
            wilayas.append(
                {
                    "code": w["code"],
                    "name": w["name"],
                    "lat": w["lat"],
                    "lng": w["lng"],
                    # Backward-compatible raw weather-only FWI fields.
                    "fwi": today["fwi"],
                    "class": today["class"],
                    "potential": potential,
                    "fuel": profile,
                    "temp": round(tw.temp, 1),
                    "rh": round(tw.rh),
                    "wind": round(tw.wind),
                    "forecast": outlook,
                }
            )
        payload = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "wilayas": sorted(wilayas, key=lambda x: x["fwi"], reverse=True),
        }
        body = json.dumps(payload, ensure_ascii=False)
        await cache.set("risk:all:v3", body, RISK_TTL)

    return Response(content=body, media_type="application/json", headers={"Cache-Control": "public, s-maxage=3600"})
