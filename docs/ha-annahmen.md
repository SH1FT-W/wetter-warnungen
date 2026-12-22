# HA-Annahmen

<!-- Vorlage aus repo-vorlagen/vorlagen/ha-annahmen.md. Der HA-Beta-Bericht (repo-vorlagen/ha-beta-bericht.md)
     gleicht diese Liste jeden Monat mit den Neuerungen der HA-Beta ab. Nur festhalten, was bei einer Änderung
     in HA still kaputtginge. -->

Worauf sich dieses Repo bei Home Assistant verlässt. Bei jeder Änderung am Code mitpflegen.

**Getestet mit:** HA 2026.9.3 (Tests), 2026.12.0 (Tests, 03.12.2026) · **Mindestversion:** siehe `hacs.json` (2026.9.0)

## Annahmen

| Annahme | Wo im Code | Abgesichert durch |
|---|---|---|
| `ConfigEntry[...]` als Generic mit `runtime_data` | `coordinator.py` `WetterConfigEntry`, `__init__.py` | `tests/test_init.py::test_entities` |
| `async_at_started` feuert nach `homeassistant_started` auch bei spätem Laden sofort | `__init__.py` `async_setup_entry` | `tests/test_init.py::test_start_from_saved_state` |
| `Store(hass, 1, key)` mit `async_delay_save`, Schlüssel frei wählbar | `coordinator.py` beide Coordinators | `tests/test_init.py::test_start_from_saved_state` |
| `UpdateFailed(translation_domain, translation_key, translation_placeholders)` übersetzt den Fehler | `coordinator.py` `_async_update_data` | `tests/test_init.py` Ausfall-Tests |
| `CoordinatorEntity.available` folgt `last_update_success`: jedes `UpdateFailed` macht alle Entitäten des Coordinators `unavailable`. Darum geben Wetter und Radar bei einem Ausfall den letzten Stand zurück, solange er jung genug ist | `coordinator.py` `WetterCoordinator._last_answer`, `RadarCoordinator._async_update_data` | `tests/test_outage.py` |
| `WeatherEntityFeature.FORECAST_DAILY/HOURLY` + `async_forecast_*` liefern `weather.get_forecasts` | `weather.py` | `tests/test_init.py::test_forecasts` |
| Forecast-Schlüssel `uv_index` (ohne `native_`, keine Umrechnung) wird von `weather.get_forecasts` durchgereicht; `async_update_listeners(("daily",))` schickt nur die Tagesvorhersage neu an Abonnenten (Karten), ausgelöst vom Pollen/UV-Coordinator über `async_add_listener` | `weather.py` `_handle_health_update`, `model.py` `daily_forecast` | `tests/test_health.py::test_daily_forecast_uv_index` |
| `WeatherEntity.native_apparent_temperature` und Forecast-Schlüssel `native_apparent_temperature` werden in `apparent_temperature` umgerechnet | `weather.py`, `model.py` `_forecast_hour` | `tests/test_init.py::test_entities`, `::test_forecasts` |
| `CalendarEntity` leitet den Zustand aus `event` ab (an von Beginn bis Ende) und schreibt ihn zu beiden Zeiten selbst neu; `CalendarEvent` verlangt Ende nach Beginn und beide mit derselben Zeitzone | `calendar.py` | `tests/test_calendar.py::test_future_warning`, `::test_odd_times` |
| Der Auslöser `calendar` liest über `async_get_events` und sieht alle 15 Minuten voraus | README-Beispiel | `tests/test_calendar.py::test_trigger_when_a_warning_begins` |
| `BinarySensorDeviceClass.SAFETY`: An = Problem (Warnung), aus = sicher | `binary_sensor.py` | `tests/test_init.py` Warnungs-Tests |
| `async_redact_data` schwärzt genannte Schlüssel in der Diagnose | `diagnostics.py` | `tests/test_init.py::test_diagnostics_hide_location` |
| `LocationSelector` liefert `{latitude, longitude}` unter `CONF_LOCATION`; `start_reconfigure_flow` + `async_update_reload_and_abort` | `config_flow.py` | `tests/test_init.py::test_reconfigure` |
| `async_update_reload_and_abort` lädt den Eintrag mit den neuen `data` neu (neue Coordinators lesen den Ort aus `entry.data` und verwerfen gespeicherte Stände eines anderen Orts) | `coordinator.py` `async_restore` | `tests/test_init.py::test_move_drops_state_of_old_place`, `tests/test_events.py::test_move_ends_old_warnings` |
| `DataUpdateCoordinator.async_shutdown` läuft beim Entladen des Eintrags und ist fertig, bevor der neu geladene Eintrag seinen Store liest; `Store.async_save` bricht ein ausstehendes `async_delay_save` derselben Instanz ab und wartet (gleiche Sperre) hinter einem schon laufenden Schreibvorgang | `coordinator.py` `_Saving` | `tests/test_events.py::test_move_right_after_a_change_saves_new_place`, `::test_unload_waits_for_a_running_write` |
| Entity-Registry: `platform`, `config_entry_id`, `unique_id`, `disabled_by`, `async_entries_for_config_entry` | `netatmo.py` `sensors_for`, `area_info` | `tests/test_netatmo.py` |
| `DataUpdateCoordinator.async_update_listeners` läuft nach dem Setzen von `data` (auch wenn sich nichts ändert, `always_update`); Override feuert danach Ereignisse | `coordinator.py` `WarningsCoordinator.async_update_listeners` | `tests/test_events.py::test_events_after_entities` |
| `async_config_entry_first_refresh` läuft vor den Plattformen: Ereignisse der allerersten Abfrage kommen vor den Entitäten | `__init__.py` `async_setup_entry` | nicht abgesichert (betrifft nur das allererste Einrichten und den ersten Start nach einem Umzug per Neu konfigurieren) |
| `hass.bus.async_fire` mit eigenem Ereignistyp (ohne Registrierung), Daten als dict | `coordinator.py` `WarningsCoordinator` | `tests/test_events.py` |
| `Store.async_delay_save(func, 0)` schreibt praktisch sofort | `coordinator.py` `WarningsCoordinator._async_update_data` | `tests/test_events.py::test_no_repeat_after_restart` |
| `async_track_time_change(minute, second)` feuert zu jeder vollen Stunde | `__init__.py` `new_day` | `tests/test_health.py::test_fetch_only_when_due_and_shift_at_midnight` |
| `UV_INDEX` als Einheit, `SensorDeviceClass.DURATION` mit `UnitOfTime.MINUTES` und `MEASUREMENT` | `sensor.py` | `tests/test_snapshot.py` |
| `SensorDeviceClass.ENUM`: ein Zustand außerhalb von `options` ist ein Fehler (Entität wird nicht angelegt bzw. Schreiben scheitert), darum enthält `model.ALL_CONDITIONS` jeden Zustand, den `weather.py`/`coordinator.py` liefern können (auch `lightning`) | `sensor.py` *Wetterzustand* | `tests/test_init.py::test_local_dry_keeps_snow_and_hail` |
| `SensorDeviceClass.TIMESTAMP` nimmt ein `datetime` mit Zeitzone als Zustand | `sensor.py` `RadarNextRain` | `tests/test_radar.py::test_shower_ahead` |
| `_unrecorded_attributes` hält ein Attribut (`forecast`) aus dem Recorder | `sensor.py` `RadarSensor` | nicht abgesichert (ohne Wirkung wüchse nur die Datenbank) |
| Dasselbe für `warnings`: der Recorder verwirft alle Attribute eines Zustands über 16384 Byte (`MAX_STATE_ATTRS_BYTES`) | `sensor.py` `WarningsSensor` | `tests/test_sources.py::test_full_texts_not_recorded` (nur, dass das Attribut ausgenommen ist) |
| Die aiohttp-Session von HA schickt `Accept-Encoding` mit gzip (Bright Sky `/radar` mit `format=plain` verlangt es) | `api.py` `BrightSkyClient.radar` | nicht abgesichert (Fake-Session in den Tests; am 23.11.2026 gegen Bright Sky geprüft) |
| `BooleanSelector` im Optionsfluss liefert `False` (wird gespeichert, nicht weggefiltert) | `config_flow.py` `WetterOptionsFlow` | `tests/test_health.py::test_switched_off` |
| `SelectSelector(translation_key=…)` holt die Texte der Auswahl aus `selector.<key>.options` in strings.json; `NumberSelector` liefert eine Zahl (float) | `config_flow.py` `WetterOptionsFlow` (`nina_area`, `nina_radius`) | `tests/test_nina_area.py::test_options_flow_switches_and_refilters` (Texte: `tools/pruefe-uebersetzungen.py`, hassfest) |
| `EntitySelectorConfig(exclude_entities=…)` blendet die eigenen Entitäten (Registry-Plattform `wetter`) aus der Auswahl der Nachbarschaftssensoren aus; der Optionsdialog schlägt den Netatmo-Bereich nur vor, solange `pollen_uv` noch nicht in den Optionen steht (= nie gespeichert) | `config_flow.py` `WetterOptionsFlow` | `tests/test_init.py::test_options_flow`, `tests/test_netatmo.py::test_options_no_suggestion_after_clearing` |
| Entity-Registry ist beim Laden des Eintrags vollständig geladen (`async_get(entity_id).platform`): Sensoren der Plattform `wetter` in den Nachbarschafts-Optionen werden zur Laufzeit übergangen | `coordinator.py` `WetterCoordinator.__init__` | `tests/test_init.py::test_sensor_of_a_wetter_entry_is_never_a_neighbourhood_value` |
| `EntityRegistry.async_remove` für abgeschaltete Entitäten beim Laden der Plattform | `sensor.py` `async_setup_entry` | `tests/test_health.py::test_switched_off` |
| Test: `HomeAssistantSnapshotExtension` aus `pytest_homeassistant_custom_component.syrupy` maskiert Registry-IDs | `tests/test_snapshot.py` | `tests/test_snapshot.py` |
| Die Einheiten der Wetter-Entität (`native_*_unit`) stehen als Zustandsattribute; seit HA 2026.12 (Core #191533) zusätzlich als `capabilities` in der Entity-Registry, die Attribut-Schlüssel gehören dort zu `WeatherEntityCapabilityAttribute` (gleiche Werte) | `weather.py` | `tests/test_snapshot.py::test_entities[weather]` (Registry ohne `capabilities`, Zustand mit Text-Schlüsseln, auf jeder HA-Version gleich) |

## Fremde Integrationen

Integrationen, deren Entitäten oder Attribute dieses Repo liest (Domain, was genau, wo):

- `netatmo` (Kern): Optionen `weather_areas` (`lat_ne/lon_ne/lat_sw/lon_sw`, Modus) des Config-Eintrags; Sensoren
  mit `unique_id` `<Bereich>-temperature`, `-humidity`, `-rain`. Nur gelesen in `netatmo.py` (`suggest`,
  `area_info`), nie geschrieben (bis 26.11.2 schrieb ein Radius-Regler den Bereich, hacs/default#13248). Test
  `tests/test_netatmo.py::test_setup_fills_options`, `::test_netatmo_entry_never_written`.
- Beliebige `sensor`-Entitäten aus den Optionen (Temperatur, Feuchte, Regen, Druck, Wind): nur `state`,
  `last_reported` und `unit_of_measurement` (Einheit des angezeigten Zustands), keine integrationsspezifischen
  Attribute. Umgerechnet mit `homeassistant.util.unit_conversion` (`coordinator.py` `_to_native`), Test
  `tests/test_init.py::test_local_values_converted_to_native_units`.

## Prüfbefehl

```sh
LC_ALL=en_US TZ=UTC .venv/bin/python -m pytest -q -p no:logging
```
