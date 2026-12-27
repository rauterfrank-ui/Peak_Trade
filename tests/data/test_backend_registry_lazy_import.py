from __future__ import annotations

import importlib
import importlib.util
import sys
import types
from unittest.mock import Mock, call, patch

import pytest


@pytest.fixture
def backend_mod(monkeypatch):
    # src.data.backend currently imports pandas; keep the test runnable in minimal envs.
    if "pandas" not in sys.modules and importlib.util.find_spec("pandas") is None:
        fake_pd = types.ModuleType("pandas")

        class _FakeDataFrame:  # pragma: no cover
            pass

        setattr(fake_pd, "DataFrame", _FakeDataFrame)
        setattr(fake_pd, "read_parquet", lambda *_args, **_kwargs: None)
        monkeypatch.setitem(sys.modules, "pandas", fake_pd)

    monkeypatch.setitem(sys.modules, "ccxt", None)
    return importlib.import_module("src.data.backend")


def test_retired_backend_rejected_before_provider_import(backend_mod):
    with patch.object(importlib, "import_module") as load:
        with pytest.raises(KeyError, match="Unknown backend_id: kraken_ccxt"):
            backend_mod.get_backend("kraken_ccxt")
        load.assert_not_called()


def test_backend_registry_loads_optional_dependency_only_on_fetch(backend_mod, monkeypatch):
    provider = "_test_local_provider"
    dependency = "_test_optional_feed"

    class LocalBackend:
        def fetch_ohlcv(self, symbol, timeframe):
            return importlib.import_module(dependency).fetch_ohlcv(symbol, timeframe)

    monkeypatch.setitem(sys.modules, provider, types.SimpleNamespace(LocalBackend=LocalBackend))
    monkeypatch.setitem(sys.modules, dependency, None)
    with patch.object(importlib, "import_module", wraps=importlib.import_module) as load:
        monkeypatch.setitem(backend_mod.REGISTRY, "local", (provider, "LocalBackend"))
        load.assert_not_called()
        backend = backend_mod.get_backend("local")
        assert isinstance(backend, LocalBackend)
        load.assert_called_once_with(provider)
        with pytest.raises(ModuleNotFoundError) as exc:
            backend.fetch_ohlcv("BTC/EUR", "1h")
        assert exc.value.name == dependency
        assert load.call_args_list == [call(provider), call(dependency)]

        rows = [[1700000000000, 1, 2, 0.5, 1.5, 10]]
        fetch = Mock(return_value=rows)
        monkeypatch.setitem(sys.modules, dependency, types.SimpleNamespace(fetch_ohlcv=fetch))
        assert backend.fetch_ohlcv("BTC/EUR", "1h") == rows
        fetch.assert_called_once_with("BTC/EUR", "1h")
