"""Backend selection and configuration tests."""

import asyncio
import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest

import ephem_toolkit.core.backend as backend


@pytest.fixture
def config_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv(backend.BACKEND_ENVIRONMENT_VARIABLE, raising=False)
    monkeypatch.setattr(
        backend,
        "importlib",
        SimpleNamespace(
            util=SimpleNamespace(find_spec=lambda name: object()),
            import_module=lambda name: (
                name
                if name.endswith((".time_utils", ".sgp4", ".tle_info"))
                else SimpleNamespace(plugin=name)
            ),
        ),
    )
    return tmp_path


def test_backend_precedence(config_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    directory = config_home / "ephem-toolkit"
    directory.mkdir()
    (directory / "ephem-toolkit.toml").write_text(
        '[backend]\ndefault = "astropy"\n', encoding="utf-8"
    )
    assert backend.load_backend("time").endswith("astropy.time_utils")
    monkeypatch.setenv(backend.BACKEND_ENVIRONMENT_VARIABLE, "tudatpy")
    assert backend.load_backend("time").endswith("tudatpy.time_utils")
    with backend.use_backend("astropy"):
        assert backend.load_backend("time").endswith("astropy.time_utils")
        with backend.use_backend("auto"):
            assert backend.load_backend("time").endswith("tudatpy.time_utils")
        assert backend.load_backend("time").endswith("astropy.time_utils")


def test_auto_checks_capability(config_home: Path) -> None:
    assert backend.load_backend("sgp4").endswith("tudatpy.sgp4")
    with backend.use_backend("astropy"):
        assert backend.load_backend("sgp4").endswith("astropy.sgp4")
        with pytest.raises(backend.BackendError, match="does not support"):
            backend.load_backend("numerical")


@pytest.mark.parametrize("capability", ["sgp4", "tle-info"])
def test_sgp4_availability_and_explicit_selection(
    config_home: Path, monkeypatch: pytest.MonkeyPatch, capability: str
) -> None:
    monkeypatch.setattr(
        backend.importlib.util, "find_spec",
        lambda name: None if name == "tudatpy" else object(),
    )
    selected = backend.load_backend(capability)
    if capability == "tle-info":
        assert selected.endswith("astropy.tle_info")
    else:
        assert selected.endswith("astropy.sgp4")

    monkeypatch.setattr(
        backend.importlib.util, "find_spec",
        lambda name: None if name == "sgp4" else object(),
    )
    with backend.use_backend("astropy"):
        with pytest.raises(backend.BackendError, match=r"ephem-toolkit\[sgp4\]"):
            backend.load_backend(capability)
    assert backend.load_backend(capability) is not None


def test_sgp4_missing_extra_without_tudat(
    config_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        backend.importlib.util, "find_spec",
        lambda name: None if name in {"sgp4", "tudatpy"} else object(),
    )
    with pytest.raises(backend.BackendError, match=r"ephem-toolkit\[sgp4\]"):
        backend.load_backend("sgp4")


def test_auto_uses_astropy_when_tudat_is_missing(
    config_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        backend.importlib.util,
        "find_spec",
        lambda name: None if name == "tudatpy" else object(),
    )
    assert backend.load_backend("time").endswith("astropy.time_utils")


def test_selection_is_isolated_across_async_contexts(config_home: Path) -> None:
    async def resolve(selection: backend.Backend) -> str:
        with backend.use_backend(selection):
            await asyncio.sleep(0)
            return backend.load_backend("time")

    async def run() -> list[str]:
        return await asyncio.gather(resolve("astropy"), resolve("tudatpy"))

    selected = asyncio.run(run())
    assert selected[0].endswith("astropy.time_utils")
    assert selected[1].endswith("tudatpy.time_utils")


def test_backend_import_failure_is_not_hidden(
    config_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_import = importlib.import_module

    def broken_import(name: str):
        if name == "tudatpy":
            raise ImportError("broken Tudat installation")
        return real_import(name)

    monkeypatch.setattr(backend.importlib, "import_module", broken_import)
    with pytest.raises(ImportError, match="broken Tudat"):
        backend.load_backend("time")


def test_sgp4_plugin_import_failure_is_not_hidden(
    config_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_import(name: str):
        if name.endswith(".sgp4"):
            raise ImportError("broken SGP4 installation")
        return name

    monkeypatch.setattr(backend.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(backend.importlib, "import_module", broken_import)
    with backend.use_backend("astropy"):
        with pytest.raises(ImportError, match="broken SGP4"):
            backend.load_backend("sgp4")


def test_invalid_backend_configuration(
    config_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = config_home / "ephem-toolkit"
    directory.mkdir()
    (directory / "ephem-toolkit.toml").write_text(
        '[backend]\ndefault = "invalid"\n', encoding="utf-8"
    )
    with pytest.raises(backend.BackendError, match="Invalid backend"):
        backend.load_backend("time")
    monkeypatch.setenv(backend.BACKEND_ENVIRONMENT_VARIABLE, "astropy")
    assert backend.load_backend("time").endswith("astropy.time_utils")
