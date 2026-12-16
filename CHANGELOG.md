# Changelog

## 0.2.2

- New attribute `hours` on **Precipitation this hour**: the next 12 hours with time, rain chance, amount and type, so a card can show *when* the rain may come as bars. It is not saved in the history database.

## 0.2.1

- **Today's rain chance never reads lower than an hour still to come.** Before, "today" was only the chance of at least 1 mm in total, so a day with a 50 % hour at 19 could still show 20 % today. Now it is the higher of the two. Days ahead in the forecast are unchanged.
- New attribute `chance_1mm` on **Precipitation expected today**: the chance of at least 1 mm in the waking hours left, as before.

## 0.2.0

- New sensors **Precipitation this hour** and **Precipitation expected today**: No precipitation / Risk of rain, sleet or snow / Rain, sleet or snow likely, with chance, amount, level and type as attributes.

## 0.1.0

First version.

- Weather entity with hourly forecast and 10-day daily forecast, blended from 13 models on Open-Meteo.
- Calibrated rain chance per hour and per day.
- "Right now" corrected with SMHI weather stations in Sweden (temperature and cloud cover), can be turned off.
- Sensors: rain chance this hour and today, precipitation today, temperature spread between the models, models in use, SMHI temperature correction.
- Blend ported from Himla Weather v2.0.6.
