from __future__ import annotations

import math
import unittest

from app.fuel import _profile_from_histogram, fuel_adjusted_fwi
from app.fwi import DayWeather, compute_fwi, danger_class
from app.weather import _daily_noon


class FwiTests(unittest.TestCase):
    def test_effis_boundaries(self) -> None:
        expected = {
            0.0: "very-low",
            5.19: "very-low",
            5.2: "low",
            11.2: "moderate",
            21.3: "high",
            38.0: "very-high",
            50.0: "extreme",
        }
        for value, label in expected.items():
            self.assertEqual(danger_class(value), label)

    def test_hot_dry_sequence_is_finite(self) -> None:
        series = [DayWeather(temp=35, rh=20, wind=25, rain=0, month=8, lat=35)] * 60
        result = compute_fwi(series)
        self.assertTrue(math.isfinite(result["fwi"]))
        self.assertGreater(result["fwi"], 20)

    def test_low_latitude_day_length_changes_result(self) -> None:
        north = [DayWeather(32, 25, 20, 0, 6, 36)] * 30
        sahara = [DayWeather(32, 25, 20, 0, 6, 22)] * 30
        self.assertNotEqual(compute_fwi(north)["bui"], compute_fwi(sahara)["bui"])


class WeatherTests(unittest.TestCase):
    def test_extracts_noon_and_trailing_24_hour_rain(self) -> None:
        times = [f"2026-08-{day:02d}T{hour:02d}:00" for day in (14, 15) for hour in range(24)]
        hourly = {
            "time": times,
            "temperature_2m": list(range(48)),
            "relative_humidity_2m": [40] * 48,
            "wind_speed_10m": [15] * 48,
            "precipitation": [1] * 48,
        }
        daily = _daily_noon(hourly)
        self.assertEqual(daily["time"], ["2026-08-14", "2026-08-15"])
        self.assertEqual(daily["temp"], [12.0, 36.0])
        self.assertEqual(daily["rain"], [13.0, 24.0])

    def test_skips_day_with_missing_noon_input(self) -> None:
        hourly = {
            "time": ["2026-08-16T12:00"],
            "temperature_2m": [None],
            "relative_humidity_2m": [20],
            "wind_speed_10m": [10],
            "precipitation": [0],
        }
        self.assertEqual(_daily_noon(hourly)["time"], [])


class FuelTests(unittest.TestCase):
    def test_bare_desert_has_negligible_fuel(self) -> None:
        counts = [0] * 12
        counts[8] = 9_800
        counts[7] = 100
        counts[11] = 100
        profile = _profile_from_histogram(counts)
        self.assertIsNotNone(profile)
        assert profile is not None
        self.assertEqual(profile["fuel_class"], "very-low")
        self.assertLess(profile["fuel_factor"], 0.05)
        potential = fuel_adjusted_fwi(60, profile)
        self.assertLess(potential["value"], 5.2)

    def test_forest_retains_weather_signal(self) -> None:
        counts = [0] * 12
        counts[2] = 7_000
        counts[5] = 1_000
        counts[11] = 2_000
        profile = _profile_from_histogram(counts)
        assert profile is not None
        self.assertEqual(profile["fuel_class"], "high")
        potential = fuel_adjusted_fwi(30, profile)
        self.assertGreater(potential["value"], 20)

    def test_missing_profile_does_not_invent_potential(self) -> None:
        self.assertEqual(
            fuel_adjusted_fwi(50, None),
            {"available": False, "value": None, "class": None},
        )


if __name__ == "__main__":
    unittest.main()
