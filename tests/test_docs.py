"""Project page: the fixed version line (shown until manifest.json is loaded, or without JavaScript) is current."""

from __future__ import annotations

import json
from pathlib import Path
import re

ROOT = Path(__file__).parent.parent


def test_project_page_fallback_version_matches_manifest() -> None:
    """Every release sets the version in manifest.json and in the fallback line of docs/index.html together."""
    manifest = json.loads((ROOT / "custom_components" / "wetter" / "manifest.json").read_text(encoding="utf-8"))
    page = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    shown = re.search(r'id="hl-version">Version ([^<]+)<', page)
    assert shown is not None, "version line not found on the project page"
    assert shown.group(1) == manifest["version"], "docs/index.html: set the fallback version line at the release"
