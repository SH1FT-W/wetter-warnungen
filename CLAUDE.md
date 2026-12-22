# Wetter & Warnungen: Projektregeln

HA-Integration „Wetter & Warnungen“ (`custom_components/wetter`, Domain `wetter`, Repo SH1FT-W/wetter-warnungen,
Projektseite https://sh1ft-w.github.io/wetter-warnungen/). Ersetzt `dwd_weather` (15 s Start, MOSMIX-S-Riesendatei)
und NINA. **Domain und Ordner bleiben `wetter`** (bestehende Installationen); nur der Anzeigename heißt so.

- Repo ist **öffentlich**: nichts Persönliches ins Repo (keine Namen, echten Koordinaten, Gemeinden, Warnzellen,
  Stationen, Entity-IDs aus echten Installationen, Heimnetz-Details, lokalen Pfade). Testdaten bleiben fiktiv
  (Musterstadt, Teststation).
- **Alles auf Deutsch** (nur für Deutschland): README, Projektseite, Titelbild, CHANGELOG, Commit-Texte.
  GitHub-Release-Notizen englisch (globale Regel). Keine Gedankenstriche als Satzzeichen in GitHub-Texten.
- Lokal committen ok, Push und Releases nur nach Rückfrage.
- Echte Installationen (Prod) nur auf ausdrücklichen Wunsch des Besitzers anfassen, nie selbst hineinkopieren.
- Datenquellen und Lizenzen in `NOTICE` (DWD-Daten CC BY 4.0 mit Quellenvermerk „Deutscher Wetterdienst“, über
  Bright Sky; Warn-Schnittstelle des BBK). Die Attribution der Entitäten bleibt.

**Versionen** über `tools/next-version` (globale Regeln). Commit-Text `<version>: <was>`. HA/HACS vergleichen per
AwesomeVersion: `26.10.x` gilt als neuer als das alte `1.3.4`. Jede Änderung in `CHANGELOG.md` unter
`## Unreleased` eintragen (Überschrift englisch, Einträge deutsch), beim Release in die Versionsüberschrift.

## Aufbau
- `api.py` Bright-Sky-Client ohne HA, `model.py` reine Auswertung (aktuell, stündlich/täglich, „Regen in“),
  `coordinator.py` Wetter + `WarningsCoordinator` + `RadarCoordinator` + `HealthCoordinator`, `warnings.py` (DWD + NINA) und
  `health.py` (Pollen/UV von opendata.dwd.de) rein, `netatmo.py` Nachbarschaftswerte. Kein Radius-Regler mehr (Frenck, hacs/default#13248).

## Warum es so ist (steht nicht im Code)
- Start ohne Warten: Stand aus dem Store, erste Abfrage erst nach `homeassistant_started`; Pollen/UV nie blockierend.
- Netatmo-Bereich: nur Temperatur/Feuchte/Regen sinnvoll (Druck nicht auf Meereshöhe, Wind zu geschützt).
- Warnungen: DWD Gemeinde-genau aus Bright Sky, darum NINA-DWD-Meldungen übersprungen. NINA-Kreis-Meldungen nur, wenn
  ihr Warngebiet die Heimkoordinaten trifft (Option `nina_area`: `home` Standard, `radius` mit `nina_radius` km, `district`;
  Entscheidungen im Store mit `nina_filter`, bei anderer Einstellung verworfen). Fällt eine Quelle aus, bleiben ihre letzten Warnungen (keine falsche
  Entwarnung), Warn-Entitäten bleiben immer verfügbar.
- Bright Sky weg (#2, 13./14.12.2026 neun Stunden 500/502): die Koordinatoren geben den letzten Stand zurück statt
  `UpdateFailed` (sonst alle Entitäten `unavailable`): Wetter bis `WEATHER_MAX_AGE` (24 h), Messung nur
  `MEASUREMENT_MAX_AGE` (1 h, dann `current` = None → Vorhersagestunde), Radar `RADAR_MAX_AGE` (30 Min.). `fetched`
  bleibt die Zeit der letzten Antwort. Eine Log-Warnung je Ausfall.
- *Warnquelle gestört* erst nach 10 Min. ohne Antwort (`WARNING_SOURCE_DOWN`), Stand unter `down` im Store. Der
  Warn-Koordinator wirft kein `UpdateFailed`: wiederholte Fehler meldet HA den Entitäten nicht, `down` ginge nie an.
- Künftige Warnungen sind sofort „an“ (entschieden 22.12.2026); ob eine gerade gilt, zeigt der Kalender `warning_times`.
- `binary_sensor.<gerät>_warnung_1..5` mit denselben Attributen wie die NINA-Integration (Casora/Automationen).
- Ereignisse `wetter_warning_new`/`wetter_warning_ended` je Warnungs-ID genau einmal, auch über Neustarts.
- Bright-Sky-Zeitstempel = Ende der Stunde; `solar` kWh/m² der Stunde → ×1000 = W/m².
- „Regen in“ = 0 nur bei gemessenem Regen der letzten Stunde (Nachbarschaft/Station), nie aus der Vorhersage.
- Regenradar (Issue #1): Bright Sky `/radar` mit `distance=0&format=plain&date=<jetzt − 5 Min.>` → 25 Schritte à
  5 Min. (laufender Schritt + 2 Std. Vorhersage), Wert in 0,01 mm je 5 Min. (×0,12 = mm/h). Ohne `date` beginnt die
  Antwort eine Stunde früher und reicht nur eine Stunde voraus. `plain` verlangt gzip/br (aiohttp schickt das von
  selbst, curl nur mit `--compressed`); Ort außerhalb des Radarbilds = 404. Nicht gespeichert, hält den Start nie auf.
  „Regen in“ und „Regen in der nächsten Stunde“ bleiben bewusst bei Stundenvorhersage + Messung.
- Nie in Config-Einträge anderer Integrationen schreiben (früher Regler „Nachbarschaft Radius“ in die
  Netatmo-Optionen, von Frenck abgelehnt); die Bereichsgröße stellt man im Optionsdialog von Netatmo ein.

## Prüfen
- Eigenes venv im Repo (`.venv`, in .gitignore), anlegen CI-gleich: `uv venv --python 3.14 && uv pip install -r requirements_test.txt pytest-cov`
- `LC_ALL=en_US TZ=UTC .venv/bin/python -m pytest -q -p no:logging --cov=custom_components` (100 %; HA 2026.9.3)
- `uvx ruff@0.16.9 check . && uvx ruff@0.16.9 format --check .` (Version wie in pruefung.yml),
  `uvx mypy@2.3.1 --python-executable .venv/bin/python`
- Snapshot aller Entitäten `tests/test_snapshot.py` (Stand `tests/snapshots/`): gewollte Änderungen mit
  `--snapshot-update` übernehmen und den Unterschied ansehen.
- `python tools/pruefe-uebersetzungen.py` (strings.json = translations/*.json), hassfest per Docker
- GitHub Actions: `.github/workflows/pruefung.yml` (Vorlage repo-vorlagen/vorlagen/ci-ha-integration.yml, COV_MIN 98)
  bei Push/PR und montags gegen die neueste HA; `.github/workflows/hacs.yml` (HACS-Prüfung, läuft nur im
  öffentlichen Repo).
- README-Bilder aus `docs/readme-images.json` mit `theme/v2/readme-images/render.mjs <repo>` aus sh1ft-w.github.io:
  Titel-Banner `docs/images/readme-title-{light,dark}.webp` (2560 × 880) plus `readme-title-social.png` (1280 × 640) für die
  GitHub-Vorschau, aus `title.name`, `title.line` und drei `title.lanes`. README- und Seitenaufbau nach
  `repo-vorlagen/readme-muster.md` (Design v2: Hero mit den drei Bahnen, kein Titelbild im Hero). Die Projektseite `docs/index.html` ist nur deutsch, die Versionszeile liest die manifest.json; ihr fester Text
  (`hl-version`, Fallback ohne JavaScript/Netz) wird im Release-Commit mit der manifest.json gesetzt (`tests/test_docs.py` prüft es).
