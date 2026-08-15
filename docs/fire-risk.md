# Fire conditions: weather-only FWI and fuel-aware potential

The map exposes two related views. They intentionally remain separate because a hot,
dry desert can have extreme **fire weather** while containing too little vegetation for a
substantial wildfire.

## Weather only (FWI)

The API implements the Canadian Fire Weather Index equations and EFFIS danger-class
boundaries. Inputs come from Open-Meteo at each wilaya reference point:

- temperature, relative humidity, and 10 m wind at 12:00 local time;
- precipitation accumulated over the preceding 24 hours;
- 60 past days for moisture-code spin-up;
- today plus two forecast days;
- latitude-aware DMC/DC seasonal factors.

FWI is a dimensionless weather/fire-behaviour indicator. It assumes a generalized
burnable fuel bed. It is not an ignition probability and does not know whether the point
is forest, crops, a city, or bare desert.

## Fuel-aware potential

The default view combines FWI with a static satellite land-cover fuel factor:

```
fuel-aware potential = raw FWI × fuel availability factor
```

The factor is estimated over a 25 km neighbourhood around the same wilaya reference
point. The runtime source is the latest complete annual Esri/Impact Observatory
Sentinel-2 10 m Land Cover layer. Trees receive the highest fuel weight; crops and
rangeland receive conservative partial weights; built-up land receives zero; bare land
receives 0.02 rather than an absolute zero. Water, snow, and cloud are masked from the
terrestrial denominator so the sea does not artificially lower coastal wilayas.

Land-cover profiles are cached for 30 days. A reproducible ESA WorldCover profile
builder is also available at `scripts/build_fuel_profiles.py`; if its generated
`services/api/app/fuel_profiles.json` exists, the API uses that static file before the
runtime provider.

The derived value is deliberately called **potential**, not FWI. Its displayed danger
class currently reuses the familiar EFFIS numeric boundaries as a product heuristic.
Those boundaries have not yet been calibrated for this derived Algerian index.

If the land-cover provider is unavailable, the API returns raw FWI and marks the
fuel-aware value unavailable. The frontend falls back to Weather only rather than
inventing fuel data.

## API fields

`GET /risk` retains the original fields for compatibility and adds fuel context:

```json
{
  "fwi": 56.6,
  "class": "extreme",
  "potential": {
    "available": true,
    "value": 1.7,
    "class": "very-low"
  },
  "fuel": {
    "fuel_factor": 0.03,
    "fuel_class": "very-low",
    "samples": 10000,
    "land_cover": {
      "bare": 0.97,
      "rangeland": 0.02
    }
  }
}
```

Every forecast day also contains its own `potential` object.

## Known limitations

This is a substantial correction to raw desert FWI, but it is not yet a complete
operational wildfire-risk model:

- weather and fuel are sampled around one representative point, not a full wilaya grid;
- annual land cover measures fuel presence, not current live-fuel moisture or grass curing;
- the moisture codes are replayed from 60 days rather than persisted across the full season;
- ignition sources, terrain, suppression capacity, exposure, and consequences are absent;
- the fuel weights and derived danger boundaries still require validation against Algerian
  burned-area/perimeter data;
- crops and rangeland are seasonal, so a static weight can over- or underestimate them.

## Next validation milestone

Use an Algeria-wide grid and validate held-out years/regions against MODIS MCD64A1 or
quality-controlled burned perimeters. Candidate predictors are FFMC, DMC, DC, ISI, BUI,
wind/VPD, land cover, seasonal maximum NDVI, current NDVI anomaly or live-fuel moisture,
slope, and human-access variables. Report calibration and discrimination metrics before
calling the result an occurrence probability.
