# Changelog

## Unreleased

## 26.12.7 (22.12.2026)

- **Neu: Kalender *Warnzeiten*.** Jede gültige Warnung steht mit Beginn und Ende im Kalender (`calendar.wetter_warnzeiten`). *Warnung 1* bis *5* gehen weiterhin an, sobald eine Warnung herauskommt, auch wenn sie erst in der Nacht beginnt; der Kalender ist nur an, solange eine Warnung wirklich gilt. Der Auslöser *Kalender* startet damit eine Automation zum Beginn oder Ende einer Warnung.
- **Einrichten und Ort ändern:** Der Dialog unterscheidet jetzt, ob es für den Ort keine Vorhersage gibt oder ob der Wetterdienst gerade nicht antwortet. Nach einem Fehler bleiben Name und Ort stehen. Liegt der Ort außerhalb Deutschlands, sagt der Dialog vorher, dass dort nie Warnungen kommen.
- README: Die Nachricht je Warnung nennt Beginn und Ende, dazu eine Karte mit allen Warnungen und ein Beispiel für den Beginn einer Warnung.

## 26.12.6 (22.12.2026)

- **Neu: *Warnquelle gestört*.** Der Diagnose-Sensor geht an, wenn DWD oder NINA seit 10 Minuten nicht antwortet, denn dann können neue Warnungen fehlen. Attribute `sources` (welche) und `since` (seit wann, auch über einen Neustart). Bisher stand ein Ausfall nur im Attribut `stale`. Im Protokoll steht je Quelle eine Warnung und eine Zeile, wenn sie wieder antwortet. README: Beispiel für eine Nachricht.
- **Fix falsche Entwarnung:** Antwortete Bright Sky zwar, aber ohne Warnliste (etwa bei Wartung), galt das als „keine Warnungen“. Jetzt zählt es als Ausfall, die letzten Warnungen bleiben stehen.
- **Fix eine unlesbare NINA-Meldung hielt alles auf:** Kam eine einzige Meldung in unerwarteter Form, blieb die ganze Warnliste stehen, auch neue DWD-Warnungen fehlten. Jetzt erscheint sie mit dem, was lesbar ist, und Fehler bei NINA halten die DWD-Warnungen nie mehr auf.
- **Warntexte lesbar:** Zeichen wie `&quot;`, die in NINA-Meldungen stehen, erscheinen als Anführungszeichen, und ein Text wie „Pegel <300 cm, später >400 cm“ verliert keine Wörter mehr. Links ohne `https://` („www. …“) landen jetzt in `more_info_url`, statt zu fehlen.
- **Ereignisse:** `wetter_warning_new` und `wetter_warning_ended` tragen zusätzlich `place` (Name des Eintrags, für mehrere Orte) und `active` (wie viele Warnungen dort jetzt gelten). Mit `active == 0` kommt eine Entwarnung erst, wenn wirklich keine Warnung mehr gilt, auch wenn der DWD eine Warnung unter neuer Kennung fortführt. README: Beispiel.
- **Datenbank:** Die Liste `warnings` des Sensors *Warnungen* wird nicht mehr aufgezeichnet. Mehrere lange Warntexte überschritten die 16 KB, die der Recorder annimmt, dann fehlten alle Attribute im Verlauf. Anzeige und Automationen ändern sich nicht, der Verlauf der einzelnen Warnungen steht bei *Warnung 1* bis *5*.
- **Diagnose** schwärzt jetzt auch `affected_areas` der Warnungen (bei DWD die Gemeinde).
- Einrichten: Ein Name nur aus Leerzeichen wird zu „Wetter“ (vorher ein Gerät ohne Namen).

## 26.12.5 (20.12.2026)

- **UV-Index in der Tagesvorhersage:** Die tägliche Vorhersage der Wetter-Entität (`weather.get_forecasts`, Wetterkarten) trägt für heute, morgen und übermorgen den UV-Index des DWD (`uv_index`), vom selben Ort wie der Sensor *UV-Index* (nächster der 38 DWD-Orte ohne Bergstationen, höchstens 200 km entfernt). Gibt es für einen Tag keinen Wert, etwa ab dem vierten Tag, ohne UV-Ort in der Nähe oder bei abgeschaltetem Pollenflug und UV-Index, fehlt das Feld, statt einen falschen Wert zu zeigen. Um Mitternacht rückt der Wert mit den Sensoren auf den nächsten Tag, Karten bekommen ihn dann sofort. Einen aktuellen UV-Wert zeigt die Wetter-Entität weiterhin nicht, der DWD sagt nur Tageswerte voraus.
- Optionen: Der Text zu *Pollenflug und UV-Index* sagt jetzt, dass Aus auch den UV-Index der Tagesvorhersage entfernt. README: Beispiel-Ansage mit UV-Index.

## 26.12.4 (20.12.2026)

- **Nachbarschaftswerte ohne Rückkopplung:** Ein Sensor von Wetter & Warnungen selbst gilt jetzt auch dann nicht als Nachbarschaftswert, wenn er noch aus älteren Optionen eingetragen ist, ob vom selben Eintrag oder von einem anderen Ort. Bisher blendete nur der Optionsdialog sie aus (26.12.3); zwei Einträge, die gegenseitig ihre Temperatur lasen, nahmen statt eines Messwerts jeweils den Wert des anderen. Für diese Felder gilt der DWD-Wert, im Protokoll steht einmal beim Laden eine Warnung mit den übergangenen Sensoren. Die Optionen selbst bleiben unverändert.
- Projektseite: Die feste Versionszeile (bevor die Seite die aktuelle Version lädt) stand noch auf 26.11.3; sie wird jetzt bei jedem Release mitgezogen, ein Test prüft das.

## 26.12.3 (20.12.2026)

- **Fix Nachbarschaftswerte kamen zurück:** Hatte man die vorgeschlagenen Sensoren eines Netatmo-Wetterbereichs in den Optionen geleert (nur DWD), schlug der Dialog sie beim nächsten Öffnen wieder vor. Wer dann nur eine andere Option änderte und speicherte, hatte die Netatmo-Werte unbemerkt wieder aktiv. Jetzt schlägt der Dialog den Bereich nur vor, solange die Optionen noch nie gespeichert wurden; geleerte Felder bleiben leer.
- **Optionen:** Die eigenen Sensoren der Integration (etwa *Temperatur* von Wetter & Warnungen) stehen nicht mehr zur Wahl als Nachbarschaftswert; sie würden sich selbst als Quelle nehmen.
- **Einrichten:** Der Dialog sagt jetzt, dass der Ort in Deutschland liegen muss und dass der Name auch der Anfang der Entitäts-IDs ist („Wetter“ ergibt `weather.wetter`).
- README und Projektseite: „Neu in“ nennt jetzt 26.12 und das Regenradar aus 26.11.

## 26.12.2 (15.12.2026)

- **Fix Wetter-Entitäten bei Ausfall von Bright Sky:** War Bright Sky nicht erreichbar (wie in der Nacht zum 14.12. über neun Stunden mit Fehler 500/502), wurden alle Wetter-Entitäten *nicht verfügbar*, obwohl die zuletzt geladene Vorhersage die Zeit abdeckte; auch Neuladen half nicht. Jetzt gilt die letzte Vorhersage bis zu 24 Stunden weiter. Die Messwerte der Station gelten noch eine Stunde, danach zeigen die Entitäten die Vorhersage der laufenden Stunde. Das Regenradar überbrückt Ausfälle bis 30 Minuten mit dem letzten Bild (es reicht zwei Stunden voraus). Im Protokoll steht je Ausfall eine Warnung statt eines Fehlers je Abfrage, und eine Zeile, wenn Bright Sky wieder antwortet (#2).

## 26.12.1 (03.12.2026)

- **Fix Wetterzustand bei Gewitter ohne Regen:** Meldet der DWD Gewitter, während der eigene Regenmesser trocken bleibt, zeigt die Wetter-Entität *Gewitter ohne Regen* (`lightning`). Der Sensor *Wetterzustand* kannte diesen Zustand nicht und wurde dann nicht angelegt bzw. nicht aktualisiert (Fehler im Log „not in the list of options“). Jetzt zeigt er *Gewitter ohne Regen* wie die Wetter-Entität.

## 26.11.7 (28.11.2026)

- **NINA-Meldungen des Kreises einstellbar:** Neue Option *NINA-Meldungen des Kreises* mit drei Stufen: *Nur wenn das Warngebiet den Ort trifft* (Standard, wie bisher, gut 1 km Rand), *Im Umkreis um den Ort* (Meldungen, deren Warngebiet höchstens *Umkreis* km entfernt liegt, 1 bis 100 km, Standard 10) und *Ganzer Kreis* (alles, was NINA für den Kreis meldet, wie in der NINA-App; die Warngebiete werden dann nicht geladen). Bestehende Einträge bleiben ohne Änderung beim bisherigen Verhalten. Nach dem Ändern lädt die Integration neu und prüft die Meldungen gleich nach der neuen Einstellung; gemerkte Entscheidungen aus der alten Einstellung gelten nicht weiter (#1).
- **Regenradar:** Neue Entitäten aus dem Niederschlagsradar des DWD (über Bright Sky, alle 5 Minuten, für die Radarzelle deines Orts): *Regenradar* (Niederschlag jetzt in mm/h, Attribut `forecast` mit den nächsten zwei Stunden in 5-Minuten-Schritten, dazu `next_start`, `next_end`, `next_length`), *Nächster Regen (Radar)* (Beginn als Zeitpunkt, Attribute `end`, `length`, `max`, `sum`) und *Regen in 15 Minuten*, *Regen in 30 Minuten*, *Regen in 60 Minuten*. Die Attribute heißen wie in der Integration *DWD Precipitation Forecast*, die damit entfallen kann. Das Radar hält den Start nicht auf; ist es nicht erreichbar, sind nur diese Entitäten nicht verfügbar. *Regen in* und *Regen in der nächsten Stunde* bleiben, wie sie sind (#1).
- **Umzug ohne alten Ort:** Nach dem Ändern des Orts (Neu konfigurieren) zeigt die Integration nicht mehr kurz Vorhersage, DWD-Messung und Warnungen des alten Orts aus dem Speicher, sondern fragt gleich für den neuen Ort. Dafür merkt sich jeder gespeicherte Stand seinen Ort (wie schon bei Pollen und UV); ein Stand eines anderen Orts wird verworfen. Warnungen des alten Orts bekommen trotzdem ihr `wetter_warning_ended` (nach den üblichen 10 Minuten), eine Warnung, die auch den neuen Ort betrifft, kein zweites `wetter_warning_new`. Nach einem Umzug wartet der erste Start auf Bright Sky (wie beim ersten Einrichten). Beim Entladen (Neu laden, Neu konfigurieren) schreibt die Integration den letzten Stand sofort und wartet darauf; eine Abfrage, die erst danach fertig wird, speichert nichts mehr und löst keine Ereignisse mehr aus. So kommt nach einem Neuladen kein zweites `wetter_warning_new`, und der alte Ort überschreibt nie den neuen. Bei Neu konfigurieren mit demselben Ort und bei jedem Neustart bleibt alles wie bisher; ein Stand aus älteren Versionen gilt als Stand des eingestellten Orts und bekommt den Ort bei der nächsten Abfrage.
- **NINA ohne bekannten Kreis gilt als nicht erreichbar:** Ist der Kreis unbekannt, weil die DWD-Abfrage scheiterte (etwa beim ersten Abruf nach einem Umzug), steht NINA jetzt unter `stale`, und bestehende NINA-Warnungen enden nicht still nach 10 Minuten (bisher galt das als „keine NINA-Warnungen“, mit Ende und erneutem `wetter_warning_new`, sobald der DWD wieder antwortete).

## 26.11.6 (20.11.2026)

- **Nachbarschaftswerte in jeder Einheit:** Sensoren aus der Nachbarschaft werden jetzt in die Einheiten der Integration umgerechnet (Wind in km/h, Luftdruck in hPa, Temperatur in °C, Regen in mm). Bisher übernahm die Integration die Zahl unverändert: ein Windmesser in m/s zeigte 5 km/h statt 18 km/h, ein Luftdruck in kPa 101 hPa statt 1013 hPa, und die gefühlte Temperatur stimmte dann auch nicht. Sensoren ohne Einheit gelten wie bisher als passend; eine Einheit, die nicht passt, wird verworfen, dann gilt der DWD-Wert.

## 26.11.5 (06.11.2026)

- **Regenwahrscheinlichkeit erst ab 5 %:** Der DWD gibt für trockene Stunden fast nie 0 % an, sondern meist 1 bis 2 %. Werte unter 5 % zeigt die Integration jetzt als 0 %: bei *Regenwahrscheinlichkeit*, *Regenwahrscheinlichkeit heute*, in der stündlichen und täglichen Vorhersage der Wetter-Entität und im Attribut von *Regen in*. Ab 5 % bleibt der Wert genau.

## 26.11.4 (05.11.2026)

- README und Projektseite neu aufgebaut: kürzer, leichter zu überblicken, mit der Tabelle „Was woher kommt“ als Kernstück. Neues Titelbild.

## 26.11.3 (04.11.2026)

- **Regler „Nachbarschaft Radius“ entfernt.** Er schrieb den Netatmo-Wetterbereich in die Optionen der Netatmo-Integration; deren Config-Eintrag gehört aber Netatmo (Prüfung für den Marketplace, hacs/default#13248). Die Größe des Bereichs stellst du jetzt im Optionsdialog von Netatmo ein. Die Nachbarschaftssensoren (Quelle, Fläche, Abstand) bleiben; Netatmo wird nur noch gelesen. Der alte Regler wird beim Start aus der Entitätenliste entfernt.

## 26.11.2 (02.11.2026)

- **Warnungen höchster Stufe sofort:** Eine neue NINA-Meldung der höchsten Stufe (*Extreme*, etwa MoWaS bei Lebensgefahr) erscheint ohne Wartezeit für den ganzen Kreis, wenn sich ihr Warngebiet nicht laden lässt. Bisher wartete auch sie bis zu 5 Minuten auf das Warngebiet. Die Stufe kommt aus dem Volltext, sonst aus der Kreis-Übersicht. Niedrigere Stufen warten wie bisher; trifft das später geladene Warngebiet das Zuhause nicht, verschwindet die Meldung wieder.

## 26.11.1 (02.11.2026)

- **Pollenflug und UV-Index:** Neue Sensoren *Pollen Ambrosia, Beifuß, Birke, Erle, Esche, Gräser, Hasel, Roggen* (Pollenflug-Gefahrenindex des DWD, 0 bis 3 in halben Stufen, Attribute `today`, `tomorrow`, `day_after_tomorrow`, `region`) und *UV-Index*, *UV-Index morgen* (nächster der 38 DWD-Orte ohne Bergstationen, Attribut `city`). Die Pollenregion ergibt sich einmalig aus dem Ort (Geodienst des DWD) und bleibt gespeichert. Eigener Takt: stündliche Prüfung, Download nur, wenn neue Dateien fällig sind; um Mitternacht rückt morgen auf heute. Fehler und leere Antworten lassen die letzten Werte stehen und stören Wetter und Warnungen nicht; ein Ort ohne Pollenregion wird gemerkt und nicht stündlich neu gefragt. „Heute“ ist der deutsche Kalendertag der DWD-Dateien. In den Optionen abschaltbar (Entitäten werden dann entfernt).
- **Regen in X Minuten:** Sensor *Regen in* (Minuten bis zum nächsten Niederschlag aus der stündlichen Vorhersage, 0 bei gemessenem Regen vor Ort oder an der Station) und *Regen in der nächsten Stunde*. Auflösung eine Stunde, Regen gilt ab Beginn der ersten Stunde mit mindestens 0,1 mm; ohne Regen in 48 Stunden unbekannt. Grenzen im README.
- **Ereignisse:** `wetter_warning_new` und `wetter_warning_ended` mit `id`, `source` (DWD/NINA), `provider`, `severity`, `headline`, `event`, `area`, `start`, `expires`, je Warnung genau einmal. Der Stand liegt im Speicher und wird sofort geschrieben, ein Neustart wiederholt nichts. Die Ereignisse kommen, nachdem die Entitäten den neuen Stand zeigen. Das Ende kommt mit dem Ablauf der Warnung oder, wenn sie aus den Antworten verschwindet, erst nach 10 Minuten ohne sie: Fehlt sie nur kurz, gibt es weder Ende noch ein zweites Neu. Nach dem Update gelten die schon angezeigten Warnungen als gemeldet (kein zweiter Push).
- **Warnungen:** Neues Attribut `affected_areas` (wie bei der NINA-Integration): bei DWD die Gemeinde, bei NINA das Gebiet aus der Meldung.
- **Optionen:** Titel jetzt „Optionen“, neuer Schalter *Pollenflug und UV-Index*.
- Entwicklung: Snapshot-Test über alle Entitäten (unique_id, device_class, state_class, Einheit, Zustand, Attribute), eigenes `.venv` im Repo.

- **Fix Warnungen:** Ließ sich das Warngebiet (GeoJSON) einer NINA-Meldung nicht laden, etwa nach einer Aktualisierung der Meldung oder nach einem Neustart, galt sie für einen Durchlauf im ganzen Kreis: Eine Meldung für einen anderen Teil des Kreises (z. B. Sturmflut an der Küste) tauchte kurz auf, samt Push und Entwarnung. Jetzt bleibt bei unbekanntem Warngebiet die letzte Entscheidung für diese Meldung stehen, auch über Neustarts. Eine ganz neue Meldung ohne ladbares Warngebiet wird bis zu 5 Minuten zurückgehalten (neue Versuche alle 2 Minuten) und gilt danach für den ganzen Kreis, lieber eine Warnung zu viel als eine verschwiegene. Ein geladenes Warngebiet ohne Flächen gilt wie bisher sofort für den Kreis. Fehlt eine Meldung einmal in der Kreis-Übersicht von NINA, bleibt ihre Entscheidung 10 Minuten erhalten; vorher fing sie bei ihrer Rückkehr neu an und galt bei nicht ladbarem Warngebiet nach 5 Minuten doch für den ganzen Kreis.

## 26.10.10 (25.10.2026)

- **Gefühlte Temperatur:** Neuer Sensor und Wert in der Wetter-Entität (`apparent_temperature`), auch in der stündlichen Vorhersage. Gerechnet nach der Steadman-Formel (wie Open-Meteo) aus Temperatur, Luftfeuchte und Wind; Nachbarschaftswerte zählen mit. Der DWD liefert den Wert nicht selbst.

## 26.10.9 (25.10.2026)

- **Warnungen nur, wenn sie das Zuhause treffen:** Kreis-Meldungen aus NINA (Hochwasser, MoWaS, KATWARN …) werden gegen ihr echtes Warngebiet (GeoJSON der Meldung) geprüft. Berührt das Gebiet nur einen anderen Zipfel des Kreises, etwa eine Sturmflutwarnung für die Küste, die im Tidebereich noch den Kreis streift, erscheint sie nicht mehr. Gut 1 km Rand zählt noch als betroffen. Ohne ladbare Geometrie gilt wie bisher der ganze Kreis.

## 26.10.8 (19.10.2026)

- **Öffentlich als „Wetter & Warnungen“** (Repo SH1FT-W/wetter-warnungen): Lizenz Apache 2.0, `NOTICE` mit den Datenquellen (DWD, CC BY 4.0, über Bright Sky; Warn-Schnittstelle des Bundes), neue README und Projektseite, HACS-Prüfung. Domain `wetter` und Ordner bleiben, bestehende Installationen laufen weiter.
- **Nachbarschaft Radius:** Den Regler gibt es nur noch, wenn ein Netatmo-Wetterbereich hinter den Nachbarschaftssensoren steht; ohne Bereich entfällt der dauerhaft „nicht verfügbare“ Regler (ein alter Eintrag wird aufgeräumt).
- **Datenschutz Tests:** Die NINA-Testmeldung ist jetzt ausgedacht (Musterstadt statt einer echten Meldung).

## 26.10.7 (19.10.2026)

- **Nachbarschaftswerte:** Meldet ein Sensor „nan“ oder „inf“, gilt der DWD-Wert statt eines ungültigen Messwerts.
- **Vorhersage:** Wird nur noch bei neuen Daten an Karten und Abonnenten geschickt, nicht bei jedem neuen Nachbarschaftswert.
- **Warnungen:** Fehlt der Volltext einer NINA-Meldung, steht das im Debug-Log (vorher still verworfen); neuer Versuch beim nächsten Durchlauf wie bisher.
- **Datenschutz Tests:** Koordinaten, Gemeinde, Warnzelle, Regionalschlüssel und Stationen in den Tests sind jetzt fiktiv (Musterstadt, Teststation).
- **Diagnose:** Warngebiet wird wie die Koordinaten geschwärzt; neu dabei `warn_stale` (ausgefallene Quellen).
- **Warnungen:** Abgelaufene Warnungen (`expires`) fallen weg, auch wenn ihre Quelle gerade nicht erreichbar ist; Sensor „Warnungen“ hat das Attribut `stale` (Quellen, deren letzte Warnungen noch stehen).
- **Speicher:** Stand wird nur geschrieben, wenn sich Messung, Vorhersage oder Warnungen geändert haben.
- **Werte:** Die zusammengeführten aktuellen Werte werden je Aktualisierung einmal gerechnet; alle Entitäten lesen denselben Stand.
- **Symbol:** Trocken vor Ort bei Gewitter zeigt „Gewitter“ (ohne Regen); Schnee, Schneeregen und Hagel bleiben, weil ein Regenmesser sie nicht zuverlässig erfasst.
- **Fix:** 0 % Luftfeuchte aus der Vorhersage galt als fehlend und wurde aus dem Taupunkt gerechnet.
- Entwicklung: `requirements_test.txt`, `tools/pruefe-uebersetzungen.py`, GitHub-Workflow „Prüfung“ (ruff, mypy, Übersetzungen, pytest mit Abdeckungsgrenze, hassfest, montags neueste HA), Vorlagen-Reste aus ruff/mypy/pytest-Konfiguration entfernt, dieses CHANGELOG.

## 26.10.6 (16.10.2026)

- **Neue Versionsnummer:** Ab jetzt zählt die Version nach **Jahr.Monat.Nummer des Releases im Monat**: `26.10.6` ist das sechste Release im Oktober 2026, im nächsten Monat geht es wieder bei `.1` los. Der Sprung von `1.3.4` auf `26.10.6` ist gewollt, Privat-Updates und Home Assistant erkennen `26.10.6` als neuer. Sonst keine Änderungen.

## 1.3.4 (15.10.2026)

- Sensoren **Regenwahrscheinlichkeit** (laufende Stunde) und **Regenwahrscheinlichkeit heute** (6-Std.-Wahrscheinlichkeit wie in der Tagesvorhersage)

## 1.3.3 (15.10.2026)

- Regler **Nachbarschaft Radius** (1 bis 20 km): legt den Netatmo-Wetterbereich als Quadrat um den Ort neu an; ohne Netatmo-Bereich nicht verfügbar

## 1.3.2 (15.10.2026)

- Diagnose-Sensoren **Nachbarschaftsbereich** (Name, Breite, Höhe), **Nachbarschaft Fläche** und **Nachbarschaft Abstand**

## 1.3.1 (15.10.2026)

- Erstes Update über Privat-Updates, keine Funktionsänderung
- Seit 1.3.0: Netatmo-Wetterbereich in der Nähe wird beim Einrichten automatisch als Nachbarschaftswerte eingetragen und in leeren Optionen vorgeschlagen

## 1.2.1 (15.10.2026)

Erste veröffentlichte Version, ersetzt die DWD-Integration und NINA.

- DWD-Vorhersage (MOSMIX) über Bright Sky: stündlich 48 Std., täglich 8 Tage; aktuelle Werte der nächsten DWD-Station, Nachbarschaftswerte mit Rückfall auf DWD
- Sensoren wie bei der DWD-Integration, dazu Sonneneinstrahlung und Diagnose-Sensor „Quelle“
- Alle amtlichen Warnungen (DWD für die Gemeinde, MoWaS/KATWARN/BIWAPP/Hochwasser/Polizei für den Kreis), Warn-Sensoren 1 bis 5 wie NINA plus `region`; letzte Warnungen bleiben bei Ausfällen stehen
- Platin-Runde: Ort neu konfigurieren, Erklärtexte, Speicher beim Entfernen löschen, quality_scale.yaml, 100 % Testabdeckung
