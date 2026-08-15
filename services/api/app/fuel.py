"""Static fuel-availability context for the weather-only FWI.

FWI assumes burnable fuel. This module estimates how much fuel exists in a 25 km
neighbourhood around each current wilaya reference point using the latest complete
annual Esri/Impact Observatory Sentinel-2 10 m land-cover layer. The compact result
is cached for 30 days; land cover changes much more slowly than weather.

This is deliberately a fuel-availability adjustment, not a claim to model ignition,
fire spread, live-fuel moisture, or consequences.
"""
from __future__ import annotations

import asyncio
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import httpx

from .cache import get_cache
from .wilayas import WILAYAS

LAND_COVER_URL = (
    "https://ic.imagery1.arcgis.com/arcgis/rest/services/"
    "Sentinel2_10m_LandCover/ImageServer/computeStatisticsHistograms"
)
FUEL_CACHE_KEY = "fuel:sentinel2:2025:25km:v1"
FUEL_TTL = 30 * 24 * 3600
RADIUS_METRES = 25_000
SAMPLE_PIXEL_METRES = 500
LAND_COVER_YEAR = 2025
STATIC_PROFILES_PATH = Path(__file__).with_name("fuel_profiles.json")

# Impact Observatory / Esri Sentinel-2 10 m Land Cover classes. Rangeland
# includes grass and shrub but can be sparse, so it receives a conservative
# weight. Cloud pixels are excluded rather than treated as fuel or bare land.
CLASS_NAMES = {
    1: "water",
    2: "trees",
    4: "flooded_vegetation",
    5: "crops",
    7: "built",
    8: "bare",
    9: "snow_ice",
    10: "clouds",
    11: "rangeland",
}
FUEL_WEIGHTS = {
    1: 0.00,
    2: 1.00,
    4: 0.35,
    5: 0.50,
    7: 0.00,
    8: 0.02,
    9: 0.00,
    11: 0.30,
}


def _mercator(lat: float, lng: float) -> tuple[float, float]:
    radius = 6_378_137.0
    x = radius * math.radians(lng)
    bounded_lat = max(-85.05112878, min(85.05112878, lat))
    y = radius * math.log(math.tan(math.pi / 4 + math.radians(bounded_lat) / 2))
    return x, y


def _availability_class(factor: float) -> str:
    if factor < 0.05:
        return "very-low"
    if factor < 0.20:
        return "low"
    if factor < 0.45:
        return "moderate"
    return "high"


def _profile_from_histogram(counts: list[int | float]) -> dict | None:
    # ArcGIS bins are centred on integer classes: counts[class_id].
    # Water/snow/cloud are outside the terrestrial fuel bed and should be
    # masked, not allowed to dilute coastal wilayas merely because the 25 km
    # sampling square includes sea.
    masked_classes = {1, 9, 10}
    valid_total = sum(counts[cls] for cls in CLASS_NAMES if cls not in masked_classes and cls < len(counts))
    if valid_total <= 0:
        return None
    fractions = {
        CLASS_NAMES[cls]: round(float(counts[cls]) / valid_total, 4)
        for cls in CLASS_NAMES
        if cls not in masked_classes and cls < len(counts) and counts[cls]
    }
    factor = sum(float(counts[cls]) * weight for cls, weight in FUEL_WEIGHTS.items() if cls < len(counts)) / valid_total
    factor = max(0.0, min(1.0, factor))
    return {
        "fuel_factor": round(factor, 4),
        "fuel_class": _availability_class(factor),
        "land_cover": fractions,
        "samples": int(valid_total),
    }


async def _fetch_profile(client: httpx.AsyncClient, semaphore: asyncio.Semaphore, wilaya: tuple) -> tuple[int, dict | None]:
    code, _name, lat, lng = wilaya
    x, y = _mercator(lat, lng)
    geometry = {
        "xmin": round(x - RADIUS_METRES, 2),
        "ymin": round(y - RADIUS_METRES, 2),
        "xmax": round(x + RADIUS_METRES, 2),
        "ymax": round(y + RADIUS_METRES, 2),
    }
    start = int(datetime(LAND_COVER_YEAR, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    end = int(datetime(LAND_COVER_YEAR + 1, 1, 1, tzinfo=timezone.utc).timestamp() * 1000) - 1
    params = {
        "geometry": json.dumps(geometry, separators=(",", ":")),
        "geometryType": "esriGeometryEnvelope",
        "pixelSize": f"{SAMPLE_PIXEL_METRES},{SAMPLE_PIXEL_METRES}",
        "time": f"{start},{end}",
        "f": "json",
    }
    try:
        async with semaphore:
            response = await client.get(LAND_COVER_URL, params=params, timeout=20.0)
        response.raise_for_status()
        histograms = response.json().get("histograms", [])
        counts = histograms[0].get("counts", []) if histograms else []
        return code, _profile_from_histogram(counts)
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        return code, None


async def fetch_fuel_profiles() -> dict[int, dict]:
    """Return cached fuel profiles keyed by wilaya code.

    A failed upstream lookup is omitted. Callers must preserve raw FWI and mark
    fuel-adjusted output unavailable rather than inventing a fuel value.
    """
    if STATIC_PROFILES_PATH.exists():
        try:
            payload = json.loads(STATIC_PROFILES_PATH.read_text(encoding="utf-8"))
            stored = payload.get("profiles", payload)
            return {int(code): profile for code, profile in stored.items()}
        except (OSError, ValueError, TypeError):
            pass

    cache = get_cache()
    cached = await cache.get(FUEL_CACHE_KEY)
    if cached:
        try:
            payload = json.loads(cached)
            return {int(code): profile for code, profile in payload.items()}
        except (ValueError, TypeError):
            pass

    semaphore = asyncio.Semaphore(8)
    async with httpx.AsyncClient() as client:
        results = await asyncio.gather(*(_fetch_profile(client, semaphore, wilaya) for wilaya in WILAYAS))
    profiles = {code: profile for code, profile in results if profile is not None}
    # Do not turn a transient partial outage into a month-long data gap.
    if len(profiles) >= math.ceil(len(WILAYAS) * 0.9):
        await cache.set(FUEL_CACHE_KEY, json.dumps(profiles, ensure_ascii=False), FUEL_TTL)
    return profiles


def fuel_adjusted_fwi(fwi: float, profile: dict | None) -> dict:
    """Return an explicitly provisional fuel-adjusted weather potential.

    Multiplication is intentionally transparent: no EFFIS threshold is claimed for
    this derived value. Its class currently reuses the familiar FWI boundaries as a
    product heuristic pending calibration against Algerian burned-area history.
    """
    if profile is None:
        return {"available": False, "value": None, "class": None}
    from .fwi import danger_class

    value = round(max(0.0, fwi) * float(profile["fuel_factor"]), 1)
    return {"available": True, "value": value, "class": danger_class(value)}
