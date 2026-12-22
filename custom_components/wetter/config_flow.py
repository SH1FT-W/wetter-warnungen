"""Einrichtung: Name + Ort; Optionen: Werte aus der Nachbarschaft (z. B. Netatmo-Wetterbereich)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_LATITUDE, CONF_LOCATION, CONF_LONGITUDE, CONF_NAME
from homeassistant.core import callback
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    LocationSelector,
    LocationSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)
from homeassistant.util import dt as dt_util
import voluptuous as vol

from . import netatmo
from .api import BrightSkyClient, NotCoveredError, WetterError
from .const import (
    CONF_LOCAL_HUMIDITY,
    CONF_LOCAL_PRECIPITATION,
    CONF_LOCAL_PRESSURE,
    CONF_LOCAL_TEMPERATURE,
    CONF_LOCAL_WIND_GUST,
    CONF_LOCAL_WIND_SPEED,
    CONF_NINA_AREA,
    CONF_NINA_RADIUS,
    CONF_POLLEN_UV,
    DEFAULT_NINA_RADIUS,
    DOMAIN,
    MAX_NINA_RADIUS,
    NINA_AREA_HOME,
    NINA_AREAS,
)

DEFAULT_NAME = "Wetter"

LOCAL_CLASSES: dict[str, str | list[str]] = {
    CONF_LOCAL_TEMPERATURE: SensorDeviceClass.TEMPERATURE,
    CONF_LOCAL_HUMIDITY: SensorDeviceClass.HUMIDITY,
    CONF_LOCAL_PRECIPITATION: [SensorDeviceClass.PRECIPITATION.value, SensorDeviceClass.PRECIPITATION_INTENSITY.value],
    CONF_LOCAL_PRESSURE: [SensorDeviceClass.ATMOSPHERIC_PRESSURE.value, SensorDeviceClass.PRESSURE.value],
    CONF_LOCAL_WIND_SPEED: SensorDeviceClass.WIND_SPEED,
    CONF_LOCAL_WIND_GUST: SensorDeviceClass.WIND_SPEED,
}


def _coords(user_input: dict[str, Any]) -> tuple[float, float]:
    return float(user_input[CONF_LOCATION][CONF_LATITUDE]), float(user_input[CONF_LOCATION][CONF_LONGITUDE])


class WetterConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ort wählen, kurz bei Bright Sky prüfen."""

    VERSION = 1

    def __init__(self) -> None:
        self._name = DEFAULT_NAME
        self._where = (0.0, 0.0)

    async def _check(self) -> dict[str, str]:
        """Kurz bei Bright Sky nachfragen, ob es für den Ort eine Vorhersage gibt."""
        try:
            today = dt_util.now().date()
            await BrightSkyClient(async_get_clientsession(self.hass), *self._where).hourly(today, today)
        except NotCoveredError:
            return {"base": "no_weather"}
        except WetterError:
            return {"base": "cannot_connect"}
        return {}

    async def _covered(self) -> bool:
        """False when the DWD does not warn for the place (outside Germany); an outage says nothing about it."""
        try:
            await BrightSkyClient(async_get_clientsession(self.hass), *self._where).alerts()
        except NotCoveredError:
            return False
        except WetterError:
            return True
        return True

    async def async_step_no_warnings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Weather, but never a warning: say so before it is set up, else "no warnings" looks like all is calm."""
        if user_input is not None:
            return self._finish()
        return self.async_show_form(step_id="no_warnings")

    def _finish(self) -> ConfigFlowResult:
        lat, lon = self._where
        data = {CONF_LATITUDE: lat, CONF_LONGITUDE: lon}
        if self.source == SOURCE_RECONFIGURE:
            return self.async_update_reload_and_abort(
                self._get_reconfigure_entry(), unique_id=self.unique_id, data=data
            )
        # Netatmo-Wetterbereich in der Nähe? Dann gleich als Nachbarschaftswerte eintragen.
        return self.async_create_entry(title=self._name, data=data, options=netatmo.suggest(self.hass, lat, lon))

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            lat, lon = self._where = _coords(user_input)
            # a blank name would give a device and entity IDs without a name
            self._name = user_input[CONF_NAME].strip() or DEFAULT_NAME
            await self.async_set_unique_id(f"{lat:.3f},{lon:.3f}")
            self._abort_if_unique_id_configured()
            if not (errors := await self._check()):
                return self._finish() if await self._covered() else await self.async_step_no_warnings()
        home = {CONF_LATITUDE: self.hass.config.latitude, CONF_LONGITUDE: self.hass.config.longitude}
        if user_input is not None:
            # After an error the form shows what was entered
            home = user_input[CONF_LOCATION]
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default=self._name): TextSelector(),
                vol.Required(CONF_LOCATION, default=home): LocationSelector(LocationSelectorConfig(radius=False)),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ort ändern (z. B. nach einem Umzug) – Entitäten, Optionen und Verlauf bleiben."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            lat, lon = self._where = _coords(user_input)
            await self.async_set_unique_id(f"{lat:.3f},{lon:.3f}")
            self._abort_if_location_taken(entry)
            if not (errors := await self._check()):
                return self._finish() if await self._covered() else await self.async_step_no_warnings()
        current = {CONF_LATITUDE: entry.data[CONF_LATITUDE], CONF_LONGITUDE: entry.data[CONF_LONGITUDE]}
        if user_input is not None:
            current = user_input[CONF_LOCATION]
        schema = vol.Schema(
            {vol.Required(CONF_LOCATION, default=current): LocationSelector(LocationSelectorConfig(radius=False))}
        )
        return self.async_show_form(step_id="reconfigure", data_schema=schema, errors=errors)

    def _abort_if_location_taken(self, entry: ConfigEntry) -> None:
        """Ein anderer schon eingerichteter Ort darf nicht doppelt entstehen; derselbe Eintrag ist ok."""
        for other in self._async_current_entries(include_ignore=False):
            if other.entry_id != entry.entry_id and other.unique_id == self.unique_id:
                raise AbortFlow("already_configured")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> WetterOptionsFlow:
        return WetterOptionsFlow()


class WetterOptionsFlow(OptionsFlowWithReload):
    """Nachbarschaftswerte: gehen vor den DWD-Messwerten, solange sie frisch sind (höchstens 1 Std. alt)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            # empty sensor fields are dropped; the pollen/UV switch is kept also when off
            return self.async_create_entry(data={k: v for k, v in user_input.items() if v or isinstance(v, bool)})
        fields: dict[Any, Any] = {}
        # Empty fields: suggest the sensors of a nearby Netatmo weather area, but only until the dialog was saved
        # once (the pollen/UV switch is always stored then); fields emptied on purpose stay empty (DWD)
        data = self.config_entry.data
        options = self.config_entry.options
        proposal = (
            {}
            if any(options.get(key) for key in LOCAL_CLASSES) or CONF_POLLEN_UV in options
            else netatmo.suggest(self.hass, float(data[CONF_LATITUDE]), float(data[CONF_LONGITUDE]))
        )
        # Our own sensors would feed back into themselves: not offered as neighbourhood values
        own = sorted(e.entity_id for e in er.async_get(self.hass).entities.values() if e.platform == DOMAIN)
        for key, device_class in LOCAL_CLASSES.items():
            current = self.config_entry.options.get(key) or proposal.get(key)
            marker = vol.Optional(key, description={"suggested_value": current} if current else None)
            fields[marker] = EntitySelector(
                EntitySelectorConfig(domain="sensor", device_class=device_class, exclude_entities=own)
            )
        fields[vol.Optional(CONF_POLLEN_UV, default=bool(options.get(CONF_POLLEN_UV, True)))] = BooleanSelector()
        # Which NINA district messages count; the radius is only used with "radius"
        fields[vol.Required(CONF_NINA_AREA, default=options.get(CONF_NINA_AREA, NINA_AREA_HOME))] = SelectSelector(
            SelectSelectorConfig(options=list(NINA_AREAS), translation_key=CONF_NINA_AREA, mode=SelectSelectorMode.LIST)
        )
        fields[vol.Required(CONF_NINA_RADIUS, default=options.get(CONF_NINA_RADIUS, DEFAULT_NINA_RADIUS))] = (
            NumberSelector(
                NumberSelectorConfig(
                    min=1, max=MAX_NINA_RADIUS, step=1, unit_of_measurement="km", mode=NumberSelectorMode.BOX
                )
            )
        )
        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields))
