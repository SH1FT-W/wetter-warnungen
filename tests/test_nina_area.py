"""Option "NINA messages of the district": home only (default), within a radius, or the whole district (issue #1)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.wetter import warnings
from custom_components.wetter.const import (
    API_URL,
    CONF_NINA_AREA,
    CONF_NINA_RADIUS,
    CONF_POLLEN_UV,
    NINA_AREA_DISTRICT,
    NINA_AREA_HOME,
    NINA_AREA_RADIUS,
    NINA_URL,
)

from .conftest import ARS, FAR_AWAY, LAT, LON, MOWAS_ID, WARN_CELL, load

COUNT = "sensor.wetter_warnungen"


def _area(lat_s: float, lat_n: float, lon_w: float, lon_e: float) -> dict[str, Any]:
    ring = [[lon_w, lat_s], [lon_e, lat_s], [lon_e, lat_n], [lon_w, lat_n], [lon_w, lat_s]]
    return {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]}, "properties": {}}


# Warning area starting 0.05° (about 5.6 km) north of the home
NEARBY = _area(LAT + 0.05, LAT + 0.08, LON - 0.1, LON + 0.1)


def _answers(mock: AiohttpClientMocker, **geometry: Any) -> None:
    mock.clear_requests()
    mock.get(f"{API_URL}/current_weather", json=load("current.json"))
    mock.get(f"{API_URL}/weather", json=load("weather.json"))
    mock.get(f"{API_URL}/alerts", json={"alerts": [], "location": {"warn_cell_id": WARN_CELL}})
    mock.get(f"{NINA_URL}/dashboard/{ARS}.json", json=load("nina_dashboard.json"))
    mock.get(f"{NINA_URL}/warnings/{MOWAS_ID}.json", json=load("nina_warning.json"))
    mock.get(f"{NINA_URL}/warnings/{MOWAS_ID}.geojson", **geometry)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED


def test_covers_with_radius() -> None:
    assert warnings.covers(NEARBY, LAT, LON) is False, "default: about 5.6 km away does not count"
    assert warnings.covers(NEARBY, LAT, LON, 10) is True
    assert warnings.covers(NEARBY, LAT, LON, 5) is False
    assert warnings.covers(NEARBY, LAT, LON, 6) is True
    # a radius below the default margin keeps the default margin
    assert warnings.tolerance(0.1) == warnings.tolerance(None)
    # east-west distances are squeezed by cos(latitude): 0.1° of longitude is about 6.8 km at 52.5° N
    east = _area(LAT - 0.1, LAT + 0.1, LON + 0.1, LON + 0.2)
    assert warnings.covers(east, LAT, LON, 6) is False
    assert warnings.covers(east, LAT, LON, 7) is True


def test_hole_with_radius() -> None:
    outer = [[13.0, 52.0], [14.0, 52.0], [14.0, 53.0], [13.0, 53.0], [13.0, 52.0]]
    hole = [[13.3, 52.3], [13.7, 52.3], [13.7, 52.7], [13.3, 52.7], [13.3, 52.3]]
    geo = {"type": "Polygon", "coordinates": [outer, hole]}
    # home in the hole, 0.05° (about 5.6 km) from its northern edge
    assert warnings.covers(geo, 52.65, 13.5) is False, "default: the hole is spared"
    assert warnings.covers(geo, 52.65, 13.5, 3) is False
    assert warnings.covers(geo, 52.65, 13.5, 10) is True, "area within the radius around the hole"


async def test_default_is_home_only(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """Entries without the option behave as before: an area 5.6 km away does not count."""
    _answers(brightsky, json=NEARBY)
    await _setup(hass, entry)
    assert hass.states.get(COUNT).state == "0"


async def test_radius(hass: HomeAssistant, brightsky: AiohttpClientMocker) -> None:
    entry = MockConfigEntry(
        domain="wetter",
        title="Wetter",
        data={"latitude": LAT, "longitude": LON},
        options={CONF_NINA_AREA: NINA_AREA_RADIUS, CONF_NINA_RADIUS: 10.0},
    )
    entry.add_to_hass(hass)
    _answers(brightsky, json=NEARBY)
    await _setup(hass, entry)
    assert hass.states.get(COUNT).state == "1", "area within 10 km"
    assert hass.states.get("binary_sensor.wetter_warnung_1").attributes["provider"] == "MOWAS"


async def test_radius_far_away_still_filtered(hass: HomeAssistant, brightsky: AiohttpClientMocker) -> None:
    entry = MockConfigEntry(
        domain="wetter",
        title="Wetter",
        data={"latitude": LAT, "longitude": LON},
        options={CONF_NINA_AREA: NINA_AREA_RADIUS, CONF_NINA_RADIUS: 10.0},
    )
    entry.add_to_hass(hass)
    _answers(brightsky, json=FAR_AWAY)
    await _setup(hass, entry)
    assert hass.states.get(COUNT).state == "0"


async def test_whole_district(hass: HomeAssistant, brightsky: AiohttpClientMocker) -> None:
    """Every message of the district counts; its area is not even downloaded."""
    entry = MockConfigEntry(
        domain="wetter",
        title="Wetter",
        data={"latitude": LAT, "longitude": LON},
        options={CONF_NINA_AREA: NINA_AREA_DISTRICT},
    )
    entry.add_to_hass(hass)
    _answers(brightsky, json=FAR_AWAY)
    await _setup(hass, entry)
    assert hass.states.get(COUNT).state == "1"
    assert not any(str(url).endswith(".geojson") for _method, url, *_ in brightsky.mock_calls)


async def test_options_flow_switches_and_refilters(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """Changing the option reloads the entry and filters the messages anew."""
    _answers(brightsky, json=NEARBY)
    await _setup(hass, entry)
    assert hass.states.get(COUNT).state == "0"

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_NINA_AREA: NINA_AREA_RADIUS, CONF_NINA_RADIUS: 10}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_POLLEN_UV: True, CONF_NINA_AREA: NINA_AREA_RADIUS, CONF_NINA_RADIUS: 10}
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(COUNT).state == "1", "after the reload the radius counts"

    # back to home only: the message drops out again
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {CONF_NINA_AREA: NINA_AREA_HOME})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(COUNT).state == "0"


async def test_stored_decision_of_other_option_dropped(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, freezer: Any
) -> None:
    """A decision made under another option no longer applies after the switch (area not loadable then)."""
    entry = MockConfigEntry(
        domain="wetter",
        title="Wetter",
        data={"latitude": LAT, "longitude": LON},
        options={CONF_NINA_AREA: NINA_AREA_RADIUS, CONF_NINA_RADIUS: 10.0},
    )
    entry.add_to_hass(hass)
    _answers(brightsky, json=NEARBY)
    await _setup(hass, entry)
    assert hass.states.get(COUNT).state == "1"
    assert await hass.config_entries.async_unload(entry.entry_id)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=10))
    await hass.async_block_till_done()

    # switched to home only while the area cannot be loaded: the stored "hits" of the radius is not used
    hass.config_entries.async_update_entry(entry, options={CONF_NINA_AREA: NINA_AREA_HOME})
    _answers(brightsky, status=500)
    await _setup(hass, entry)
    assert MOWAS_ID not in entry.runtime_data.warnings._hits
    assert hass.states.get(COUNT).state == "0", "decision of the radius dropped, waiting for the area"
    _answers(brightsky, json=NEARBY)
    freezer.tick(timedelta(minutes=3))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(COUNT).state == "0"
