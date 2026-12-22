"""Wetter alle 10 Min., Warnungen alle 2 Min.; beides gespeichert für einen Start ohne Warten."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import math
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfLength,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfVolumetricFlux,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import (
    BaseUnitConverter,
    DistanceConverter,
    PressureConverter,
    SpeedConverter,
    TemperatureConverter,
)

from . import health, model, netatmo, warnings
from .api import BrightSkyClient, DwdHealthClient, NinaClient, WetterError
from .const import (
    CONF_NINA_AREA,
    CONF_NINA_RADIUS,
    DEFAULT_NINA_RADIUS,
    DOMAIN,
    EVENT_WARNING_ENDED,
    EVENT_WARNING_NEW,
    FORECAST_DAYS,
    FORECAST_HOURS,
    HEALTH_INTERVAL,
    HEALTH_LATE,
    HEALTH_MAX_AGE,
    HEALTH_RETRIES,
    LOCAL_KEYS,
    LOCAL_MAX_AGE,
    MEASUREMENT_MAX_AGE,
    NINA_AREA_DISTRICT,
    NINA_AREA_HOME,
    NINA_AREA_RADIUS,
    NINA_AREA_WAIT,
    RADAR_INTERVAL,
    RADAR_MAX_AGE,
    UPDATE_INTERVAL,
    WARNING_END_GRACE,
    WARNING_SOURCE_DOWN,
    WARNINGS_INTERVAL,
    WEATHER_MAX_AGE,
)

_LOGGER = logging.getLogger(__name__)

_FLUX: set[str | None] = {unit.value for unit in UnitOfVolumetricFlux}
type _Rule = tuple[type[BaseUnitConverter], str, set[str | None]]
_WIND: _Rule = (SpeedConverter, UnitOfSpeed.KILOMETERS_PER_HOUR, SpeedConverter.VALID_UNITS - _FLUX)
# Neighbourhood value → (converter, unit of this integration, accepted units). Humidity (%) is taken as it is.
# Rain: an amount (mm, in) or a rate (mm/h, in/h), both as mm in the last hour.
LOCAL_UNITS: dict[str, tuple[_Rule, ...]] = {
    "temperature": ((TemperatureConverter, UnitOfTemperature.CELSIUS, TemperatureConverter.VALID_UNITS),),
    "pressure": ((PressureConverter, UnitOfPressure.HPA, PressureConverter.VALID_UNITS),),
    "wind_speed": (_WIND,),
    "wind_gust": (_WIND,),
    "precipitation": (
        (SpeedConverter, UnitOfVolumetricFlux.MILLIMETERS_PER_HOUR, _FLUX),
        (
            DistanceConverter,
            UnitOfLength.MILLIMETERS,
            {UnitOfLength.MILLIMETERS, UnitOfLength.CENTIMETERS, UnitOfLength.INCHES},
        ),
    ),
}


def _to_native(key: str, value: float, unit: Any) -> float | None:
    """Neighbourhood value in the unit of this integration; None for a unit that does not fit.

    Without a unit the value counts as already in our unit (as before; template sensors often have none).
    """
    rules = LOCAL_UNITS.get(key)
    if not rules or not unit:
        return value
    for converter, native, accepted in rules:
        if unit == native:
            return value
        if unit in accepted:
            return converter.convert(value, unit, native)
    return None


def _changed(old: dict[str, Any] | None, new: dict[str, Any], ignore: str | None = None) -> bool:
    """Unterscheiden sich zwei Stände abseits des Schlüssels `ignore`? (Store nur dann schreiben.)"""
    if old is None:
        return True
    return {k: v for k, v in old.items() if k != ignore} != {k: v for k, v in new.items() if k != ignore}


def _age(data: dict[str, Any] | None, now: datetime) -> timedelta | None:
    """Time since the last answer of the source (`fetched`); None without a stored answer."""
    fetched = model.parse_time((data or {}).get("fetched"))
    return None if fetched is None else now - fetched


def place(latitude: float, longitude: float) -> str:
    """Location key kept in every store (precision as sent to Bright Sky): a state of another place is not shown."""
    return f"{latitude:.4f},{longitude:.4f}"


def _other_place(stored: dict[str, Any], where: str) -> bool:
    """Stored for another location (after a move)? A state without key (older version) counts as this place."""
    return bool(stored.get("where", where) != where)


class _Saving(DataUpdateCoordinator[dict[str, Any]]):
    """Store written with a delay; at unload the last state is written and awaited, after that nothing.

    Otherwise a pending or running write of the unloaded coordinator could land after the reloaded one read or
    wrote the file (e.g. the old place's warnings over the new place's after a move, or a just announced warning
    announced again).
    """

    _store: Store[dict[str, Any]]
    _closed = False

    def _save(self, data: dict[str, Any], delay: float) -> None:
        if self._closed:
            # an update still running at unload: its state must not land over the reloaded entry's
            return
        self._store.async_delay_save(lambda: data, delay)

    async def async_shutdown(self) -> None:
        self._closed = True
        await super().async_shutdown()
        if self.data is not None:
            # cancels a pending delayed write and waits behind one already running (same store, same lock)
            await self._store.async_save(self.data)


@dataclass(slots=True)
class WetterData:
    """Laufzeitdaten eines Eintrags."""

    weather: WetterCoordinator
    warnings: WarningsCoordinator
    radar: RadarCoordinator
    # None when pollen and UV are switched off in the options
    health: HealthCoordinator | None = None


type WetterConfigEntry = ConfigEntry[WetterData]


class WetterCoordinator(_Saving):
    """Holt Messung und Vorhersage; liefert die zusammengeführten aktuellen Werte."""

    config_entry: WetterConfigEntry

    def __init__(self, hass: HomeAssistant, entry: WetterConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=UPDATE_INTERVAL)
        self.client = BrightSkyClient(
            async_get_clientsession(hass), float(entry.data[CONF_LATITUDE]), float(entry.data[CONF_LONGITUDE])
        )
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self._where = place(float(entry.data[CONF_LATITUDE]), float(entry.data[CONF_LONGITUDE]))
        # zusammengeführte Werte, einmal je Aktualisierung gerechnet (alle Entitäten lesen denselben Stand)
        self._values: dict[str, Any] | None = None
        # Bright Sky down and the last answer still shown (logged once per outage)
        self._down = False
        # Option → Entität aus der Nachbarschaft (z. B. Netatmo-Wetterbereich)
        self.local: dict[str, str] = {
            key: str(entry.options[option]) for option, key in LOCAL_KEYS.items() if entry.options.get(option)
        }
        # Sensors of this integration (own entry or another place) are never neighbourhood values: the own one
        # would read itself, two entries reading each other would feed back. The options dialog hides them since
        # 26.12.3; options saved before still name them, so they are skipped here (the stored options stay)
        registry = er.async_get(hass)
        ours = {
            key: entity_id
            for key, entity_id in self.local.items()
            if (reg := registry.async_get(entity_id)) is not None and reg.platform == DOMAIN
        }
        if ours:
            _LOGGER.warning(
                "Nachbarschaftswerte von Wetter & Warnungen selbst werden übergangen, es gilt der DWD-Wert: %s",
                ", ".join(sorted(ours.values())),
            )
            self.local = {key: entity_id for key, entity_id in self.local.items() if key not in ours}

    async def async_restore(self) -> bool:
        """Gespeicherten Stand laden; True, wenn es einen gibt (dann startet die Integration ohne Warten)."""
        stored = await self._store.async_load()
        if not isinstance(stored, dict) or not isinstance(stored.get("hourly"), list) or not stored["hourly"]:
            return False
        if _other_place(stored, self._where):
            # moved by reconfigure: the forecast of the old place is not shown, the next save replaces it
            return False
        self.async_set_updated_data(stored)
        return True

    @callback
    def async_track_local(self) -> None:
        """Bei jeder Änderung eines Nachbarschaftswerts die Entitäten neu schreiben."""
        if not self.local:
            return

        @callback
        def changed(_event: Event[EventStateChangedData]) -> None:
            self.async_update_listeners()

        self.config_entry.async_on_unload(async_track_state_change_event(self.hass, list(self.local.values()), changed))

    async def _async_update_data(self) -> dict[str, Any]:
        today = dt_util.now().date()
        try:
            current, hourly = await asyncio.gather(
                self.client.current(),
                # ab gestern, damit die Stunde um Mitternacht und der heutige Tag vollständig sind
                self.client.hourly(today - timedelta(days=1), today + timedelta(days=FORECAST_DAYS)),
            )
        except WetterError as err:
            kept = self._last_answer(err)
            if kept is None:
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="update_failed",
                    translation_placeholders={"error": str(err)},
                ) from err
            return kept
        if self._down:
            self._down = False
            _LOGGER.info("Bright Sky antwortet wieder")
        data = {
            "where": self._where,
            "current": current,
            "hourly": hourly,
            "fetched": dt_util.utcnow().isoformat(timespec="seconds"),
        }
        if _changed(self.data, data, ignore="fetched"):
            # nur schreiben, wenn sich Messung oder Vorhersage geändert haben, nicht wegen des Zeitstempels allein
            self._save(data, 5)
        return data

    def _last_answer(self, err: WetterError) -> dict[str, Any] | None:
        """Bright Sky down: the last answer goes on, as long as it is younger than WEATHER_MAX_AGE (else None).

        The forecast reaches days ahead, so an outage of some hours is no reason to show nothing (issue #2). The
        station measurement counts only for MEASUREMENT_MAX_AGE, after that the forecast of the running hour
        stands in, as for any value the station does not measure. `fetched` stays the time of the last answer.
        """
        age = _age(self.data, dt_util.utcnow())
        if age is None or age >= WEATHER_MAX_AGE:
            return None
        if not self._down:
            self._down = True
            _LOGGER.warning("Bright Sky nicht erreichbar, die letzte Vorhersage gilt weiter: %s", err)
        if age < MEASUREMENT_MAX_AGE or self.data.get("current") is None:
            return self.data
        data = {**self.data, "current": None}
        # stored too: a restart during the outage must not bring the old measurement back
        self._save(data, 5)
        return data

    @callback
    def async_update_listeners(self) -> None:
        """Vor jeder Benachrichtigung den Wertecache leeren: neue Daten oder geänderter Nachbarschaftswert."""
        self._values = None
        super().async_update_listeners()

    # --- zusammengeführte Werte ------------------------------------------------------------------------

    @property
    def hourly(self) -> list[dict[str, Any]]:
        return list((self.data or {}).get("hourly") or [])

    def today(self) -> dict[str, Any]:
        """Tagesvorhersage für heute (Ortszeit) – wie in weather.get_forecasts."""
        days = model.daily_forecast(self.hourly, dt_util.utcnow(), dt_util.get_default_time_zone(), 1)
        return days[0] if days else {}

    def neighbourhood(self) -> dict[str, Any] | None:
        """Netatmo-Bereich hinter den eingetragenen Nachbarschaftssensoren (für die Diagnose-Sensoren)."""
        data = self.config_entry.data
        return netatmo.area_info(
            self.hass, list(self.local.values()), float(data[CONF_LATITUDE]), float(data[CONF_LONGITUDE])
        )

    def _local_value(self, key: str) -> float | None:
        entity_id = self.local.get(key)
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        if dt_util.utcnow() - state.last_reported > LOCAL_MAX_AGE:
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        # „nan“ oder „inf“ vom Sensor nicht als Messwert übernehmen, dann gilt der DWD-Wert
        if not math.isfinite(value):
            return None
        # e.g. wind in m/s or pressure in kPa: converted, never taken 1:1 as km/h or hPa
        return _to_native(key, value, state.attributes.get(ATTR_UNIT_OF_MEASUREMENT))

    def values(self, now: datetime | None = None) -> dict[str, Any]:
        """Aktuelle Werte; Nachbarschaftswerte gehen vor, solange sie frisch sind.

        Ohne `now` kommt der Stand aus dem Cache, der bei jeder Benachrichtigung der Entitäten neu entsteht.
        """
        if now is None and self._values is not None:
            return self._values
        when = now or dt_util.utcnow()
        out = model.now_values((self.data or {}).get("current"), self.hourly, when)
        sources: dict[str, str] = {}
        for key in LOCAL_KEYS.values():
            local = self._local_value(key)
            if local is not None:
                out[key] = round(local, 1)
                sources[key] = self.local[key]
        out["local_sources"] = sources
        if sources.keys() & {"temperature", "humidity", "wind_speed"}:
            # Gefühlte Temperatur aus den Werten, die jetzt gelten (auch aus der Nachbarschaft)
            out["apparent_temperature"] = model.apparent_temperature(
                out["temperature"], out["humidity"], out["wind_speed"]
            )
        if "precipitation" in sources:
            # Regen vor Ort ändert auch das Symbol (die Station kann trocken melden, während es hier regnet)
            out["condition"] = self._condition_with_local_rain(out)
        # Minutes until rain: measured rain of the last hour (nearby, else the station) means it is raining already;
        # the forecast value that fills a missing station reading does not count as a measurement
        measured = (
            out["precipitation"]
            if "precipitation" in sources
            else model.measured_rain((self.data or {}).get("current"))
        )
        out["rain_in"] = model.rain_in(self.hourly, when, (measured or 0) > 0, FORECAST_HOURS)
        if now is None:
            self._values = out
        return out

    def _condition_with_local_rain(self, out: dict[str, Any]) -> str | None:
        rain = out.get("precipitation") or 0.0
        cond = out.get("condition")
        if rain > 0 and cond not in ("rainy", "pouring", "snowy", "snowy-rainy", "hail", "lightning-rainy"):
            return model.condition("rain", rain)
        if rain == 0 and cond in ("rainy", "pouring"):
            return "cloudy"
        if rain == 0 and cond == "lightning-rainy":
            # Gewitter ohne Regen vor Ort: Blitze bleiben, der Regen fällt weg
            return "lightning"
        # snowy, snowy-rainy und hail bleiben: ein Regenmesser erfasst Schnee und Hagel nicht zuverlässig,
        # 0 mm sagt dann nichts über das Wetter
        return str(cond) if cond else None


class WarningsCoordinator(_Saving):
    """Amtliche Warnungen: DWD für die Gemeinde (Bright Sky) + alle übrigen Anbieter für den Kreis (NINA).

    Fällt eine Quelle aus, bleiben ihre zuletzt bekannten Warnungen stehen, sonst gäbe es eine falsche Entwarnung.
    Abgelaufene Warnungen (`expires`) fallen trotzdem weg; `stale` nennt die ausgefallenen Quellen.
    """

    config_entry: WetterConfigEntry

    def __init__(self, hass: HomeAssistant, entry: WetterConfigEntry, client: BrightSkyClient) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} Warnungen", update_interval=WARNINGS_INTERVAL
        )
        self.client = client
        self.nina = NinaClient(async_get_clientsession(hass))
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.warnings")
        self._latitude, self._longitude = float(entry.data[CONF_LATITUDE]), float(entry.data[CONF_LONGITUDE])
        self._where = place(self._latitude, self._longitude)
        # Which district messages count (options): home only (default), within a radius, or the whole district
        mode = entry.options.get(CONF_NINA_AREA, NINA_AREA_HOME)
        self._district = mode == NINA_AREA_DISTRICT
        self._radius: float | None = (
            float(entry.options.get(CONF_NINA_RADIUS, DEFAULT_NINA_RADIUS)) if mode == NINA_AREA_RADIUS else None
        )
        # Stored with the decisions: after a change of the option the old decisions no longer apply
        self._filter = "district" if self._district else "home" if self._radius is None else f"radius:{self._radius:g}"
        # Volltexte und Warngebiete der NINA-Meldungen je Kennung+Version (ändern sich nur mit neuer Version)
        self._details: dict[str, dict[str, Any]] = {}
        self._geometry: dict[str, dict[str, Any]] = {}
        # Last decision per NINA message id (does its area hit the home?), kept across versions and restarts,
        # so a failed GeoJSON download never flips a message on for one run (push + all-clear).
        self._hits: dict[str, bool] = {}
        # First time a new message was seen without a loadable area
        self._unknown_since: dict[str, datetime] = {}
        # Since when a message with a decision is missing from the dashboard (decision kept for a grace time)
        self._gone: dict[str, datetime] = {}
        # Warnings already announced by event (id → event data), kept across restarts: each warning exactly once
        self._announced: dict[str, dict[str, Any]] = {}
        # Announced warnings missing from the answers since (id → ISO time); they end after WARNING_END_GRACE
        self._missing: dict[str, str] = {}
        # Events of the last update, fired after the entities show the new state
        self._pending: list[tuple[str, dict[str, Any]]] = []
        # Sources without an answer since (first failed request of the outage)
        self._failing: dict[str, datetime] = {}

    async def async_restore(self) -> bool:
        stored = await self._store.async_load()
        if not isinstance(stored, dict) or not isinstance(stored.get("warnings"), list):
            return False
        announced = stored.get("announced")
        if isinstance(announced, dict):
            self._announced = {str(k): dict(v) for k, v in announced.items() if isinstance(v, dict)}
        else:
            # state of an older version: the warnings shown so far count as announced (no second push after update)
            shown = warnings.drop_expired([w for w in stored["warnings"] if isinstance(w, dict)], dt_util.utcnow())
            self._announced = {
                str(w.get("id")): warnings.event_data(w, stored.get("area"), self.config_entry.entry_id) for w in shown
            }
        missing = stored.get("missing")
        if isinstance(missing, dict):
            self._missing = {str(k): str(v) for k, v in missing.items()}
        if _other_place(stored, self._where):
            # Moved by reconfigure: warnings, area, district and NINA decisions of the old place are dropped. Only
            # the announced warnings stay (with their grace clocks), so each one still gets its end event, and a
            # warning that also covers the new place gets no second "new".
            return False
        # an outage that was going on before the restart keeps its start time
        down = stored.get("down")
        for name, value in down.items() if isinstance(down, dict) else ():
            if (since := model.parse_time(value)) is not None:
                self._failing[str(name)] = since
        hits = stored.get("nina_hits")
        # decisions made under another area option are dropped (stored before 26.11.7 = home only)
        if isinstance(hits, dict) and stored.get("nina_filter", "home") == self._filter:
            self._hits = {str(k): bool(v) for k, v in hits.items()}
        self.async_set_updated_data(stored)
        return True

    @property
    def warnings(self) -> list[dict[str, Any]]:
        """Gültige Warnungen (abgelaufene fallen auch zwischen zwei Abfragen weg)."""
        return warnings.drop_expired(list((self.data or {}).get("warnings") or []), dt_util.utcnow())

    @property
    def stale(self) -> list[str]:
        """Quellen, deren letzte Abfrage scheiterte und deren alte Warnungen noch stehen."""
        return list((self.data or {}).get("stale") or [])

    @property
    def down(self) -> dict[str, str]:
        """Sources without an answer for at least WARNING_SOURCE_DOWN (name → ISO time of the first failure)."""
        return dict((self.data or {}).get("down") or {})

    def _outages(self, stale: list[str], before: dict[str, str]) -> dict[str, str]:
        """Follow the outages of both sources; one log line when a source counts as down and when it is back."""
        now = dt_util.utcnow()
        self._failing = {name: self._failing.get(name, now) for name in stale}
        down = {n: t.isoformat(timespec="seconds") for n, t in self._failing.items() if now - t >= WARNING_SOURCE_DOWN}
        for name in down.keys() - before.keys():
            _LOGGER.warning("Warnquelle %s antwortet nicht, neue Warnungen können fehlen", name)
        for name in before.keys() - down.keys():
            _LOGGER.info("Warnquelle %s antwortet wieder", name)
        return down

    def _previous(self, dwd: bool) -> list[dict[str, Any]]:
        return [w for w in self.warnings if (w.get("provider") == "DWD") == dwd]

    async def _async_update_data(self) -> dict[str, Any]:
        old = self.data or {}
        area, ars = old.get("area"), old.get("ars")
        dwd: list[dict[str, Any]] | None = None
        try:
            alerts, location = await self.client.alerts()
        except WetterError as err:
            _LOGGER.debug("DWD-Warnungen nicht erreichbar, behalte die letzten: %s", err)
        else:
            area = location.get("name") or area
            dwd = [warnings.from_dwd(a, area) for a in alerts]
            ars = warnings.ars_from_warn_cell(location.get("warn_cell_id")) or ars
        # Without district NINA cannot be asked. Only when DWD answered is that final ("no NINA warnings"); with DWD
        # down (e.g. first update after a move) NINA counts as down too, so its warnings get no false all-clear.
        try:
            others = await self._nina(ars) if ars else (None if dwd is None else [])
        except Exception:  # noqa: BLE001 - see below
            # Whatever NINA sends: it must never hold back the warnings of the DWD (full trace once per outage)
            log = _LOGGER.debug if "NINA" in self._failing else _LOGGER.error
            log("NINA-Meldungen nicht auswertbar, behalte die letzten", exc_info=True)
            others = None
        stale = [name for name, got in (("DWD", dwd), ("NINA", others)) if got is None]
        merged = (dwd if dwd is not None else self._previous(dwd=True)) + (
            others if others is not None else self._previous(dwd=False)
        )
        found = warnings.drop_expired(warnings.sort(merged), dt_util.utcnow())
        announced = self._announce(found, area, stale)
        data = {
            "where": self._where,
            "warnings": found,
            "area": area,
            "ars": ars,
            "stale": stale,
            "down": self._outages(stale, self.down),
            "nina_hits": dict(self._hits),
            "nina_filter": self._filter,
            "announced": announced,
            "missing": dict(self._missing),
        }
        # `missing` alone (grace clocks, restarted every run while a source is down) is no change worth a write
        if _changed(old, data, ignore="missing"):
            # New or ended warnings are written at once, so a restart right after the event never repeats it
            self._save(data, 0 if self._pending else 5)
        return data

    def _announce(self, found: list[dict[str, Any]], area: Any, stale: list[str]) -> dict[str, dict[str, Any]]:
        """Queue one event per warning that appeared or ended since the last update; returns the new state."""
        entry_id = self.config_entry.entry_id
        now = dt_util.utcnow()
        current = {str(w.get("id")): warnings.event_data(w, area, entry_id) for w in found}
        self._pending = [(EVENT_WARNING_NEW, data) for wid, data in current.items() if wid not in self._announced]
        missing: dict[str, str] = {}
        for wid, data in self._announced.items():
            if wid in current:
                continue
            expires = model.parse_time(data.get("expires"))
            # while its source is down the grace time starts anew: no all-clear without an answer
            since = now if data.get("source") in stale else model.parse_time(self._missing.get(wid)) or now
            if (expires is not None and expires <= now) or now - since >= WARNING_END_GRACE:
                self._pending.append((EVENT_WARNING_ENDED, data))
            else:
                # gone for now: keep it announced (no second "new" if it returns), end it after the grace time
                missing[wid] = since.isoformat()
                current[wid] = data
        self._missing = missing
        self._announced = current
        return dict(current)

    @callback
    def async_update_listeners(self) -> None:
        """Entities first, then the events: an automation triggered by the event already sees the new state."""
        super().async_update_listeners()
        pending, self._pending = self._pending, []
        if self._closed:
            # update finished after unload: its state is not saved, the reloaded entry decides about the events
            return
        # `place`: name of the entry, to tell several places apart. `active`: warnings valid now; an ended warning
        # is an all-clear only at 0 (an updated DWD warning ends under its old id and goes on under a new one)
        extra = {"place": self.config_entry.title, "active": len(self.warnings)}
        for event_type, data in pending:
            self.hass.bus.async_fire(event_type, {**data, **extra})

    async def _nina(self, ars: str) -> list[dict[str, Any]] | None:
        """Nicht-DWD-Meldungen des Kreises mit Volltext, deren Warngebiet das Zuhause trifft; None bei NINA-Ausfall."""
        try:
            items = warnings.nina_items(await self.nina.dashboard(ars))
        except WetterError as err:
            _LOGGER.debug("NINA nicht erreichbar, behalte die letzten Meldungen: %s", err)
            return None
        await self._fetch(items, self._details, self.nina.warning, "Volltext")
        if not self._district:
            # the whole district counts: the areas are not needed
            await self._fetch(items, self._geometry, self.nina.geometry, "Warngebiet")
        keys = {warnings.item_key(i) for i in items}
        ids = {str(i.get("id")) for i in items}
        self._details = {k: v for k, v in self._details.items() if k in keys}
        self._geometry = {k: v for k, v in self._geometry.items() if k in keys}
        now = dt_util.utcnow()
        # A message missing from one dashboard answer keeps its decision for WARNING_END_GRACE (like a warning's
        # end): otherwise it would start from scratch on its return and, without loadable area, count for the
        # whole district after NINA_AREA_WAIT although its area does not hit the home.
        self._gone = {k: v for k, v in self._gone.items() if k in self._hits and k not in ids}
        for wid in self._hits.keys() - ids:
            self._gone.setdefault(wid, now)
        self._hits = {k: v for k, v in self._hits.items() if k in ids or now - self._gone[k] < WARNING_END_GRACE}
        self._gone = {k: v for k, v in self._gone.items() if k in self._hits}
        self._unknown_since = {k: v for k, v in self._unknown_since.items() if k in ids}
        out = []
        for item in items:
            if not self._affected(item, now):
                _LOGGER.debug("NINA-Meldung %s trifft das Zuhause nicht (oder Warngebiet noch offen)", item.get("id"))
                continue
            out.append(warnings.from_nina(item, self._details.get(warnings.item_key(item))))
        return out

    def _affected(self, item: dict[str, Any], now: datetime) -> bool:
        """Does the message's area hit the home? Unknown area (download failed) never flips an earlier decision."""
        if self._district:
            return True
        key, wid = warnings.item_key(item), str(item.get("id"))
        if key in self._geometry:
            # Area loaded: it decides. A loaded area without usable polygons counts for the whole district.
            hit = warnings.covers(self._geometry[key], self._latitude, self._longitude, self._radius)
            self._hits[wid] = hit is not False
            return self._hits[wid]
        if wid in self._hits:
            # Area of this version (or after a restart) not loadable: keep the decision for this message
            return self._hits[wid]
        # Brand-new message without area: wait a few retries (usually the next one works), then warn for the
        # whole district rather than stay silent. The highest CAP level ("Extreme", e.g. MoWaS danger to life)
        # never waits: a warning too many beats a late one.
        extreme = warnings.nina_severity(item, self._details.get(key)) == warnings.SEVERITIES[0]
        if not extreme and now - self._unknown_since.setdefault(wid, now) < NINA_AREA_WAIT:
            return False
        self._hits[wid] = True
        return True

    async def _fetch(
        self,
        items: list[dict[str, Any]],
        cache: dict[str, dict[str, Any]],
        getter: Callable[[str], Awaitable[dict[str, Any]]],
        what: str,
    ) -> None:
        """Fehlende Zusatzdaten (Volltext/Warngebiet) für neue oder geänderte Meldungen nachladen."""
        missing = [i for i in items if warnings.item_key(i) not in cache]
        results = await asyncio.gather(*(getter(str(i["id"])) for i in missing), return_exceptions=True)
        for item, result in zip(missing, results, strict=True):
            if isinstance(result, dict):
                cache[warnings.item_key(item)] = result
            else:
                # Meldung ohne diese Zusatzdaten anzeigen, beim nächsten Durchlauf erneut versuchen
                _LOGGER.debug("NINA-%s für %s fehlt: %s", what, item.get("id"), result)


class RadarCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Rain radar of the DWD for the place (Bright Sky): 5-minute steps, measured now and forecast for two hours.

    Not stored: radar data from before a restart is worthless. Never holds up the start. A failed request keeps
    the last picture for RADAR_MAX_AGE (it reaches two hours ahead), then only the radar entities are unavailable;
    weather and warnings go on.
    """

    config_entry: WetterConfigEntry

    def __init__(self, hass: HomeAssistant, entry: WetterConfigEntry, client: BrightSkyClient) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} Regenradar", update_interval=RADAR_INTERVAL)
        self.client = client
        # radar down and the last picture still shown (logged once per outage)
        self._down = False

    async def _async_update_data(self) -> dict[str, Any]:
        now = dt_util.utcnow()
        try:
            # one step back, so the running 5-minute step is part of the answer
            records = await self.client.radar(now - model.RADAR_STEP)
        except WetterError as err:
            age = _age(self.data, now)
            if age is None or age >= RADAR_MAX_AGE:
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="radar_failed",
                    translation_placeholders={"error": str(err)},
                ) from err
            if not self._down:
                self._down = True
                _LOGGER.warning("Regenradar nicht erreichbar, das letzte Bild gilt weiter: %s", err)
            return self.data
        if self._down:
            self._down = False
            _LOGGER.info("Regenradar antwortet wieder")
        return {"steps": model.radar_steps(records), "fetched": now.isoformat(timespec="seconds")}

    def outlook(self) -> dict[str, Any] | None:
        """Intensity now, steps ahead and next precipitation; None before the first answer."""
        return model.radar_outlook((self.data or {}).get("steps") or [], dt_util.utcnow())


class HealthCoordinator(_Saving):
    """Pollen and UV index of the DWD, published once a day.

    The hourly timer downloads only when new files are due (`next_update` passed, or older than `HEALTH_MAX_AGE`);
    otherwise it just refreshes the entities (a new day shifts today/tomorrow). A failed source keeps its last
    values; this coordinator never touches weather or warnings.
    """

    config_entry: WetterConfigEntry

    def __init__(self, hass: HomeAssistant, entry: WetterConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} Pollen und UV", update_interval=HEALTH_INTERVAL
        )
        self.client = DwdHealthClient(async_get_clientsession(hass))
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.health")
        self._latitude, self._longitude = float(entry.data[CONF_LATITUDE]), float(entry.data[CONF_LONGITUDE])
        # Location the stored pollen region and UV place belong to (a new location looks both up again)
        self._where = place(self._latitude, self._longitude)

    async def async_restore(self) -> bool:
        stored = await self._store.async_load()
        if not isinstance(stored, dict) or stored.get("where") != self._where:
            return False
        self.async_set_updated_data(stored)
        return True

    def _due(self, data: dict[str, Any], now: datetime) -> bool:
        """Download now? First time, after a failed download, at the latest after 12 h, and from `next_update` of
        a known part on hourly for HEALTH_LATE (then a missing new file is only retried with the 12 h).

        A location without pollen region or UV place is not retried hourly.
        """
        fetched = model.parse_time(data.get("fetched"))
        if fetched is None or 0 < int(data.get("failures") or 0) < HEALTH_RETRIES or now - fetched >= HEALTH_MAX_AGE:
            return True
        for part in (data.get("pollen"), data.get("uv")):
            next_update = health.parse_dwd_time((part or {}).get("next_update"))
            if next_update is not None and now >= next_update and fetched < next_update + HEALTH_LATE:
                return True
        return False

    async def _async_update_data(self) -> dict[str, Any]:
        old = self.data if (self.data or {}).get("where") == self._where else {}
        now = dt_util.utcnow()
        due = self._due(old, now)
        # Pollen region: looked up with every download until known; after an error of the service hourly on its
        # own (small request), without downloading the files again. An empty answer waits for the next download.
        cell, region_error = old.get("cell"), bool(old.get("region_error"))
        found = False
        if cell is None and (due or region_error):
            try:
                cell = health.region_cell(await self.client.pollen_region(self._latitude, self._longitude))
            except WetterError as err:
                _LOGGER.debug("Pollenregion nicht ermittelt, nächster Versuch später: %s", err)
                region_error = True
            else:
                region_error, found = False, cell is not None
        if not due and not found:
            return old if region_error == bool(old.get("region_error")) else {**old, "region_error": region_error}
        # A failed download or a file without our region/place keeps the last values (they age out by date)
        pollen, uv = old.get("pollen"), old.get("uv")
        failed = 0
        try:
            raw = await self.client.pollen()
        except WetterError as err:
            _LOGGER.debug("Pollenflug nicht erreichbar, behalte den letzten Stand: %s", err)
            failed += 1
        else:
            pollen = (health.pollen_for(raw, cell) if cell is not None else None) or pollen
        try:
            raw = await self.client.uv()
        except WetterError as err:
            _LOGGER.debug("UV-Index nicht erreichbar, behalte den letzten Stand: %s", err)
            failed += 1
        else:
            uv = health.uv_for(raw, self._latitude, self._longitude) or uv
        if failed == 2 and not pollen and not uv:
            raise UpdateFailed(translation_domain=DOMAIN, translation_key="health_failed")
        data = {
            "where": self._where,
            "cell": cell,
            "pollen": pollen,
            "uv": uv,
            "region_error": region_error,
            # consecutive failed downloads: retried hourly a few times, then only with HEALTH_MAX_AGE
            "failures": int(old.get("failures") or 0) + 1 if failed else 0,
            "fetched": now.isoformat(timespec="seconds"),
        }
        # downloads are rare: always keep the time, so a restart does not download again at once
        self._save(data, 5)
        return data

    def pollen(self, key: str) -> list[Any]:
        """Pollen level `key` for today, tomorrow, day after tomorrow (German calendar days, like the DWD files)."""
        pollen = (self.data or {}).get("pollen") or {}
        values = (pollen.get("values") or {}).get(key) or []
        return health.by_day(values, pollen.get("issued"), dt_util.now(health.DWD_TZ).date())

    def uv(self) -> list[Any]:
        """UV index for today, tomorrow, day after tomorrow (German calendar days, like the DWD files)."""
        uv = (self.data or {}).get("uv") or {}
        return health.by_day(uv.get("values") or [], uv.get("issued"), dt_util.now(health.DWD_TZ).date())

    def uv_by_date(self) -> dict[str, int]:
        """UV index by ISO date (German calendar day) for the daily forecast; days without a value are left out."""
        today = dt_util.now(health.DWD_TZ).date()
        return {
            (today + timedelta(days=offset)).isoformat(): value
            for offset, value in enumerate(self.uv())
            if isinstance(value, int)
        }
