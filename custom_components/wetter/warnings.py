"""Warnungen aus beiden Quellen in eine Form bringen – reine Funktionen ohne Home Assistant.

- DWD (Bright Sky): Gemeinde-genau, Schweregrad klein geschrieben
- NINA (warnung.bund.de): alle übrigen Anbieter für den Kreis; DWD-Meldungen dort werden übersprungen
  (die Gemeinde-genauen aus Bright Sky gehen vor), „Cancel“-Meldungen gelten als aufgehoben.

Die Felder heißen wie die Attribute der NINA-Integration, damit Dashboards/Automationen sie gleich lesen.
"""

from __future__ import annotations

from datetime import datetime
import html
import math
import re
from typing import Any

from .model import parse_time

SEVERITIES = ("Extreme", "Severe", "Moderate", "Minor")
_RANK = {s: len(SEVERITIES) - i for i, s in enumerate(SEVERITIES)}
_BR = re.compile(r"\s*<br\s*/?>\s*", re.IGNORECASE)
# Only real tags: "Pegel <300 cm, später >400 cm" is text, not markup
_TAG = re.compile(r"</?[a-z][^>]*>", re.IGNORECASE)


def text(value: Any) -> str | None:
    """HTML-Zeilenumbrüche → Zeilen, übrige Tags weg, Zeichen wie `&quot;` (stehen so in NINA-Meldungen) aufgelöst."""
    if not isinstance(value, str) or not value.strip():
        return None
    return html.unescape(_TAG.sub("", _BR.sub("\n", value))).replace("\xa0", " ").strip() or None


def _dict(value: Any) -> dict[str, Any]:
    """`value` if it is a dict, else empty: one oddly shaped message must not stop all the others."""
    return value if isinstance(value, dict) else {}


def _payload_data(item: dict[str, Any]) -> dict[str, Any]:
    """`payload.data` of a NINA dashboard entry."""
    return _dict(_dict(item.get("payload")).get("data"))


def _link(value: Any) -> str | None:
    """Web address of a message; many senders leave out the scheme ("www.example.org")."""
    if not isinstance(value, str):
        return None
    link = value.strip()
    if link.lower().startswith("www."):
        link = f"https://{link}"
    return link if link.lower().startswith(("http://", "https://")) else None


def severity(value: Any) -> str:
    """Schweregrad wie bei NINA („Minor“ … „Extreme“), Unbekanntes als „Minor“."""
    s = str(value or "").strip().capitalize()
    return s if s in _RANK else "Minor"


_AREA_PREFIX = re.compile(r"^(Gemeinde|Stadt|Samtgemeinde|Markt|Verbandsgemeinde|Kreis|Landkreis)\s+", re.IGNORECASE)


def region(area: Any) -> str | None:
    """Warngebiet kurz zum Anzeigen: „Gemeinde Musterstadt“ → „Musterstadt“."""
    name = str(area or "").strip()
    return _AREA_PREFIX.sub("", name) or None


def ars_from_warn_cell(cell: Any) -> str | None:
    """Kreis-Regionalschlüssel (12 Stellen) aus der DWD-Gemeinde-Warnzelle (8 + 8-stelliger Gemeindeschlüssel)."""
    digits = str(cell or "")
    if len(digits) != 9 or not digits.isdigit() or digits[0] != "8":
        return None
    return digits[1:6] + "0000000"


def from_dwd(alert: dict[str, Any], area: Any = None) -> dict[str, Any]:
    """Bright-Sky-Warnung → einheitliche Warnung (`area`: the municipality Bright Sky warns for)."""
    return {
        "id": str(alert.get("alert_id") or alert.get("id")),
        "provider": "DWD",
        "headline": text(alert.get("headline_de") or alert.get("headline_en")),
        "event": alert.get("event_de") or alert.get("event_en"),
        "description": text(alert.get("description_de") or alert.get("description_en")),
        "recommended_actions": text(alert.get("instruction_de") or alert.get("instruction_en")),
        "severity": severity(alert.get("severity")),
        "sender": "Deutscher Wetterdienst",
        "sent": alert.get("effective"),
        "start": alert.get("onset"),
        "expires": alert.get("expires"),
        "more_info_url": None,
        "affected_areas": str(area) if area else None,
    }


def nina_items(dashboard: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Gültige Nicht-DWD-Meldungen aus dem Kreis-Dashboard (ohne Aufhebungen)."""
    out = []
    for item in dashboard:
        data = _payload_data(item)
        wid = str(item.get("id") or "")
        if not wid or wid.startswith("dwd.") or str(data.get("provider", "")).upper() == "DWD":
            continue
        if str(data.get("msgType", "")).lower() == "cancel" or data.get("valid") is False:
            continue
        out.append(item)
    return out


def item_key(item: dict[str, Any]) -> str:
    """Kennung inkl. Version – ändert sich bei jeder Aktualisierung der Meldung."""
    return f"{item.get('id')}#{_dict(item.get('payload')).get('version', '')}"


def _nina_info(detail: dict[str, Any] | None) -> dict[str, Any]:
    """German info block of a NINA full text (else the first one, else empty)."""
    found = _dict(detail).get("info")
    infos = [i for i in found if isinstance(i, dict)] if isinstance(found, list) else []
    return next((i for i in infos if str(i.get("language", "")).lower().startswith("de")), infos[0] if infos else {})


def nina_severity(item: dict[str, Any], detail: dict[str, Any] | None) -> str:
    """Severity of a NINA message: CAP `severity` of the full text, else the dashboard entry's."""
    data = _payload_data(item)
    return severity(_nina_info(detail).get("severity") or data.get("severity"))


def from_nina(item: dict[str, Any], detail: dict[str, Any] | None) -> dict[str, Any]:
    """NINA-Meldung (Dashboard-Eintrag + Volltext, falls geladen) → einheitliche Warnung."""
    data = _payload_data(item)
    info = _nina_info(detail)
    title = _dict(item.get("i18nTitle")).get("de")
    found = info.get("area")
    areas = [text(a.get("areaDesc")) for a in found if isinstance(a, dict)] if isinstance(found, list) else []
    return {
        "id": str(item.get("id")),
        "provider": str(data.get("provider") or "NINA").upper(),
        "headline": text(info.get("headline") or title or data.get("headline")),
        "event": text(info.get("event")),
        "description": text(info.get("description")),
        "recommended_actions": text(info.get("instruction")),
        "severity": nina_severity(item, detail),
        "sender": text(info.get("senderName")) or (detail or {}).get("sender"),
        "sent": (detail or {}).get("sent") or item.get("sent"),
        "start": info.get("onset") or info.get("effective"),
        "expires": info.get("expires"),
        "more_info_url": _link(info.get("web")),
        # like the NINA integration: areas of the message, comma separated (known once the full text is loaded)
        "affected_areas": ", ".join(a for a in areas if a) or None,
    }


# Rand-Toleranz um die Warnpolygone in Grad (gut 1 km): Zuhause knapp außerhalb zählt noch als betroffen
_EDGE_TOLERANCE = 0.01
# km per degree of latitude (mean earth radius 6371 km); distances are measured in latitude degrees with the
# longitude squeezed by cos(latitude), precise enough for the up to 100 km of the radius option
_KM_PER_DEGREE = 111.195


def tolerance(radius_km: float | None) -> float:
    """Edge tolerance in degrees: the default margin, or the radius in km (never less than the default margin)."""
    if radius_km is None:
        return _EDGE_TOLERANCE
    return max(_EDGE_TOLERANCE, float(radius_km) / _KM_PER_DEGREE)


def _ring(lon: float, lat: float, ring: list[Any]) -> tuple[bool, float] | None:
    """Is the point inside the ring (ray casting), and its distance to the nearest edge in degrees (longitude
    squeezed by cos(latitude)); None for a ring with fewer than three usable points."""
    pts = [
        (float(c[0]), float(c[1]))
        for c in ring
        if isinstance(c, (list, tuple)) and len(c) >= 2 and all(isinstance(v, int | float) for v in c[:2])
    ]
    if len(pts) < 3:
        return None
    inside = False
    nearest = math.inf
    kx = math.cos(math.radians(lat))
    j = len(pts) - 1
    for i, (xi, yi) in enumerate(pts):
        xj, yj = pts[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        # distance to the edge i-j in squeezed degrees
        dx, dy = (xj - xi) * kx, yj - yi
        px, py = (lon - xi) * kx, lat - yi
        t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, (px * dx + py * dy) / (dx * dx + dy * dy)))
        nearest = min(nearest, math.hypot(px - t * dx, py - t * dy))
        j = i
    return inside, nearest


def _in_ring(lon: float, lat: float, ring: list[Any], tol: float) -> bool:
    """Punkt im Ring oder höchstens `tol` Grad von einer Kante."""
    found = _ring(lon, lat, ring)
    return found is not None and (found[0] or found[1] <= tol)


def _in_hole(lon: float, lat: float, hole: list[Any], tol: float | None) -> bool:
    """Point inside a hole of the area; with a radius (`tol`) only when the hole's edge is farther than that."""
    found = _ring(lon, lat, hole)
    return found is not None and found[0] and (tol is None or found[1] > tol)


def _polygons(geojson: Any) -> list[list[Any]]:
    """Alle Polygone (je Liste von Ringen) aus einer GeoJSON-FeatureCollection/Feature/Geometry."""
    if not isinstance(geojson, dict):
        return []
    kind = geojson.get("type")
    if kind == "FeatureCollection":
        features = geojson.get("features")
        return [p for f in features for p in _polygons(f)] if isinstance(features, list) else []
    if kind == "Feature":
        return _polygons(geojson.get("geometry"))
    coords = geojson.get("coordinates")
    if kind == "Polygon" and isinstance(coords, list):
        return [coords]
    if kind == "MultiPolygon" and isinstance(coords, list):
        return [p for p in coords if isinstance(p, list)]
    return []


def covers(geojson: Any, latitude: float, longitude: float, radius_km: float | None = None) -> bool | None:
    """Liegt das Zuhause im Warngebiet? None, wenn die Geometrie fehlt oder unbrauchbar ist (dann gilt der Kreis).

    NINA liefert Kreis-Meldungen für den ganzen Kreis, auch wenn das Warngebiet (z. B. die Nordseeküste bis in den
    Tidebereich) nur einen Zipfel davon berührt. Das GeoJSON der Meldung zeigt die echten Flächen; Löcher gelten.
    With `radius_km` an area at most that far from the home counts too (distance to its edge).
    """
    tol = tolerance(radius_km)
    polygons = _polygons(geojson)
    rings = [r for p in polygons for r in p if isinstance(r, list)]
    if not rings:
        return None
    for poly in polygons:
        rings = [r for r in poly if isinstance(r, list)]
        if not rings or not _in_ring(longitude, latitude, rings[0], tol):
            continue
        if not any(_in_hole(longitude, latitude, hole, None if radius_km is None else tol) for hole in rings[1:]):
            return True
    return False


def drop_expired(warnings: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Warnungen ohne die abgelaufenen (`expires` in der Vergangenheit); ohne oder mit unlesbarem Ende bleiben sie.

    Wichtig, wenn eine Quelle ausfällt: ihre letzten Warnungen bleiben zwar stehen, enden aber trotzdem pünktlich.
    """
    out = []
    for w in warnings:
        expires = parse_time(w.get("expires"))
        if expires is None or expires > now:
            out.append(w)
    return out


def sort(warnings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Schlimmste zuerst, bei gleicher Stufe die neueste."""
    by_sent = sorted(warnings, key=lambda w: str(w.get("sent") or ""), reverse=True)
    return sorted(by_sent, key=lambda w: _RANK.get(str(w.get("severity")), 0), reverse=True)


def event_data(warning: dict[str, Any], area: Any, entry_id: str) -> dict[str, Any]:
    """Data of the events `wetter_warning_new` / `wetter_warning_ended` for one warning."""
    provider = str(warning.get("provider") or "")
    return {
        "entry_id": entry_id,
        "id": warning.get("id"),
        "source": "DWD" if provider == "DWD" else "NINA",
        "provider": provider,
        "severity": warning.get("severity"),
        "headline": warning.get("headline"),
        "event": warning.get("event"),
        # area of the warning itself, else the warning area of the location (both sources only report what hits it)
        "area": warning.get("affected_areas") or (str(area) if area else None),
        "start": warning.get("start"),
        "expires": warning.get("expires"),
    }
