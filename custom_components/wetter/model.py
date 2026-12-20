"""Auswertung der Bright-Sky-Daten – reine Funktionen ohne Home Assistant.

- `now_values`: aktuelle Werte (Messung der Station, Lücken aus der Vorhersage der laufenden Stunde)
- `hourly_forecast` / `daily_forecast`: Vorhersage im Format der HA-Wetter-Entität (`native_*`-Schlüssel)
- `radar_steps` / `radar_outlook`: rain radar in 5-minute steps for the next two hours
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, tzinfo
import math
from typing import Any

# Bright-Sky-Symbol → HA-Wetterzustand
CONDITIONS = {
    "clear-day": "sunny",
    "clear-night": "clear-night",
    "partly-cloudy-day": "partlycloudy",
    "partly-cloudy-night": "partlycloudy",
    "cloudy": "cloudy",
    "fog": "fog",
    "wind": "windy",
    "rain": "rainy",
    "sleet": "snowy-rainy",
    "snow": "snowy",
    "hail": "hail",
    "thunderstorm": "lightning-rainy",
}
# "lightning": thunderstorm without rain at the local rain gauge (coordinator)
ALL_CONDITIONS = sorted({*CONDITIONS.values(), "pouring", "lightning"})
# ab so viel Regen pro Stunde heißt es „Starkregen“
POURING_MM = 4.0
# Niederschlagsarten – die „schlimmste“ eines Tages bestimmt sein Symbol
PRECIP_RANK = {"rain": 1, "sleet": 2, "snow": 3, "hail": 4, "thunderstorm": 5}
# so viel Regen am Tag (tagsüber), damit der Tag als Regentag gilt
WET_DAY_MM = 1.0
DAYTIME = range(7, 21)


def parse_time(value: Any) -> datetime | None:
    """ISO-Zeitstempel von Bright Sky (mit Zeitzone) oder None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def condition(icon: Any, precipitation: Any = None) -> str | None:
    """HA-Wetterzustand aus dem Bright-Sky-Symbol; viel Regen wird „pouring“."""
    if not isinstance(icon, str):
        return None
    cond = CONDITIONS.get(icon)
    if cond == "rainy" and isinstance(precipitation, int | float) and precipitation >= POURING_MM:
        return "pouring"
    return cond


def humidity_from_dew_point(temperature: Any, dew_point: Any) -> float | None:
    """Relative Luftfeuchte aus Temperatur und Taupunkt (Magnus-Formel) – die Vorhersage liefert sie oft nicht."""
    if not isinstance(temperature, int | float) or not isinstance(dew_point, int | float):
        return None

    def vapour(t: float) -> float:
        return math.exp(17.62 * t / (243.12 + t))

    return round(max(0.0, min(100.0, 100 * vapour(dew_point) / vapour(temperature))), 0)


def apparent_temperature(temperature: Any, humidity: Any, wind_speed: Any) -> float | None:
    """Gefühlte Temperatur nach Steadman (Australian Bureau of Meteorology), wie bei Open-Meteo.

    Temperatur in °C, relative Feuchte in %, Wind in km/h (10 m). Fehlt der Wind, gilt Windstille: dann wirkt
    nur die Feuchte, das ist näher an der Wahrheit als gar kein Wert. Ohne Temperatur oder Feuchte kein Wert.
    """
    if not isinstance(temperature, int | float) or not isinstance(humidity, int | float):
        return None
    wind_ms = wind_speed / 3.6 if isinstance(wind_speed, int | float) else 0.0
    vapour_hpa = humidity / 100 * 6.105 * math.exp(17.27 * temperature / (237.7 + temperature))
    return round(temperature + 0.33 * vapour_hpa - 0.70 * wind_ms - 4.0, 1)


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


# Below this chance (%) the DWD value is noise: MOSMIX almost never says 0, mostly 1 to 2 % on dry hours
MIN_PRECIP_PROBABILITY = 5


def _prob(value: Any) -> float | None:
    """Precipitation probability in %, values below `MIN_PRECIP_PROBABILITY` count as 0."""
    prob = _num(value)
    return 0.0 if prob is not None and prob < MIN_PRECIP_PROBABILITY else prob


def hour_at(hourly: list[dict[str, Any]], when: datetime) -> dict[str, Any] | None:
    """Die Vorhersage-Stunde, die `when` enthält (Bright Sky stempelt das Ende der Stunde)."""
    best: dict[str, Any] | None = None
    for hour in hourly:
        ts = parse_time(hour.get("timestamp"))
        if ts is None:
            continue
        if ts > when:
            return hour if ts - when <= timedelta(hours=1) else best
        best = hour
    return best


def now_values(current: dict[str, Any] | None, hourly: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
    """Aktuelle Werte: Messung der Station, fehlende Größen aus der Vorhersage der laufenden Stunde."""
    obs = current or {}
    fc = hour_at(hourly, now) or {}

    def pick(*keys: str) -> float | None:
        for key in keys:
            value = _num(obs.get(key))
            if value is not None:
                return value
        return None

    def fallback(obs_value: float | None, key: str) -> float | None:
        return obs_value if obs_value is not None else _num(fc.get(key))

    temperature = fallback(pick("temperature"), "temperature")
    dew_point = fallback(pick("dew_point"), "dew_point")
    precipitation = fallback(pick("precipitation_60"), "precipitation")
    visibility = fallback(pick("visibility"), "visibility")
    solar = _num(fc.get("solar"))
    humidity = pick("relative_humidity")
    if humidity is None:
        humidity = _num(fc.get("relative_humidity"))
    if humidity is None:
        # erst wenn auch die Vorhersage keine Feuchte hat (0 % ist ein Wert, kein Fehlen)
        humidity = humidity_from_dew_point(temperature, dew_point)
    icon = obs.get("icon") if isinstance(obs.get("icon"), str) else fc.get("icon")
    wind_speed = fallback(pick("wind_speed_10", "wind_speed_30", "wind_speed_60"), "wind_speed")
    return {
        "temperature": temperature,
        "apparent_temperature": apparent_temperature(temperature, humidity, wind_speed),
        "dew_point": dew_point,
        "humidity": humidity,
        "pressure": fallback(pick("pressure_msl"), "pressure_msl"),
        "wind_speed": wind_speed,
        "wind_bearing": fallback(pick("wind_direction_10", "wind_direction_30", "wind_direction_60"), "wind_direction"),
        "wind_gust": fallback(
            pick("wind_gust_speed_10", "wind_gust_speed_30", "wind_gust_speed_60"), "wind_gust_speed"
        ),
        "precipitation": precipitation,
        "cloud_cover": fallback(pick("cloud_cover"), "cloud_cover"),
        "visibility": None if visibility is None else round(visibility / 1000, 1),
        # kWh/m² der laufenden Stunde = mittlere Leistung in kW/m² → W/m²
        "solar": None if solar is None else round(solar * 1000, 0),
        "condition": condition(icon, precipitation),
        # Wahrscheinlichkeit für Niederschlag in der laufenden Stunde (DWD MOSMIX, ≥ 0,1 mm)
        "precipitation_probability": _prob(fc.get("precipitation_probability")),
        "observed_at": obs.get("timestamp"),
    }


def _forecast_hour(hour: dict[str, Any], ts: datetime) -> dict[str, Any]:
    temperature, dew_point = _num(hour.get("temperature")), _num(hour.get("dew_point"))
    humidity = _num(hour.get("relative_humidity"))
    if humidity is None:
        humidity = humidity_from_dew_point(temperature, dew_point)
    wind_speed = _num(hour.get("wind_speed"))
    return {
        "datetime": ts.isoformat(),
        "condition": condition(hour.get("icon"), hour.get("precipitation")),
        "native_temperature": temperature,
        "native_apparent_temperature": apparent_temperature(temperature, humidity, wind_speed),
        "native_dew_point": dew_point,
        "humidity": humidity,
        "native_precipitation": _num(hour.get("precipitation")),
        "precipitation_probability": _prob(hour.get("precipitation_probability")),
        "native_pressure": _num(hour.get("pressure_msl")),
        "native_wind_speed": wind_speed,
        "native_wind_gust_speed": _num(hour.get("wind_gust_speed")),
        "wind_bearing": _num(hour.get("wind_direction")),
        "cloud_coverage": _num(hour.get("cloud_cover")),
    }


def hourly_forecast(hourly: list[dict[str, Any]], now: datetime, hours: int) -> list[dict[str, Any]]:
    """Stündliche Vorhersage ab der laufenden Stunde."""
    start = now.replace(minute=0, second=0, microsecond=0)
    out: list[dict[str, Any]] = []
    for hour in hourly:
        ts = parse_time(hour.get("timestamp"))
        if ts is None or ts < start:
            continue
        out.append(_forecast_hour(hour, ts))
        if len(out) >= hours:
            break
    return out


def _day_condition(day: list[tuple[datetime, dict[str, Any]]]) -> str | None:
    """Symbol eines Tages: tagsüber nennenswerter Niederschlag → dessen schlimmste Art, sonst häufigstes Symbol."""
    daytime = [h for t, h in day if t.hour in DAYTIME] or [h for _, h in day]
    rain = sum(_num(h.get("precipitation")) or 0.0 for h in daytime)
    if rain >= WET_DAY_MM:
        kinds = [str(h.get("condition")) for h in daytime if h.get("condition") in PRECIP_RANK]
        if kinds:
            worst = max(kinds, key=lambda k: PRECIP_RANK[k])
            heavy = max((_num(h.get("precipitation")) or 0.0 for h in daytime), default=0.0)
            return condition(worst, heavy)
    icons = Counter(
        str(h.get("icon")).replace("-night", "-day") for h in daytime if isinstance(h.get("icon"), str)
    ).most_common(1)
    return condition(icons[0][0]) if icons else None


def daily_forecast(
    hourly: list[dict[str, Any]], now: datetime, tz: tzinfo, days: int, uv: dict[str, int] | None = None
) -> list[dict[str, Any]]:
    """Tägliche Vorhersage ab heute (Ortszeit): Höchst-/Tiefstwert, Regensumme, höchste Wahrscheinlichkeit.

    `uv`: daily UV index of the DWD by ISO date (German calendar day); a day without a value gets no `uv_index`.
    """
    by_day: dict[str, list[tuple[datetime, dict[str, Any]]]] = {}
    today = now.astimezone(tz).date()
    for hour in hourly:
        ts = parse_time(hour.get("timestamp"))
        if ts is None:
            continue
        local = ts.astimezone(tz)
        if local.date() < today:
            continue
        by_day.setdefault(local.date().isoformat(), []).append((local, hour))

    out: list[dict[str, Any]] = []
    for key in sorted(by_day)[:days]:
        day = by_day[key]
        hours = [h for _, h in day]

        def values(field: str, hours: list[dict[str, Any]] = hours) -> list[float]:
            return [v for v in (_num(h.get(field)) for h in hours) if v is not None]

        temps, rain = values("temperature"), values("precipitation")
        # Regenrisiko des Tages: 6-Std.-Wahrscheinlichkeit (wie die DWD-Tagesvorhersage), sonst die stündliche
        prob = values("precipitation_probability_6h") or values("precipitation_probability")
        wind, gust, clouds = values("wind_speed"), values("wind_gust_speed"), values("cloud_cover")
        midnight = day[0][0].replace(hour=0, minute=0, second=0, microsecond=0)
        out.append(
            {
                "datetime": midnight.isoformat(),
                "condition": _day_condition(day),
                "native_temperature": max(temps) if temps else None,
                "native_templow": min(temps) if temps else None,
                "native_precipitation": round(sum(rain), 1) if rain else None,
                "precipitation_probability": _prob(max(prob)) if prob else None,
                "native_wind_speed": max(wind) if wind else None,
                "native_wind_gust_speed": max(gust) if gust else None,
                "cloud_coverage": round(sum(clouds) / len(clouds)) if clouds else None,
            }
        )
        if uv and (index := uv.get(key)) is not None:
            out[-1]["uv_index"] = index
    return out


def measured_rain(current: dict[str, Any] | None) -> float | None:
    """Rain of the last hour measured at the station (mm), without any forecast fallback."""
    return _num((current or {}).get("precipitation_60"))


# From this much precipitation in a forecast hour it counts as rain (smallest step of the DWD forecast)
RAIN_MM = 0.1


def rain_in(hourly: list[dict[str, Any]], now: datetime, raining: bool, hours: int) -> dict[str, Any] | None:
    """Minutes until the next precipitation, from the hourly forecast (resolution one hour).

    - `raining` (rain measured nearby or at the station within the last hour) → 0 minutes.
    - Otherwise the first forecast hour within `hours` with at least `RAIN_MM`: the rain is assumed to start at the
      beginning of that hour (Bright Sky stamps the end of the hour). Rain in the running hour → 0 minutes.
    - No rain within `hours` → None.
    """
    if raining:
        return {
            "minutes": 0,
            "start": now.isoformat(),
            "precipitation": None,
            "precipitation_probability": None,
            "source": "measurement",
        }
    for hour in hourly:
        ts = parse_time(hour.get("timestamp"))
        if ts is None or ts <= now:
            continue
        if ts - now > timedelta(hours=hours):
            break
        amount = _num(hour.get("precipitation"))
        if amount is None or amount < RAIN_MM:
            continue
        start = max(ts - timedelta(hours=1), now)
        return {
            "minutes": int((start - now).total_seconds() // 60),
            "start": start.isoformat(),
            "precipitation": amount,
            "precipitation_probability": _prob(hour.get("precipitation_probability")),
            "source": "forecast",
        }
    return None


# Rain radar (RV composite of the DWD): one value per 5 minutes, measured now and forecast for the next two hours
RADAR_STEP = timedelta(minutes=5)
# Bright Sky gives 0.01 mm per 5 minutes; times 12 steps per hour, divided by 100 → mm/h
RADAR_MM_PER_HOUR = 0.12


def radar_steps(records: list[dict[str, Any]]) -> list[tuple[datetime, float]]:
    """Radar records of one grid cell as (time, mm/h), oldest first; unreadable records are skipped."""
    out: list[tuple[datetime, float]] = []
    for record in records:
        ts = parse_time(record.get("timestamp"))
        cell: Any = record.get("precipitation_5")
        # `distance=0` answers with a grid of one cell: [[value]]
        while isinstance(cell, list) and cell:
            cell = cell[0]
        value = _num(cell)
        if ts is None or value is None or value < 0:
            continue
        out.append((ts, round(value * RADAR_MM_PER_HOUR, 2)))
    return sorted(out)


def radar_outlook(steps: list[tuple[datetime, float]], now: datetime) -> dict[str, Any] | None:
    """What the radar says from `now` on: intensity now, the steps ahead and the next precipitation.

    - `intensity`: mm/h of the running 5-minute step.
    - `forecast`: ISO time → mm/h for the running step and all later ones.
    - `start`: beginning of the first step with precipitation (in the past by up to 5 minutes when it rains now),
      `end`: beginning of the first dry step after it (None when it rains to the end of the radar forecast),
      `length` in minutes, `max` in mm/h and `sum` in mm of that precipitation. All None without precipitation.
    - None when no step reaches `now` (no data, or data older than the two hours it covers).
    """
    ahead = [(ts, value) for ts, value in steps if ts + RADAR_STEP > now]
    if not ahead:
        return None
    out: dict[str, Any] = {
        "intensity": ahead[0][1],
        "forecast": {ts.isoformat(): value for ts, value in ahead},
        "start": None,
        "end": None,
        "length": None,
        "max": None,
        "sum": None,
    }
    wet = next((i for i, (_, value) in enumerate(ahead) if value > 0), None)
    if wet is None:
        return out
    dry = next((i for i in range(wet, len(ahead)) if ahead[i][1] == 0), None)
    event = [value for _, value in ahead[wet:dry]]
    start = ahead[wet][0]
    end = None if dry is None else ahead[dry][0]
    out.update(
        start=start,
        end=end,
        length=None if end is None else int((end - start).total_seconds() // 60),
        max=max(event),
        # mm/h over 5 minutes each
        sum=round(sum(event) / 12, 2),
    )
    return out


def rain_within(outlook: dict[str, Any] | None, now: datetime, minutes: int) -> bool | None:
    """Does the radar see precipitation now or starting within `minutes`? None without radar data."""
    if outlook is None:
        return None
    start = outlook["start"]
    return start is not None and start - now <= timedelta(minutes=minutes)
