"""Calendar "Warnzeiten": on only while a warning is in force, with beginning and end; open end, trigger."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.wetter.const import API_URL, NINA_URL

from .conftest import ALERT, ARS, MINOR, WARN_CELL

CALENDAR = "calendar.wetter_warnzeiten"
SLOT = "binary_sensor.wetter_warnung_1"


def _alerts(mock: AiohttpClientMocker, *alerts: dict[str, Any]) -> None:
    urls = (f"{API_URL}/alerts", f"{NINA_URL}/dashboard/{ARS}.json")
    mock._mocks[:] = [m for m in mock._mocks if str(m._url) not in urls]
    mock.get(urls[0], json={"alerts": list(alerts), "location": {"name": "Musterstadt", "warn_cell_id": WARN_CELL}})
    mock.get(urls[1], json=[])


async def _at(hass: HomeAssistant, freezer: Any, when: str) -> None:
    freezer.move_to(dt_util.parse_datetime(when))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_future_warning(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry, freezer: Any
) -> None:
    """The slot is on at once, the calendar from the beginning (12:00) to the end (20:00) of the warning."""
    _alerts(brightsky, ALERT)
    await _setup(hass, entry)
    assert hass.states.get(SLOT).state == "on"
    state = hass.states.get(CALENDAR)
    assert state.state == "off"
    assert state.attributes["message"] == "Amtliche WARNUNG vor STURMBÖEN"
    assert state.attributes["start_time"] == "2026-10-15 12:00:00"
    assert state.attributes["end_time"] == "2026-10-15 20:00:00"
    await _at(hass, freezer, "2026-10-15T12:00:01+02:00")
    assert hass.states.get(CALENDAR).state == "on"
    await _at(hass, freezer, "2026-10-15T20:00:01+02:00")
    assert hass.states.get(CALENDAR).state == "off"
    assert "message" not in hass.states.get(CALENDAR).attributes


async def test_worst_in_force_comes_first(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry, freezer: Any
) -> None:
    """A minor warning in force goes before a worse one that has not begun; then the worse one takes over."""
    _alerts(brightsky, {**MINOR, "onset": "2026-10-15T08:00:00+02:00"}, ALERT)
    await _setup(hass, entry)
    state = hass.states.get(CALENDAR)
    assert (state.state, state.attributes["message"]) == ("on", "Amtliche WARNUNG vor WINDBÖEN")
    await _at(hass, freezer, "2026-10-15T12:02:00+02:00")
    state = hass.states.get(CALENDAR)
    assert (state.state, state.attributes["message"]) == ("on", "Amtliche WARNUNG vor STURMBÖEN")

    events = await hass.services.async_call(
        "calendar", "get_events",
        {"entity_id": CALENDAR, "start_date_time": "2026-10-15 19:00:00", "end_date_time": "2026-10-16 00:00:00"},
        blocking=True, return_response=True,
    )  # fmt: skip
    assert [e["summary"][-9:] for e in events[CALENDAR]["events"]] == [" WINDBÖEN", "STURMBÖEN"]
    events = await hass.services.async_call(
        "calendar", "get_events",
        {"entity_id": CALENDAR, "start_date_time": "2026-10-15 20:00:00", "end_date_time": "2026-10-16 00:00:00"},
        blocking=True, return_response=True,
    )  # fmt: skip
    assert events[CALENDAR]["events"] == []


async def test_odd_times(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry, freezer: Any
) -> None:
    """Without an end it stays on and quiet for the day; without any time it is no event; the end before the start."""
    _alerts(
        brightsky,
        {**ALERT, "onset": None, "effective": "2026-10-13T08:00:00+02:00", "expires": None},
        {**ALERT, "alert_id": "x", "onset": None, "expires": None},
        {**ALERT, "alert_id": "y", "onset": "2026-10-16T12:00:00+02:00", "expires": "2026-10-16T10:00:00+02:00"},
    )
    await _setup(hass, entry)
    state = hass.states.get(CALENDAR)
    assert state.state == "on"
    assert state.attributes["start_time"] == "2026-10-13 08:00:00"
    assert state.attributes["end_time"] == "2026-10-17 00:00:00"
    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(CALENDAR).last_updated == state.last_updated
    await _at(hass, freezer, "2026-10-16T00:01:00+02:00")
    assert hass.states.get(CALENDAR).attributes["end_time"] == "2026-10-18 00:00:00"


async def test_trigger_when_a_warning_begins(
    hass: HomeAssistant, brightsky: AiohttpClientMocker, entry: MockConfigEntry, freezer: Any
) -> None:
    """README example: something happens when the warning begins, not when it is issued."""
    _alerts(brightsky, ALERT)
    await _setup(hass, entry)
    calls = []
    hass.services.async_register("test", "do", lambda call: calls.append(dict(call.data)))
    assert await async_setup_component(
        hass, "automation",
        {"automation": {
            "triggers": [{"trigger": "calendar", "entity_id": CALENDAR, "event": "start"}],
            "actions": [{"action": "test.do", "data": {"text": "{{ trigger.calendar_event.summary }}"}}],
        }},
    )  # fmt: skip
    await hass.async_block_till_done()
    assert not calls
    # The trigger looks ahead every 15 minutes
    await _at(hass, freezer, "2026-10-15T11:50:00+02:00")
    await _at(hass, freezer, "2026-10-15T12:00:01+02:00")
    assert calls == [{"text": "Amtliche WARNUNG vor STURMBÖEN"}]
    await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)
