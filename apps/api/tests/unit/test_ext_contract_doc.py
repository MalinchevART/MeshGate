"""docs/18b трябва да описва целия договор /v1/ext: всеки път, обхват и WS канал."""
import json
from pathlib import Path

import pytest

from app.ext.hub import CHANNELS
from app.ext.scopes import ALL_SCOPES

DOCS = next((p / "docs" for p in Path(__file__).resolve().parents if (p / "docs" / "api").is_dir()), Path("/няма"))


@pytest.mark.skipif(not DOCS.is_dir(), reason="docs/ не е в образа на api")
def test_doc_covers_the_contract():
    doc = (DOCS / "18b-federation-contract.md").read_text(encoding="utf-8")
    paths = [p.removeprefix("/v1/ext") for p in json.loads((DOCS / "api" / "ext-v1.json").read_text(encoding="utf-8"))["paths"]]
    assert [x for x in [*paths, *ALL_SCOPES, *CHANNELS] if x not in doc] == []
