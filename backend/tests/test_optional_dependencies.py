"""V2-R1: optional runtime dependencies (C5) and their 503 contract (C6).

These tests run in every environment (full install and CORE-only). An absent
package is simulated with ``sys.modules[name] = None``, which makes Python
raise the same ModuleNotFoundError a missing install raises.
"""
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app as app_module
from services.runtime import optional
from services.runtime.optional import OptionalDependencyMissing, available, require

ABSENT = "lap_v2_r1_definitely_absent_module"


def test_require_returns_the_imported_module():
    assert require("json", "test.capability") is sys.modules["json"]


def test_require_raises_stable_error_for_absent_module():
    with pytest.raises(OptionalDependencyMissing) as caught:
        require(ABSENT, "test.capability")
    error = caught.value
    assert isinstance(error, ImportError)  # existing `except ImportError` keeps working
    assert error.capability == "test.capability"
    assert error.module == ABSENT
    assert error.detail() == {
        "code": "dependency_missing",
        "capability": "test.capability",
        "message": "This feature is not installed on this server.",
    }


def test_require_treats_blocked_module_as_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, ABSENT, None)
    with pytest.raises(OptionalDependencyMissing):
        require(ABSENT, "test.capability")


def test_require_does_not_hide_a_broken_install(monkeypatch, tmp_path):
    # A package that is installed but fails on one of ITS imports is a real
    # error, never reported as an optional feature that is not installed.
    package = tmp_path / "lap_v2_r1_broken_pkg"
    package.mkdir()
    (package / "__init__.py").write_text(f"import {ABSENT}\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    with pytest.raises(ModuleNotFoundError) as caught:
        require("lap_v2_r1_broken_pkg", "test.capability")
    assert not isinstance(caught.value, OptionalDependencyMissing)
    assert caught.value.name == ABSENT


def test_available_does_not_import(monkeypatch, tmp_path):
    (tmp_path / "lap_v2_r1_probe.py").write_text("raise RuntimeError('imported')\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "lap_v2_r1_probe", raising=False)
    assert available("lap_v2_r1_probe") is True
    assert "lap_v2_r1_probe" not in sys.modules
    assert available(ABSENT) is False
    assert available(ABSENT + ".child") is False


def test_available_reports_blocked_and_loaded_modules(monkeypatch):
    assert available("json") is True
    monkeypatch.setitem(sys.modules, ABSENT, None)
    assert available(ABSENT) is False


def _client_with_route(raiser) -> TestClient:
    probe = FastAPI()
    probe.add_exception_handler(OptionalDependencyMissing, app_module.optional_dependency_missing)
    probe.add_api_route("/probe", raiser, methods=["GET"])
    return TestClient(probe)


@pytest.mark.parametrize("sync", [True, False])
def test_handler_maps_missing_dependency_to_stable_503(sync):
    if sync:
        def raiser():
            require(ABSENT, "test.capability")
    else:
        async def raiser():
            require(ABSENT, "test.capability")

    response = _client_with_route(raiser).get("/probe")

    assert response.status_code == 503
    assert response.json() == {"detail": optional.OptionalDependencyMissing("test.capability", ABSENT).detail()}
    assert ABSENT not in response.text  # names the capability, not the package


def test_app_registers_the_handler():
    assert app_module.app.exception_handlers[OptionalDependencyMissing] is app_module.optional_dependency_missing
