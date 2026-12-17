"""Consistency checks of the project metadata."""

import json
from pathlib import Path
import runpy

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "ai_energy_forecast_engine"


def test_integration_metadata_is_consistent():
    manifest = json.loads((INTEGRATION / "manifest.json").read_text(encoding="utf-8"))
    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    constants = runpy.run_path(str(INTEGRATION / "const.py"))

    assert manifest["domain"] == constants["DOMAIN"] == INTEGRATION.name
    assert manifest["name"] == hacs["name"]
