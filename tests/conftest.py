import gzip
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "tests" / "fixtures"


@pytest.fixture
def saved():
    """The text of a saved real page."""

    def read(name: str) -> str:
        if not FIXTURES.exists():
            pytest.skip("no saved pages here: scripts/save_fixtures.py makes them")
        path = FIXTURES / name
        if path.exists():
            return path.read_text()
        return gzip.decompress((FIXTURES / f"{name}.gz").read_bytes()).decode()

    return read


@pytest.fixture
def specs() -> dict:
    """The sources in config.yaml, by name."""
    config = yaml.safe_load((ROOT / "config.yaml").read_text())
    return {s["name"]: s for s in config["sources"]}
