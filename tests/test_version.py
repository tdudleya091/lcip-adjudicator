"""The version label must match everywhere it is shown."""
import json
from pathlib import Path

from lcip import VERSION

ROOT = Path(__file__).resolve().parent.parent


def test_page_shows_the_same_version():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert f"<title>LCIP Adjudicator V{VERSION}</title>" in html
    assert f">V{VERSION}<" in html  # the brand label


def test_window_title_uses_version():
    assert 'f"LCIP Adjudicator V{VERSION}"' in (ROOT / "main.py").read_text(encoding="utf-8")


def test_data_versions_stay_whole_numbers():
    # storage.py reads the preset marker with int(); the app version must never leak into it
    assert isinstance(json.loads((ROOT / "data" / "scenarios.json").read_text(encoding="utf-8"))["version"], int)
