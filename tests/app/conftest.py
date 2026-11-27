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


@pytest.fixture(autouse=True)
def _no_real_homr():
    """Safety net: a session never finds a homr installed on this computer, only one a test
    configures (``Settings(homr_path=...)``). WHY: with the real program found, every scan
    test of a picture would run it first (it reads pictures before Audiveris does).

    WHY its own MonkeyPatch and not the ``monkeypatch`` fixture: some tests call
    ``monkeypatch.undo()`` half-way, which would take this net away with their own patches.
    """
    from pathlib import Path

    def only_configured(configured: str = ""):
        return Path(configured) if configured and Path(configured).is_file() else None

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("tabapp.session.find_homr", only_configured)
        yield


@pytest.fixture(autouse=True)
def _no_real_window(monkeypatch):
    """Safety net: no test may open a native window; tests that need the window path fake it."""
    monkeypatch.setattr("tabapp.__main__.webview_available", lambda: False)


@pytest.fixture(autouse=True)
def _no_leftover_musescore_windows():
    """Safety net: every (fake) MuseScore window a test started is killed after it."""
    yield
    from tabapp import musescore

    for proc in list(musescore._LAUNCHED):
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    musescore._LAUNCHED.clear()


@pytest.fixture(autouse=True)
def _no_real_message_box(monkeypatch):
    """Safety net: the "Click OK to quit" box would block a test forever; fail instead."""
    def refuse():
        raise AssertionError("a test tried to show the real quit message box")
    monkeypatch.setattr("tabapp.__main__._quit_message_box", refuse)
