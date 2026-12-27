"""Едно издание = едно число навсякъде (docs/21-versions.md)."""
import json
import pathlib
import re

import pytest

from app.version import VERSION


def test_same_version_everywhere():
    assert re.fullmatch(r"\d+\.\d+\.\d+", VERSION)
    root = next((d for d in pathlib.Path(__file__).resolve().parents if (d / "CHANGELOG.md").exists()), None)
    if root is None:
        pytest.skip("в образа е само API-то")
    assert json.loads((root / "apps/web/package.json").read_text(encoding="utf-8"))["version"] == VERSION
    assert re.search(r"^## (\S+)", (root / "CHANGELOG.md").read_text(encoding="utf-8"), re.M).group(1) == VERSION
    assert re.search(r"v: '([^']+)'", (root / "apps/web/src/core/releases.ts").read_text(encoding="utf-8")).group(1) == VERSION
