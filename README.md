# Weather Model Mix

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)
[![Validate](https://github.com/attefall/weather-model-mix/actions/workflows/validate.yml/badge.svg)](https://github.com/attefall/weather-model-mix/actions/workflows/validate.yml)
[![License: LGPL-3.0](https://img.shields.io/badge/license-LGPL--3.0-blue)](LICENSE)

**A Home Assistant weather forecast blended from 13 weather models**, instead of trusting a single one.

Made by [Magnus Attefall](https://www.attefall.se) · [attefall.se](https://www.attefall.se)

The blend is ported from **[Himla Weather](https://github.com/mickes66/himla-weather)**, an open-source weather app for Android by Mikael Sjösten. He tested the method against a year of SMHI observations: for temperature and precipitation, a blend of several models beat the best single model. This integration brings the same method to Home Assistant. It is an independent project and not affiliated with Himla Weather.

No account, no API key and no cloud service of its own: your Home Assistant fetches the data directly from Open-Meteo and SMHI.

## What you get

- A **weather entity** with current conditions, an **hourly forecast** and a **10-day forecast**. It works with every weather card.
- A **calibrated rain chance.** "6 of 13 models give rain" is not a 46 % chance: in the tests it rained about one time in five. The rain chance is mapped from the share of models to how often it actually rained, using tables fitted against SMHI observations.
- **"Right now" corrected with SMHI weather stations** (Sweden): temperature and cloud cover for the current hour are adjusted with the nearest stations within 50 km.
- **Sensors** for automations:

| Sensor | Meaning |
| --- | --- |
| Precipitation this hour | **No precipitation**, **Risk of rain/sleet/snow** or **Rain/Sleet/Snow likely**. Attributes: `chance` (%), `precipitation` (mm), `level`, `precipitation_type`, and `hours`: the next 12 hours with `time`, `chance`, `precipitation` and `precipitation_type`, for a bar chart such as apexcharts-card |
| Precipitation expected today | The same for the waking part of the day (06–20) that is left |
| Rain chance this hour | Calibrated chance of at least 0.1 mm this hour, in tens of percent |
| Rain chance today | Chance of rain during the waking part of the day (06–20) that is left: the chance of at least 1 mm in total, but never lower than the highest hour still to come. The 1 mm chance alone is the `chance_1mm` attribute on Precipitation expected today |
| Precipitation today | Median of the models' precipitation for the rest of the waking day |
| Temperature spread | Difference between the 10th and 90th percentile of the models right now: how much they disagree. Attributes `p10` and `p90` |
| Models in use | How many of the 13 models cover this hour and place (diagnostic) |
| SMHI temperature correction | How many degrees the station correction adds right now (diagnostic) |

![Precipitation sensors shown as dashboard cards: no precipitation, risk of sleet, rain likely, risk of rain, risk of snow, snow likely](docs/images/precipitation-states.png)

*The two precipitation sensors shown as dashboard cards (Markdown cards styled with card-mod). The values are examples.*

### Why three levels and not yes/no

A probability can't be turned into a yes/no that is right for everyone: the best limit depends on what the answer is used for. Taking an umbrella is cheap, so a low limit pays off; cancelling something is expensive, so it needs a high one (the cost–loss model in forecast verification). The two sensors therefore give three levels from the calibrated chance, rounded to tens as it is shown:

| Chance | State |
| --- | --- |
| under 20 % | No precipitation |
| 20–40 % | Risk of … |
| 50 % or more | … likely (more likely than not) |

In an automation, use "not No precipitation" for cheap reminders and the "likely" states for bigger decisions. For a single hour, "likely" is rare: it takes about 85 % of the models giving rain, because hourly forecasts are that uncertain. Note that the median of the models is not a 50 % chance: half the models giving rain is a calibrated chance of about 21 % for an hour and 32 % for a day.

The type follows the share of models giving snow: 70 % or more is snow, 30–70 % sleet, otherwise rain.

## How the blend works

| Value | Rule |
| --- | --- |
| Temperature, wind, gusts | Mean of the models |
| Precipitation, cloud cover | Median of the models |
| Wind direction | Vector mean (350° and 10° give 0°, not 180°) |
| Rain chance | Share of models with rain, mapped through calibration tables |
| Day | Each model's max, min and sum per day first, then blended |

The models: ECMWF IFS and AIFS, DWD ICON (global and EU), NOAA GFS, Météo-France ARPEGE, UK Met Office, MET Norway MET Nordic, DMI and KNMI HARMONIE-AROME, Canada GEM, JMA and CMA. Regional models only count where they cover the location. The forecast works across Europe; in the Nordics the blend is widest, and the station correction is Sweden only.

The port follows Himla Weather **v2.0.6**. The rules and tables are recalibrated upstream now and then; this integration follows tagged releases.

## Installation

### HACS (custom repository)

1. In Home Assistant, open **HACS**.
2. Open the menu (three dots, top right) and choose **Custom repositories**.
3. Add `https://github.com/attefall/weather-model-mix` with the type **Integration**.
4. Search for **Weather Model Mix**, download it and restart Home Assistant.

### Manual

Copy the folder `custom_components/weather_model_mix` into the `custom_components` folder of your Home Assistant configuration and restart.

## Setup

**Settings → Devices & services → Add integration → Weather Model Mix.**

- **Name**: used for the entity IDs. The first one defaults to "Weather Model Mix", which gives `weather.weather_model_mix`.
- **Location**: defaults to your home. It is rounded to about 1 km before it is sent anywhere.
- **Correct "right now" with SMHI weather stations**: on by default. Has no effect outside Sweden. Can be changed later under **Configure**.

Add the integration again for more locations.

No API keys are needed.

## Data and update interval

- The model forecast is fetched from Open-Meteo at most once an hour (the models don't update faster). One request asks for 10 variables, the most that counts as a single call in Open-Meteo's free quota.
- SMHI's latest station observations are fetched every 20 minutes.
- Each Home Assistant installation calls the sources from its own IP address.

## How this was built

Weather Model Mix is developed by Magnus Attefall with the help of Claude, an AI assistant from Anthropic. Claude wrote most of the Python code from Himla Weather's Dart source, under my direction and review.

The port is checked against Himla Weather's own test data: the blended values match the app's reference results hour by hour and day by day, and the automated tests run on every change. Questions and bug reports are welcome as GitHub issues.

## Credits and licenses

- **Method and calibration:** [Himla Weather](https://github.com/mickes66/himla-weather) by Mikael Sjösten, LGPL-3.0. The files in this repository that are ported from it say so at the top.
- **Weather data:** [Open-Meteo.com](https://open-meteo.com/), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The underlying models are from ECMWF, DWD, NOAA, Météo-France, UK Met Office, MET Norway, DMI, KNMI, ECCC, JMA and CMA.
- **Observations:** [SMHI open data](https://www.smhi.se/data), licensed CC BY 4.0.

This integration is licensed under the [GNU Lesser General Public License v3.0](LICENSE) (which builds on the [GPL v3.0](COPYING)). It does not use the name, icons or artwork of Himla Weather.

---

## På svenska

Weather Model Mix ger Home Assistant en väderprognos som vägs ihop av 13 vädermodeller, med samma metod som appen [Himla Väder](https://github.com/mickes66/himla-weather). Du får en väderentitet med prognos per timme och 10 dygn, en kalibrerad regnrisk, temperatur och molnighet just nu rättade med SMHI:s stationer, och sensorer för automationer. Ingen API-nyckel behövs. Installera via HACS som anpassat förråd (se ovan), lägg sedan till integrationen under **Inställningar → Enheter och tjänster**.
