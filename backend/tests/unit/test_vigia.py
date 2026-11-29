"""Vigía del job diario: un aviso cuando deja de correr y otro cuando vuelve."""

import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import conftest  # noqa: E402,F401  (aisla las pruebas del .env local)

import pytest  # noqa: E402

from app.collectors import vigia  # noqa: E402
from app.core import avisos, config  # noqa: E402

T0 = datetime(2026, 11, 16, 6, 10, tzinfo=timezone.utc)


@pytest.fixture
def enviados(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    salida = []
    monkeypatch.setattr(avisos, "publicar", lambda url, m, **kw: salida.append((m["titulo"], kw["severidad"], kw["clave"])) or "enviado")
    return salida


def test_sin_marca_no_avisa(enviados):
    assert vigia.revisar("https://hook", T0) is None and enviados == []


def test_avisa_una_vez_el_atraso_y_una_vez_la_vuelta(enviados):
    vigia.marcar("ok", T0)
    assert vigia.revisar("https://hook", T0 + timedelta(hours=25)) is None  # dentro del margen
    assert vigia.revisar("https://hook", T0 + timedelta(hours=27)) == "atrasado"
    assert vigia.revisar("https://hook", T0 + timedelta(hours=27, minutes=10)) is None  # no se repite cada 10 min
    vigia.marcar("ok", T0 + timedelta(hours=48))
    assert vigia.revisar("https://hook", T0 + timedelta(hours=48, minutes=10)) == "al_dia"
    assert vigia.revisar("https://hook", T0 + timedelta(hours=48, minutes=20)) is None
    assert [(t, s) for t, s, _ in enviados] == [("El job diario no corrió", "alta"), ("El job diario volvió a correr", "info")]
