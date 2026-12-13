"""Constants for Weather Model Mix."""

from __future__ import annotations

from datetime import timedelta
import logging

DOMAIN = "weather_model_mix"
LOGGER = logging.getLogger(__package__)

CONF_STATION_CORRECTION = "station_correction"

# How often the coordinator runs. The model forecast itself is re-fetched
# at most once an hour (models don't update faster); the SMHI correction
# for "right now" is refreshed every run.
UPDATE_INTERVAL = timedelta(minutes=20)
FORECAST_MAX_AGE = timedelta(minutes=60)
STATION_MODEL_MAX_AGE = timedelta(minutes=60)

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
SMHI_LATEST_URL = (
    "https://opendata-download-metobs.smhi.se/api/version/1.0/parameter/"
    "{parameter}/station-set/all/period/latest-hour/data.json"
)

ATTRIBUTION = (
    "Weather data by Open-Meteo.com (CC BY 4.0) and SMHI (CC BY 4.0). "
    "Blend method from Himla Weather by Mikael Sjösten."
)
