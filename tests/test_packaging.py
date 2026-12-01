from pathlib import Path

import pytest
from fastapi import FastAPI

ROOT = Path(__file__).resolve().parent.parent


def test_env_app_fails_loudly_without_config(monkeypatch, tmp_path):
    from pivoteye.hub import app as app_mod
    monkeypatch.setattr(app_mod, "_ENV_APP", None)
    monkeypatch.setenv("PIVOTEYE_CONFIG", str(tmp_path / "missing.yaml"))
    with pytest.raises(RuntimeError, match="PIVOTEYE_CONFIG"):
        app_mod.app


def test_env_app_built_lazily(monkeypatch, tmp_path):
    from pivoteye.hub import app as app_mod
    monkeypatch.setattr(app_mod, "_ENV_APP", None)
    monkeypatch.setenv("PIVOTEYE_CONFIG", str(ROOT / "farm.example.yaml"))
    monkeypatch.setenv("PIVOTEYE_DB", str(tmp_path / "hub.db"))
    monkeypatch.setenv("PIVOTEYE_DATA", str(tmp_path / "data"))
    a = app_mod.app
    assert isinstance(a, FastAPI) and app_mod.app is a
    assert (tmp_path / "hub.db").exists()
    with pytest.raises(AttributeError):
        app_mod.no_such_name


def test_pyproject_ships_hub_assets():
    import tomllib
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    st = cfg["tool"]["setuptools"]
    assert st["packages"]["find"]["include"] == ["pivoteye*"]
    assert set(st["package-data"]["pivoteye.hub"]) == {"templates/*", "static/*"}


def test_node_service_has_working_directory():
    text = (ROOT / "deploy" / "pivoteye-node@.service").read_text(encoding="utf-8")
    assert "WorkingDirectory=/opt/pivoteye" in text
