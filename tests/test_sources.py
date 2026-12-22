"""Warning sources: a strange answer or an outage is never an all-clear and gets noticed."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.wetter.const import API_URL, NINA_URL
from custom_components.wetter.sensor import WarningsSensor

from .conftest import ALERT, ARS, MOWAS_ID, WARN_CELL, load
from .test_events import _alerts, _setup, _tick

WARNINGS = "sensor.wetter_warnungen"
DOWN = "binary_sensor.wetter_warnquelle_gestort"
NEW_ALERT = {**ALERT, "alert_id": "2.49.0.0.276.0.DWD.PVW.NEU", "severity": "extreme", "headline_de": "ORKAN"}


@pytest.mark.parametrize("answer", [{}, {"alerts": None}, {"alerts": {"detail": "maintenance"}}])
async def test_answer_without_list_is_an_outage(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry, freezer: Any, answer: dict[str, Any]
) -> None:
    """Status 200 but no list of alerts: the last DWD warnings stay."""
    await _setup(hass, entry)
    _alerts(brightsky, [])
    brightsky._mocks[:] = [m for m in brightsky._mocks if not str(m._url).startswith(f"{API_URL}/alerts")]
    brightsky.get(f"{API_URL}/alerts", json=answer)
    await _tick(hass, freezer)
    state = hass.states.get(WARNINGS)
    assert state.state == "3", "no false all-clear"
    assert state.attributes["stale"] == ["DWD"]


async def test_broken_nina_message_does_not_stop_dwd(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry, freezer: Any
) -> None:
    """One NINA message in an unknown shape: a new DWD warning still arrives, the other NINA message too."""
    await _setup(hass, entry)
    brightsky.clear_requests()
    brightsky.get(
        f"{API_URL}/alerts",
        json={"alerts": [NEW_ALERT], "location": {"name": "Gemeinde Musterstadt", "warn_cell_id": WARN_CELL}},
    )
    odd = {"id": "kat.odd", "payload": {"version": 1, "data": ["?"]}}
    brightsky.get(f"{NINA_URL}/dashboard/{ARS}.json", json=[odd, *load("nina_dashboard.json")])
    brightsky.get(f"{NINA_URL}/warnings/kat.odd.json", json={"info": ["?"]})
    brightsky.get(f"{NINA_URL}/warnings/kat.odd.geojson", json={"type": "Polygon", "coordinates": [[["?", None]]]})
    brightsky.get(f"{NINA_URL}/warnings/{MOWAS_ID}.json", json=load("nina_warning.json"))
    brightsky.get(f"{NINA_URL}/warnings/{MOWAS_ID}.geojson", json=load("nina_warning.geojson"))
    await _tick(hass, freezer)
    state = hass.states.get(WARNINGS)
    ids = [w["id"] for w in state.attributes["warnings"]]
    assert ids[0] == NEW_ALERT["alert_id"] and MOWAS_ID in ids
    assert state.attributes["stale"] == []


async def test_nina_failure_of_any_kind_does_not_stop_dwd(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry, freezer: Any
) -> None:
    await _setup(hass, entry)
    _alerts(brightsky, [NEW_ALERT])
    with patch("custom_components.wetter.coordinator.warnings.nina_items", side_effect=RuntimeError):
        await _tick(hass, freezer)
    state = hass.states.get(WARNINGS)
    assert {w["id"] for w in state.attributes["warnings"]} == {NEW_ALERT["alert_id"], MOWAS_ID}
    assert state.attributes["stale"] == ["NINA"]


async def test_source_down_is_reported(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry, freezer: Any
) -> None:
    """On after 10 minutes without an answer, across a reload, off with the next answer; one log line each."""
    with patch("custom_components.wetter.coordinator._LOGGER") as log:
        await _outage(hass, brightsky, entry, freezer)
    warned = [c.args for c in log.warning.call_args_list if "Warnquelle" in c.args[0]]
    assert warned == [("Warnquelle %s antwortet nicht, neue Warnungen können fehlen", "DWD")]
    assert [c.args[1] for c in log.info.call_args_list if "Warnquelle" in c.args[0]] == ["DWD"]


async def _outage(hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry, freezer: Any) -> None:
    await _setup(hass, entry)
    assert hass.states.get(DOWN).state == "off"
    brightsky.clear_requests()
    brightsky.get(f"{API_URL}/alerts", status=502)
    brightsky.get(f"{NINA_URL}/dashboard/{ARS}.json", json=[])
    await _tick(hass, freezer)
    assert hass.states.get(DOWN).state == "off", "a short gap is common"
    await _tick(hass, freezer, 10)
    state = hass.states.get(DOWN)
    assert state.state == "on" and state.attributes["sources"] == ["DWD"]
    since = state.attributes["since"]
    assert since.startswith("2026-10-15T09:43")

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(DOWN).attributes["since"] == since, "the outage goes on across a reload"

    _alerts(brightsky, [ALERT])
    await _tick(hass, freezer)
    state = hass.states.get(DOWN)
    assert state.state == "off" and state.attributes["sources"] == [] and state.attributes["since"] is None


def test_full_texts_not_recorded() -> None:
    """Long texts of several warnings exceed the 16 KB limit of the recorder, then all attributes would be lost."""
    assert "warnings" in WarningsSensor._unrecorded_attributes
