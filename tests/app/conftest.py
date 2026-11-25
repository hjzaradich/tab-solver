"""App tests never touch the real data folder."""

import pytest


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    """Point TABSOLVER_HOME at a folder inside this test's tmp_path."""
    monkeypatch.setenv("TABSOLVER_HOME", str(tmp_path / "home"))
