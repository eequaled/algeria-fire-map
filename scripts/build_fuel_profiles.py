#!/usr/bin/env python3
"""Build static fuel-availability profiles around each wilaya reference point.

The runtime API deliberately does not download geospatial rasters. This script samples
ESA WorldCover 2021 v200 Cloud-Optimized GeoTIFFs and writes the compact, reviewable
JSON lookup consumed by the risk endpoint.

Run from the repository root:
    pip install rasterio
    AWS_NO_SIGN_REQUEST=YES python scripts/build_fuel_profiles.py

The 25 km neighbourhood avoids classifying a wilaya from the built-up pixel at its
capital while remaining honest about the current point-based weather architecture.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterator

import rasterio

ROOT = Path(__file__).resolve().parents[1]
WILAYAS_PATH = ROOT / "services/api/app/wilayas.py"
OUTPUT_PATH = ROOT / "services/api/app/fuel_profiles.json"

# ESA WorldCover 2021 v200 classes. Weights represent relative availability of
# continuous wildland fuel, not flammability or live-fuel moisture. Cropland is
# retained at a lower weight because harvest/irrigation makes it strongly seasonal.
CLASS_NAMES = {
    10: "tree",
    20: "shrub",
    30: "grass",
    40: "cropland",
    50: "built",
    60: "bare_sparse",
    70: "snow_ice",
    80: "water",
    90: "wetland",
    95: "mangroves",
    100: "moss_lichen",
}
FUEL_WEIGHTS = {
    10: 1.00,
    20: 0.90,
    30: 0.75,
    40: 0.50,
    50: 0.00,
    60: 0.02,
    70: 0.00,
    80: 0.00,
    90: 0.35,
    95: 0.75,
    100: 0.20,
}


def load_wilayas() -> list[tuple[int, str, float, float]]:
    # The source is a repository-owned Python literal with no external input.
    namespace: dict = {}
    exec(WILAYAS_PATH.read_text(encoding="utf-8"), namespace)
    return namespace["WILAYAS"]


def tile_origin(lat: float, lng: float) -> tuple[int, int]:
    return math.floor(lat / 3) * 3, math.floor(lng / 3) * 3


def tile_name(lat: float, lng: float) -> str:
    south, west = tile_origin(lat, lng)
    ns = f"N{south:02d}" if south >= 0 else f"S{abs(south):02d}"
    ew = f"E{west:03d}" if west >= 0 else f"W{abs(west):03d}"
    return f"ESA_WorldCover_10m_2021_v200_{ns}{ew}_Map.tif"


def sample_points(lat: float, lng: float, radius_km: float, spacing_km: float) -> Iterator[tuple[float, float]]:
    lat_step = spacing_km / 111.32
    lng_step = spacing_km / (111.32 * max(math.cos(math.radians(lat)), 0.2))
    steps = math.ceil(radius_km / spacing_km)
    for y in range(-steps, steps + 1):
        for x in range(-steps, steps + 1):
            # Circular neighbourhood rather than a square bounding box.
            if math.hypot(x * spacing_km, y * spacing_km) <= radius_km:
                yield lat + y * lat_step, lng + x * lng_step


def source_url(name: str) -> str:
    return f"/vsis3/esa-worldcover/v200/2021/map/{name}"


def availability_label(factor: float) -> str:
    if factor < 0.05:
        return "very-low"
    if factor < 0.20:
        return "low"
    if factor < 0.45:
        return "moderate"
    return "high"


def build(radius_km: float, spacing_km: float) -> dict:
    wilayas = load_wilayas()
    requests: dict[str, list[tuple[int, float, float]]] = defaultdict(list)
    for code, _name, lat, lng in wilayas:
        for sample_lat, sample_lng in sample_points(lat, lng, radius_km, spacing_km):
            requests[tile_name(sample_lat, sample_lng)].append((code, sample_lng, sample_lat))

    counts: dict[int, Counter[int]] = defaultdict(Counter)
    os.environ.setdefault("AWS_NO_SIGN_REQUEST", "YES")
    os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    os.environ.setdefault("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif")

    for index, (name, points) in enumerate(sorted(requests.items()), start=1):
        print(f"[{index}/{len(requests)}] {name}: {len(points)} samples", flush=True)
        with rasterio.open(source_url(name)) as dataset:
            coords = [(lng, lat) for _code, lng, lat in points]
            for (code, _lng, _lat), value in zip(points, dataset.sample(coords, indexes=1)):
                cls = int(value[0])
                if cls in CLASS_NAMES:
                    counts[code][cls] += 1

    profiles: dict[str, dict] = {}
    for code, name, _lat, _lng in wilayas:
        class_counts = counts[code]
        total = sum(class_counts.values())
        if not total:
            raise RuntimeError(f"No valid WorldCover samples for {name} ({code})")
        fractions = {
            CLASS_NAMES[cls]: round(class_counts[cls] / total, 4)
            for cls in CLASS_NAMES
            if class_counts[cls]
        }
        factor = sum(class_counts[cls] * FUEL_WEIGHTS[cls] for cls in class_counts) / total
        profiles[str(code)] = {
            "name": name,
            "fuel_factor": round(factor, 4),
            "fuel_class": availability_label(factor),
            "samples": total,
            "land_cover": fractions,
        }

    return {
        "source": "ESA WorldCover 2021 v200",
        "source_url": "https://doi.org/10.5281/zenodo.7254221",
        "license": "CC-BY-4.0",
        "radius_km": radius_km,
        "spacing_km": spacing_km,
        "method": "circular neighbourhood; class-weighted static fuel availability",
        "class_weights": {CLASS_NAMES[key]: value for key, value in FUEL_WEIGHTS.items()},
        "profiles": profiles,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--radius-km", type=float, default=25.0)
    parser.add_argument("--spacing-km", type=float, default=2.5)
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    args = parser.parse_args()
    payload = build(args.radius_km, args.spacing_km)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(payload['profiles'])} profiles to {args.output}")


if __name__ == "__main__":
    main()
