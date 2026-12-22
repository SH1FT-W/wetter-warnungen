"""Calendar with the valid warnings: when each one begins and ends.

A warning slot is "on" as soon as the warning is issued, also when it begins hours later. The calendar is on only
while a warning is in force, shows the times in Home Assistant's own dialog, and its `calendar` trigger starts an
automation at the beginning or end of a warning.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import model
from .coordinator import WarningsCoordinator, WetterConfigEntry
from .entity import WarningEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: WetterConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([WarningCalendar(entry.runtime_data.warnings)])


def _event(warning: dict[str, Any]) -> CalendarEvent | None:
    """Warning as an event; None without any usable time."""
    # Without a beginning it is in force since it was sent
    start = model.parse_time(warning.get("start")) or model.parse_time(warning.get("sent"))
    if start is None:
        return None
    end = model.parse_time(warning.get("expires"))
    if end is None:
        # Open end: until the end of tomorrow, moving on while the warning is valid (still for a whole day, so the
        # state is not written anew with every update)
        end = max(dt_util.start_of_local_day(), dt_util.start_of_local_day(start)) + timedelta(days=2)
    return CalendarEvent(
        start=dt_util.as_local(start),
        end=dt_util.as_local(max(end, start + timedelta(minutes=1))),
        summary=str(warning.get("headline") or warning.get("event") or warning.get("provider") or "?"),
        description="\n\n".join(t for t in (warning.get("description"), warning.get("recommended_actions")) if t)
        or None,
        location=warning.get("affected_areas"),
        uid=warning.get("id"),
    )


class WarningCalendar(WarningEntity, CalendarEntity):
    """On while a warning is in force; else the next one."""

    _attr_translation_key = "warning_times"

    def __init__(self, coordinator: WarningsCoordinator) -> None:
        super().__init__(coordinator, "warning_times")

    def _events(self) -> list[CalendarEvent]:
        """All valid warnings with a time, worst first."""
        return [event for w in self.coordinator.warnings if (event := _event(w))]

    @property
    def event(self) -> CalendarEvent | None:
        """The worst warning in force, else the one that begins next."""
        now = dt_util.now()
        events = self._events()
        current = next((e for e in events if e.start_datetime_local <= now < e.end_datetime_local), None)
        return current or min(
            (e for e in events if e.start_datetime_local > now), key=lambda e: e.start_datetime_local, default=None
        )

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        found = [e for e in self._events() if e.end_datetime_local > start_date and e.start_datetime_local < end_date]
        return sorted(found, key=lambda e: e.start_datetime_local)
