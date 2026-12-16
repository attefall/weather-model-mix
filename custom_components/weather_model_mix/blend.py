"""Multi-model blend, ported from Himla Weather.

This module is a Python port of ``app/lib/data/open_meteo.dart``,
``app/lib/data/blend.dart`` and the weather classification in
``app/lib/ui/look.dart`` from Himla Weather v2.0.6
(https://github.com/mickes66/himla-weather) by Mikael Sjösten,
licensed under the GNU Lesser General Public License v3.0.

It has no Home Assistant dependencies so it can be tested on its own.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone, tzinfo
import math
from typing import Any

# Ported from Himla Weather release:
UPSTREAM_VERSION = "v2.0.6"

# The 13 models that are blended (same as in the upstream backtest).
MODELS: tuple[str, ...] = (
    "ecmwf_ifs025",
    "ecmwf_aifs025_single",
    "icon_global",
    "icon_eu",
    "gfs_global",
    "meteofrance_arpege_europe",
    "ukmo_global_deterministic_10km",
    "metno_nordic",
    "dmi_harmonie_arome_europe",
    "knmi_harmonie_arome_europe",
    "gem_global",
    "jma_gsm",
    "cma_grapes_global",
)

# A model only counts for an hour when it has all of these.
VARIABLES: tuple[str, ...] = (
    "temperature_2m",
    "precipitation",
    "snowfall",
    "wind_speed_10m",
    "wind_gusts_10m",
    "wind_direction_10m",
    "cloud_cover",
)

# Fetched too, but not required. Ten variables in total: more counts as
# more than one call in Open-Meteo's quota.
OPTIONAL_VARIABLES: tuple[str, ...] = (
    "weather_code",
    "relative_humidity_2m",
    "dew_point_2m",
)

FORECAST_DAYS = 10
PAST_DAYS = 3

# Open-Meteo's sums and maxima apply to the hour BEFORE the timestamp.
# Hours here are labelled by their start, so these are shifted one step.
PRECEDING_HOUR = frozenset({"precipitation", "snowfall", "wind_gusts_10m"})

# weather_code applies "now" for clouds and fog but to the hour before for
# precipitation and thunder: the shifted series is stored under this name.
WEATHER_CODE_HOUR = "weather_code_hour"

RAIN_HOUR = 0.1  # mm in an hour counts as rain
RAIN_DAY = 1.0  # mm in the waking part of a day counts as a wet day
WAKE_FROM, WAKE_TO = 6, 20

# Share of models with rain -> how often it actually rained. Fitted
# upstream against SMHI observations in Eskilstuna, Gothenburg and
# Stockholm 2024-09..2026-10.
_HOUR_CHANCES: tuple[tuple[float, float], ...] = (
    (0.000, 0.003),
    (0.085, 0.020),
    (0.156, 0.043),
    (0.249, 0.081),
    (0.352, 0.114),
    (0.467, 0.186),
    (0.565, 0.248),
    (0.663, 0.314),
    (0.771, 0.413),
    (0.864, 0.513),
    (0.977, 0.774),
)
_DAY_CHANCES: tuple[tuple[float, float], ...] = (
    (0.000, 0.011),
    (0.088, 0.057),
    (0.151, 0.093),
    (0.265, 0.160),
    (0.356, 0.186),
    (0.461, 0.296),
    (0.573, 0.368),
    (0.666, 0.481),
    (0.759, 0.545),
    (0.870, 0.638),
    (0.989, 0.858),
)

LIKELY_RAIN = 0.2


def coarse(degrees: float) -> float:
    """Round to two decimals (about 1 km) so no exact position is sent."""
    return _round_half_up(degrees * 100) / 100


def _round_half_up(x: float) -> float:
    """Dart's round(): halves away from zero (Python rounds to even)."""
    return math.copysign(math.floor(abs(x) + 0.5), x)


def forecast_params(lat: float, lon: float) -> dict[str, str]:
    """Query parameters for Open-Meteo's forecast API."""
    return {
        "latitude": str(coarse(lat)),
        "longitude": str(coarse(lon)),
        "hourly": ",".join((*VARIABLES, *OPTIONAL_VARIABLES)),
        "models": ",".join(MODELS),
        "forecast_days": str(FORECAST_DAYS),
        "past_days": str(PAST_DAYS),
        "timezone": "auto",
        "timeformat": "unixtime",
        "wind_speed_unit": "ms",
    }


def _interpolate(table: tuple[tuple[float, float], ...], x: float) -> float:
    if x <= table[0][0]:
        return table[0][1]
    for i in range(1, len(table)):
        x1, y1 = table[i]
        if x <= x1:
            x0, y0 = table[i - 1]
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return table[-1][1]


def hour_chance(share: float) -> float:
    """Chance of rain in an hour when ``share`` of the models give >= 0.1 mm."""
    return _interpolate(_HOUR_CHANCES, share)


def day_chance(share: float) -> float:
    """Chance of a wet day when ``share`` of the models give >= 1 mm."""
    return _interpolate(_DAY_CHANCES, share)


def rain_percent(chance: float) -> int:
    """Rain chance as shown: rounded to tens, it is not more exact than that."""
    return int(_round_half_up(chance * 10)) * 10


def mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def percentile(xs: list[float], p: float) -> float:
    """Percentile with linear interpolation, p in 0..1."""
    s = sorted(xs)
    pos = (len(s) - 1) * p
    lo, hi = math.floor(pos), math.ceil(pos)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def median(xs: list[float]) -> float:
    return percentile(xs, 0.5)


def mean_direction(degrees: list[float]) -> float | None:
    """Wind direction as a vector mean (350 and 10 give 0, not 180)."""
    if not degrees:
        return None
    x = mean([math.cos(math.radians(d)) for d in degrees])
    y = mean([math.sin(math.radians(d)) for d in degrees])
    if abs(x) < 1e-9 and abs(y) < 1e-9:
        return None
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def _start_of_hour(xs: list[float | None]) -> list[float | None]:
    """The value labelled with the next hour; the last hour keeps its own."""
    return xs if not xs else [*xs[1:], xs[-1]]


@dataclass
class ModelForecast:
    """All models' hourly series for one point. ``times`` are UTC."""

    times: list[datetime]
    # series[variable][model] = value per hour (None where the model ends).
    series: dict[str, dict[str, list[float | None]]]
    timezone_name: str | None = None

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> ModelForecast:
        hourly = data["hourly"]
        times = [
            datetime.fromtimestamp(t, timezone.utc)
            if isinstance(t, (int, float))
            else datetime.fromisoformat(f"{t}+00:00")
            for t in hourly["time"]
        ]
        series: dict[str, dict[str, list[float | None]]] = {}
        for variable in (*VARIABLES, *OPTIONAL_VARIABLES):
            per_model: dict[str, list[float | None]] = {}
            for model in MODELS:
                values = hourly.get(f"{variable}_{model}")
                if values is None:
                    continue
                xs = [None if v is None else float(v) for v in values]
                per_model[model] = (
                    _start_of_hour(xs) if variable in PRECEDING_HOUR else xs
                )
            series[variable] = per_model
        series[WEATHER_CODE_HOUR] = {
            m: _start_of_hour(xs)
            for m, xs in series.get("weather_code", {}).items()
        }
        return cls(times, series, data.get("timezone"))

    def value(self, variable: str, model: str, i: int) -> float | None:
        xs = self.series.get(variable, {}).get(model)
        if xs is None or i >= len(xs):
            return None
        return xs[i]


@dataclass
class Hour:
    time: datetime  # local (aware) start of the hour
    models: int
    temperature: float
    temp_low: float
    temp_high: float
    precipitation: float
    rain_chance: float
    wind: float
    gusts: float
    wind_from: float | None
    cloud: float
    snow_share: float
    thunder_share: float = 0.0
    fog_share: float = 0.0
    humidity: float | None = None
    dew_point: float | None = None


@dataclass
class Day:
    date: date
    start: datetime  # local midnight (aware)
    models: int
    high: float
    high_low: float
    high_high: float
    low: float
    precipitation: float  # waking part (06-20), median of model sums
    rain_chance: float
    wind: float
    gusts: float
    cloud: float  # daytime (06-18)
    snow_share: float
    thunder_share: float
    hours: list[Hour] = field(default_factory=list)
    # Chance of >= 1 mm in the waking part, Himla's "wet day". For days ahead
    # it is the same as rain_chance; for today rain_chance is raised to the
    # highest hour left (see rest()).
    wet_chance: float = 0.0
    # Each model's precipitation hour by hour in the waking part.
    model_rain: list[list[tuple[datetime, float]]] = field(default_factory=list)

    @staticmethod
    def rain_from(
        per_model: list[list[tuple[datetime, float]]], start: datetime
    ) -> tuple[float, float]:
        """(mm, chance) for the models' hours from ``start`` on."""
        if not per_model:
            return (0.0, 0.0)
        if not any(t >= start for hs in per_model for t, _ in hs):
            return (0.0, 0.0)
        # Rounded to 0.01 mm so the 1 mm limit does not depend on how the
        # decimals happen to add up.
        sums = [
            _round_half_up(sum(mm for t, mm in hs if t >= start) * 100) / 100
            for hs in per_model
        ]
        return (
            median(sums),
            day_chance(len([s for s in sums if s >= RAIN_DAY]) / len(sums)),
        )

    def rest(self, now: datetime) -> Day:
        """Today: only the waking time that is left (from the current hour)."""
        if not self.model_rain:
            return self
        start = now.replace(minute=0, second=0, microsecond=0)
        mm, wet = Day.rain_from(self.model_rain, start)
        # "Today" must never read lower than an hour still to come: a 50 %
        # hour at 19 and "20 % today" looks like a contradiction, even though
        # the day figure only asks for >= 1 mm in total.
        left = [
            h.rain_chance
            for h in self.hours
            if h.time >= start and WAKE_FROM <= h.time.hour < WAKE_TO
        ]
        return replace(
            self,
            precipitation=mm,
            rain_chance=max([wet, *left]),
            wet_chance=wet,
        )


def _values_at(f: ModelForecast, i: int) -> dict[str, dict[str, float]]:
    """Values for hour i, per model that has all variables that hour."""
    out: dict[str, dict[str, float]] = {}
    for model in MODELS:
        row: dict[str, float] = {}
        for variable in VARIABLES:
            v = f.value(variable, model, i)
            if v is None:
                break
            row[variable] = v
        if len(row) == len(VARIABLES):
            out[model] = row
    return out


def blend_hours(f: ModelForecast, tz: tzinfo) -> list[Hour]:
    hours: list[Hour] = []
    for i, t in enumerate(f.times):
        rows = list(_values_at(f, i).values())
        if len(rows) < 2:
            continue

        def v(name: str, rows: list[dict[str, float]] = rows) -> list[float]:
            return [r[name] for r in rows]

        temps = v("temperature_2m")
        raining = [r for r in rows if r["precipitation"] >= RAIN_HOUR]
        snow_share = (
            0.0
            if not raining
            else len([r for r in raining if r["snowfall"] > 0]) / len(raining)
        )
        codes = _present(f, "weather_code", i)
        hour_codes = _present(f, WEATHER_CODE_HOUR, i)

        def optional_mean(variable: str, i: int = i) -> float | None:
            xs = _present(f, variable, i)
            return mean(xs) if xs else None

        hours.append(
            Hour(
                time=t.astimezone(tz),
                models=len(rows),
                temperature=mean(temps),
                temp_low=percentile(temps, 0.1),
                temp_high=percentile(temps, 0.9),
                precipitation=median(v("precipitation")),
                rain_chance=hour_chance(len(raining) / len(rows)),
                wind=mean(v("wind_speed_10m")),
                gusts=mean(v("wind_gusts_10m")),
                wind_from=mean_direction(v("wind_direction_10m")),
                # Median: models often disagree between overcast and partly.
                cloud=median(v("cloud_cover")),
                snow_share=snow_share,
                thunder_share=_share(hour_codes, lambda c: c >= 95),
                fog_share=_share(codes, lambda c: c in (45, 48)),
                humidity=optional_mean("relative_humidity_2m"),
                dew_point=optional_mean("dew_point_2m"),
            )
        )
    return hours


def _present(f: ModelForecast, variable: str, i: int) -> list[float]:
    out = []
    for m in MODELS:
        v = f.value(variable, m, i)
        if v is not None:
            out.append(v)
    return out


def _share(xs: list[float], test) -> float:
    return 0.0 if not xs else len([x for x in xs if test(x)]) / len(xs)


def blend_days(f: ModelForecast, hours: list[Hour], tz: tzinfo) -> list[Day]:
    """Days in the place's time. Each model's daily values (max, min, sum)
    are computed on their own and then blended; only models with all of the
    day's hours count."""
    by_date: dict[date, list[int]] = {}
    for i, t in enumerate(f.times):
        by_date.setdefault(t.astimezone(tz).date(), []).append(i)
    days: list[Day] = []
    for d, idx in by_date.items():
        if len(idx) < 23:  # first/last day incomplete
            continue
        per_model: dict[str, list[dict[str, float]]] = {}
        for i in idx:
            for m, row in _values_at(f, i).items():
                per_model.setdefault(m, []).append(row)
        complete = [rows for rows in per_model.values() if len(rows) == len(idx)]
        if len(complete) < 2:
            continue

        def each(fn, complete=complete) -> list[float]:
            return [fn(rows) for rows in complete]

        highs = each(lambda rows: max(r["temperature_2m"] for r in rows))
        times = [f.times[i].astimezone(tz) for i in idx]
        model_rain = [
            [
                (t, rows[k]["precipitation"])
                for k, t in enumerate(times)
                if WAKE_FROM <= t.hour < WAKE_TO
            ]
            for rows in complete
        ]
        start = datetime(d.year, d.month, d.day, tzinfo=tz)
        rain_mm, rain_chance = Day.rain_from(model_rain, start)
        day_hours = [h for h in hours if h.time.date() == d]
        daytime = [h for h in day_hours if 6 <= h.time.hour < 18]
        wet = [h for h in daytime if h.precipitation >= RAIN_HOUR]
        days.append(
            Day(
                date=d,
                start=start,
                models=len(complete),
                high=mean(highs),
                high_low=percentile(highs, 0.1),
                high_high=percentile(highs, 0.9),
                low=mean(each(lambda rows: min(r["temperature_2m"] for r in rows))),
                precipitation=rain_mm,
                rain_chance=rain_chance,
                wet_chance=rain_chance,
                wind=mean(each(lambda rows: max(r["wind_speed_10m"] for r in rows))),
                gusts=mean(each(lambda rows: max(r["wind_gusts_10m"] for r in rows))),
                cloud=mean([h.cloud for h in daytime]) if daytime else 0.0,
                snow_share=mean([h.snow_share for h in wet]) if wet else 0.0,
                thunder_share=max((h.thunder_share for h in day_hours), default=0.0),
                hours=day_hours,
                model_rain=model_rain,
            )
        )
    return days


def feels_like(temp: float, wind_ms: float, humidity: float | None) -> float:
    """Wind chill (SMHI's formula) at <= 10 degrees, heat index at >= 27."""
    kmh = wind_ms * 3.6
    if temp <= 10 and kmh >= 4.8:
        v = kmh**0.16
        return min(temp, 13.12 + 0.6215 * temp - 11.37 * v + 0.3965 * temp * v)
    if temp >= 27 and humidity is not None and humidity >= 40:
        t = temp * 9 / 5 + 32
        r = humidity
        hi = (
            -42.379
            + 2.04901523 * t
            + 10.14333127 * r
            - 0.22475541 * t * r
            - 0.00683783 * t * t
            - 0.05481717 * r * r
            + 0.00122874 * t * t * r
            + 0.00085282 * t * r * r
            - 0.00000199 * t * t * r * r
        )
        return max(temp, (hi - 32) * 5 / 9)
    return temp


# --- Weather classification (look.dart) -------------------------------------

COVER_CLEAR, COVER_PARTLY, COVER_MOSTLY, COVER_OVERCAST = range(4)
FALL_NONE, FALL_DRIZZLE, FALL_RAIN, FALL_SLEET, FALL_SNOW = range(5)


def cover_for(cloud: float) -> int:
    if cloud < 25:
        return COVER_CLEAR
    if cloud < 65:
        return COVER_PARTLY
    if cloud < 90:
        return COVER_MOSTLY
    return COVER_OVERCAST


def _fall(amount: float, light: float, none: float, snow_share: float) -> int:
    if amount < none:
        return FALL_NONE
    if snow_share >= 0.7:
        return FALL_SNOW
    if snow_share >= 0.3:
        return FALL_SLEET
    return FALL_DRIZZLE if amount < light else FALL_RAIN


@dataclass(frozen=True)
class Look:
    cover: int
    fall: int
    night: bool = False
    thunder: bool = False
    fog: bool = False

    @classmethod
    def hour(cls, h: Hour, night: bool) -> Look:
        fall = _fall(h.precipitation, 0.5, RAIN_HOUR, h.snow_share)
        return cls(
            cover_for(h.cloud),
            fall,
            night=night,
            thunder=h.thunder_share >= 0.3,
            fog=fall == FALL_NONE and h.fog_share >= 0.5,
        )

    @classmethod
    def day(cls, d: Day) -> Look:
        return cls(
            cover_for(d.cloud),
            _fall(d.precipitation, 4, RAIN_DAY, d.snow_share),
            thunder=d.thunder_share >= 0.3,
        )

    def ha_condition(self) -> str:
        """Home Assistant's weather condition for this look."""
        if self.thunder:
            return "lightning-rainy" if self.fall != FALL_NONE else "lightning"
        if self.fall == FALL_SNOW:
            return "snowy"
        if self.fall == FALL_SLEET:
            return "snowy-rainy"
        if self.fall == FALL_RAIN:
            return "rainy"
        if self.fall == FALL_DRIZZLE:
            return "rainy"
        if self.fog:
            return "fog"
        if self.cover == COVER_CLEAR:
            return "clear-night" if self.night else "sunny"
        if self.cover == COVER_PARTLY:
            return "partlycloudy"
        return "cloudy"


# --- "Right now" from SMHI stations (observed.dart) --------------------------

SMHI_TEMPERATURE, SMHI_CLOUD = 1, 16
MAX_AGE = timedelta(minutes=150)
STATION_KM = 50.0
CLOUDIER_GAP = 70.0


@dataclass(frozen=True)
class Station:
    id: str
    lat: float
    lon: float
    time: datetime  # UTC hour of the measurement
    value: float


def parse_smhi_latest(data: dict[str, Any]) -> list[Station]:
    """Stations with an approved or unchecked value (not 'R', removed)."""
    out = []
    for s in data.get("station", []) or []:
        for v in s.get("value") or []:
            try:
                value = float(v["value"])
            except (KeyError, TypeError, ValueError):
                continue
            if v.get("quality") == "R":
                continue
            out.append(
                Station(
                    str(s["key"]),
                    float(s["latitude"]),
                    float(s["longitude"]),
                    datetime.fromtimestamp(v["date"] / 1000, timezone.utc),
                    value,
                )
            )
    return out


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    d_lat, d_lon = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(d_lon / 2) ** 2
    )
    return 2 * r * math.asin(math.sqrt(a))


def nearby_stations(
    stations: list[Station], lat: float, lon: float, now: datetime
) -> list[tuple[Station, float]]:
    """At most four stations within 50 km with a fresh value, nearest first."""
    out = [
        (s, distance_km(lat, lon, s.lat, s.lon))
        for s in stations
        if now - s.time <= MAX_AGE
    ]
    out = sorted((e for e in out if e[1] <= STATION_KM), key=lambda e: e[1])
    return out[:4]


def station_model_params(stations: list[Station]) -> dict[str, str]:
    """Open-Meteo query for the models' temperature at the stations."""
    return {
        "latitude": ",".join(str(s.lat) for s in stations),
        "longitude": ",".join(str(s.lon) for s in stations),
        "hourly": "temperature_2m",
        "models": ",".join(MODELS),
        "past_hours": "3",
        "forecast_hours": "3",
        "timezone": "GMT",
    }


def parse_station_models(
    data: Any, ids: list[str]
) -> dict[str, dict[datetime, float]]:
    """The models' mean temperature per UTC hour at each station."""
    locations = data if isinstance(data, list) else [data]
    out: dict[str, dict[datetime, float]] = {}
    for loc, sid in zip(locations, ids, strict=False):
        hourly = loc["hourly"]
        means: dict[datetime, float] = {}
        for t, ts in enumerate(hourly["time"]):
            values = []
            for m in MODELS:
                xs = hourly.get(f"temperature_2m_{m}")
                if xs is not None and t < len(xs) and xs[t] is not None:
                    values.append(float(xs[t]))
            if len(values) >= 2:
                means[datetime.fromisoformat(f"{ts}+00:00")] = mean(values)
        out[sid] = means
    return out


def temperature_correction(
    nearby: list[tuple[Station, float]],
    model_at: dict[str, dict[datetime, float]],
) -> float | None:
    """How much the temperature right now should be corrected (degrees)."""
    total = weights = 0.0
    nearest: float | None = None
    for s, km in nearby:
        model = model_at.get(s.id, {}).get(s.time)
        if model is None:
            continue
        w = 1 / max(km, 1) ** 2
        total += w * (s.value - model)
        weights += w
        nearest = km if nearest is None else min(nearest, km)
    if weights == 0 or nearest is None:
        return None
    k = 0.5 if nearest <= 20 else 0.3
    return k * total / weights


def cloud_now(model: float, station: Station | None, now: datetime) -> float:
    """Clouds right now (%) with the station's measurement weighed in."""
    if station is None:
        return model
    measured = min(max(station.value, 0.0), 100.0)
    if measured - model >= CLOUDIER_GAP:
        w = 0.5
    elif now - station.time <= timedelta(minutes=90):
        w = 0.9
    else:
        w = 0.7
    return (1 - w) * model + w * measured


# --- Precipitation outlook (Weather Model Mix) ------------------------------
# A three-level answer to "will it rain or snow?". The level comes from the
# calibrated chance, rounded to tens as it is shown: under 20 % "none",
# 20-40 % "possible", 50 % and up "likely" (more likely than not). The type
# uses the same snow-share limits as the weather icons.

OUTLOOK_POSSIBLE = 20  # percent
OUTLOOK_LIKELY = 50  # percent

PRECIP_RAIN, PRECIP_SLEET, PRECIP_SNOW = "rain", "sleet", "snow"
OUTLOOK_NONE = "none"
OUTLOOK_OPTIONS: tuple[str, ...] = (
    OUTLOOK_NONE,
    "possible_rain",
    "possible_sleet",
    "possible_snow",
    "likely_rain",
    "likely_sleet",
    "likely_snow",
)


def precip_type(snow_share: float) -> str:
    if snow_share >= 0.7:
        return PRECIP_SNOW
    if snow_share >= 0.3:
        return PRECIP_SLEET
    return PRECIP_RAIN


def outlook_level(percent: int) -> str:
    if percent >= OUTLOOK_LIKELY:
        return "likely"
    if percent >= OUTLOOK_POSSIBLE:
        return "possible"
    return OUTLOOK_NONE


def outlook(chance: float, snow_share: float) -> str:
    """'none', or '<possible|likely>_<rain|sleet|snow>'."""
    level = outlook_level(rain_percent(chance))
    if level == OUTLOOK_NONE:
        return OUTLOOK_NONE
    return f"{level}_{precip_type(snow_share)}"


def day_snow_share(day: Day, now: datetime | None = None) -> float:
    """Snow share for the waking hours left, weighted by each hour's chance.

    Day.snow_share only counts hours where the median gives rain, so it is
    0 on a day with only a risk of snow; weighting by chance keeps the type
    meaningful when the answer is 'possible'.
    """
    start = (
        now.replace(minute=0, second=0, microsecond=0)
        if now is not None
        else day.start
    )
    hours = [
        h
        for h in day.hours
        if WAKE_FROM <= h.time.hour < WAKE_TO and h.time >= start
    ]
    weight = sum(h.rain_chance for h in hours)
    if weight <= 0:
        return day.snow_share
    return sum(h.snow_share * h.rain_chance for h in hours) / weight
