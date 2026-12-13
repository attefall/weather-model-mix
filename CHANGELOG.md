# Changelog

## 0.2.0

- New sensors **Precipitation this hour** and **Precipitation expected today**: No precipitation / Risk of rain, sleet or snow / Rain, sleet or snow likely, with chance, amount, level and type as attributes.

## 0.1.0

First version.

- Weather entity with hourly forecast and 10-day daily forecast, blended from 13 models on Open-Meteo.
- Calibrated rain chance per hour and per day.
- "Right now" corrected with SMHI weather stations in Sweden (temperature and cloud cover), can be turned off.
- Sensors: rain chance this hour and today, precipitation today, temperature spread between the models, models in use, SMHI temperature correction.
- Blend ported from Himla Weather v2.0.6.
