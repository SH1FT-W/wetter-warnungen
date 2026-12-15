"""Bright Sky down (issue #2): the stored forecast goes on, the radar bridges short gaps."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack
from datetime import timedelta
from typing import Any
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.wetter import model
from custom_components.wetter.const import API_URL

from .conftest import load, radar_answer, set_radar

WEATHER = "weather.wetter"
TEMPERATURE = "sensor.wetter_temperatur"
RADAR = "sensor.wetter_regenradar"
WITHIN = "binary_sensor.wetter_regen_in_{}_minuten"
CURRENT = load("current.json")["weather"]
HOURLY = load("weather.json")["weather"]
PATHS = ("/current_weather", "/weather")


def _answer(mock: AiohttpClientMocker, **answer: Any) -> None:
    """Replace the answers for measurement and forecast: `status=` for an outage, nothing for the real ones."""
    mock._mocks[:] = [m for m in mock._mocks if str(m._url).split("?")[0] not in {f"{API_URL}{p}" for p in PATHS}]
    for path, fixture in zip(PATHS, ("current.json", "weather.json"), strict=True):
        mock.get(f"{API_URL}{path}", **(answer or {"json": load(fixture)}))


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED


async def _tick(hass: HomeAssistant, freezer: Any, **delta: int) -> None:
    freezer.tick(timedelta(**delta))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


def _forecast_temperature() -> str:
    hour = model.hour_at(HOURLY, dt_util.utcnow())
    assert hour is not None
    return str(hour["temperature"])


@pytest.fixture
def stack() -> Iterator[ExitStack]:
    with ExitStack() as stack:
        yield stack


async def test_weather_goes_on_while_bright_sky_is_down(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry, freezer: Any, stack: ExitStack
) -> None:
    """A night without Bright Sky (502 for hours): the entities follow the stored forecast instead of vanishing."""
    await _setup(hass, entry)
    assert hass.states.get(TEMPERATURE).state == str(CURRENT["temperature"])
    log = stack.enter_context(patch("custom_components.wetter.coordinator._LOGGER"))

    _answer(brightsky, status=502)
    await _tick(hass, freezer, minutes=11)
    assert hass.states.get(WEATHER).state == "cloudy", "first failed request: nothing changes"
    assert hass.states.get(TEMPERATURE).state == str(CURRENT["temperature"]), "the measurement is still fresh"
    assert log.warning.call_count == 1 and "Bright Sky nicht erreichbar" in log.warning.call_args.args[0]

    # nine hours later: the measurement is long outdated, the forecast of the running hour takes its place
    await _tick(hass, freezer, hours=9)
    assert hass.states.get(WEATHER).state != "unavailable"
    assert hass.states.get(TEMPERATURE).state == _forecast_temperature()
    assert hass.states.get(TEMPERATURE).state != str(CURRENT["temperature"])
    assert entry.runtime_data.weather.data["current"] is None
    assert entry.runtime_data.weather.data["fetched"] == "2026-10-15T09:40:00+00:00", "time of the last answer"
    assert log.warning.call_count == 1, "one line per outage, not one per request"

    _answer(brightsky)
    await _tick(hass, freezer, minutes=10)
    assert entry.runtime_data.weather.data["current"] == CURRENT
    log.info.assert_called_once_with("Bright Sky antwortet wieder")


async def test_reload_during_an_outage_keeps_the_weather(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry, freezer: Any
) -> None:
    """Reloading the integration while Bright Sky is down starts from the stored state and stays there."""
    await _setup(hass, entry)
    _answer(brightsky, status=500)
    await _tick(hass, freezer, minutes=30)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    await _setup(hass, entry)
    assert hass.states.get(WEATHER).state == "cloudy"
    assert hass.states.get(TEMPERATURE).state == str(CURRENT["temperature"])


async def test_forecast_too_old_is_not_shown(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry, freezer: Any
) -> None:
    """After a day without an answer the forecast is no longer shown as the weather."""
    await _setup(hass, entry)
    _answer(brightsky, status=502)
    await _tick(hass, freezer, hours=23)
    assert hass.states.get(WEATHER).state != "unavailable"
    await _tick(hass, freezer, hours=2)
    assert hass.states.get(WEATHER).state == "unavailable"
    assert hass.states.get(TEMPERATURE).state == "unavailable"

    _answer(brightsky)
    await _tick(hass, freezer, minutes=10)
    assert hass.states.get(WEATHER).state != "unavailable"


async def test_radar_bridges_a_short_gap(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry, freezer: Any, stack: ExitStack
) -> None:
    """One or two failed requests keep the last radar picture (it reaches two hours ahead); a long gap does not."""
    # dry until 10:00, then rain
    set_radar(brightsky, [0, 0, 0, 0, 0, 5, 20, 10, 1, *[0] * 16])
    await _setup(hass, entry)
    assert hass.states.get(RADAR).state == "0.0"
    log = stack.enter_context(patch("custom_components.wetter.coordinator._LOGGER"))

    set_radar(brightsky, status=502)
    await _tick(hass, freezer, minutes=20)
    assert hass.states.get(RADAR).state == "0.6", "10:00 from the last picture"
    assert hass.states.get(WITHIN.format(15)).state == "on"
    assert log.warning.call_count == 1 and "Regenradar nicht erreichbar" in log.warning.call_args.args[0]

    await _tick(hass, freezer, minutes=15)
    assert hass.states.get(RADAR).state == "unavailable"
    assert hass.states.get(WITHIN.format(15)).state == "unavailable"
    assert hass.states.get(WEATHER).state != "unavailable"

    set_radar(brightsky, json=radar_answer([0] * 25, "2026-10-15T10:15:00+00:00"))
    await _tick(hass, freezer, minutes=5)
    assert hass.states.get(RADAR).state != "unavailable"
    log.info.assert_called_once_with("Regenradar antwortet wieder")
