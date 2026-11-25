"""App tests never touch the real data folder or the system temp folder."""

import tempfile

import pytest


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    """Point TABSOLVER_HOME at a folder inside this test's tmp_path."""
    monkeypatch.setenv("TABSOLVER_HOME", str(tmp_path / "home"))


@pytest.fixture(autouse=True)
def _temp(tmp_path, monkeypatch):
    """Make tempfile (e.g. a Session's default work folder) create its folders inside tmp_path."""
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
