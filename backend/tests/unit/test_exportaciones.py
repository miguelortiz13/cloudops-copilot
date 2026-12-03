"""Costos desde las exportaciones FOCUS de Cost Management (plan 15, A3). Ni Azure ni Blob Storage de verdad."""

import gzip
import os
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import conftest  # noqa: E402,F401

import pytest  # noqa: E402

from app.providers.azure import exportaciones as ex  # noqa: E402
from app.providers.azure.provider import AzureProvider  # noqa: E402
from app.providers.base import ProveedorError  # noqa: E402

S1, S2, OTRA = "11111111-aaaa-4000-8000-000000000001", "22222222-bbbb-4000-8000-000000000002", "99999999-cccc-4000-8000-000000000009"
HOY = date.today()
CABECERA = "ChargePeriodStart,SubAccountId,ResourceId,ServiceName,BilledCost,EffectiveCost,BillingCurrency\n"


def fila(dia, sub, recurso, servicio, facturado, efectivo=None):
    return f"{dia.isoformat()}T00:00:00Z,/subscriptions/{sub},{recurso},{servicio},{facturado},{efectivo if efectivo is not None else facturado},USD\n"


def test_suma_por_dia_recurso_y_servicio_solo_de_las_suscripciones_pedidas():
    rid = f"/subscriptions/{S1}/resourceGroups/RG/providers/Microsoft.Web/sites/API"
    texto = CABECERA + fila(HOY, S1, rid, "App Service", "1.5", "1.2") + fila(HOY, S1, rid.lower(), "App Service", "0.5") \
        + fila(HOY, OTRA, "/x", "VM", "9") + fila(HOY - timedelta(days=40), S1, rid, "App Service", "7") + fila(HOY, S2, "", "Soporte", "3")
    sumas = ex.filas_focus(texto.splitlines(keepends=True), [S1, S2.upper()], HOY - timedelta(days=7))
    assert sumas[(HOY, S1, rid.lower(), "App Service")] == (Decimal("2.0"), Decimal("1.7"), "USD")  # mismas mayúsculas o no
    assert sumas[(HOY, S2, "", "Soporte")][0] == Decimal("3")  # cargo sin recurso
    assert len(sumas) == 2  # ni la suscripción ajena ni lo de antes de la ventana


def test_de_cada_mes_solo_la_ejecucion_mas_reciente_y_nada_antes_de_la_ventana():
    t = lambda h: datetime(2026, 12, 2, h)  # noqa: E731
    blobs = [("costos/20261201-20261231/run-a/part_0_0001.csv.gz", t(1)), ("costos/20261201-20261231/run-a/manifest.json", t(1)),
             ("costos/20261201-20261231/run-b/part_0_0001.csv.gz", t(5)), ("costos/20261201-20261231/run-b/part_0_0002.csv.gz", t(5)),
             ("costos/20261101-20261130/run-c/part_0_0001.csv", t(2)), ("costos/20260901-20260930/run-d/part_0_0001.csv", t(3))]
    assert ex.ultimas_ejecuciones(blobs, date(2026, 11, 20)) == [
        "costos/20261201-20261231/run-b/part_0_0001.csv.gz", "costos/20261201-20261231/run-b/part_0_0002.csv.gz",
        "costos/20261101-20261130/run-c/part_0_0001.csv"]


class BlobFalso:
    """Responde como la REST de Blob Storage: listado XML (en dos páginas) y el contenido de cada parte."""

    def __init__(self, partes, codigo=200):
        self.partes, self.codigo, self.pedidos = partes, codigo, []

    def get(self, url, params=None, timeout=None, headers=None):
        self.pedidos.append((url, params, headers))
        if self.codigo != 200:
            return SimpleNamespace(status_code=self.codigo, text="AuthorizationPermissionMismatch", content=b"")
        if params and params.get("comp") == "list":
            nombres = sorted(self.partes)
            pagina, siguiente = (nombres[:1], "m1") if "marker" not in params else (nombres[1:], "")
            blobs = "".join(f"<Blob><Name>{n}</Name><Properties><Last-Modified>Wed, 02 Dec 2026 05:00:00 GMT</Last-Modified></Properties></Blob>"
                            for n in pagina)
            return SimpleNamespace(status_code=200, content=f"<EnumerationResults><Blobs>{blobs}</Blobs><NextMarker>{siguiente}</NextMarker>"
                                                            f"</EnumerationResults>".encode())
        nombre = url.split("/costos-cont/", 1)[1]
        return SimpleNamespace(status_code=200, content=self.partes[nombre])


def credencial():
    return SimpleNamespace(get_token=lambda alcance: SimpleNamespace(token="t"))


def test_lee_las_partes_comprimidas_con_la_identidad_y_suma_entre_partes():
    mes = f"{HOY:%Y%m}01-{HOY:%Y%m}28"
    a = (CABECERA + fila(HOY, S1, "/r/a", "Storage", "1")).encode()
    b = gzip.compress((CABECERA + fila(HOY, S1, "/r/a", "Storage", "2")).encode())
    blob = BlobFalso({f"exp/{mes}/run/part_1.csv": a, f"exp/{mes}/run/part_2.csv.gz": b})
    lector = ex.ExportacionesFocus("https://cuenta.blob.core.windows.net/costos-cont/exp", credencial(), sesion=blob)
    assert lector.leer([S1], HOY - timedelta(days=7)) == {(HOY, S1, "/r/a", "Storage"): (Decimal("3"), Decimal("3"), "USD")}
    assert blob.pedidos[0][2]["Authorization"] == "Bearer t" and blob.pedidos[0][1]["prefix"] == "exp/"


def test_sin_permiso_o_url_que_no_es_de_blob_storage_lo_explica():
    with pytest.raises(ValueError):
        ex.ExportacionesFocus("http://evil.example/x", credencial())
    lector = ex.ExportacionesFocus("https://cuenta.blob.core.windows.net/costos-cont/exp", credencial(), sesion=BlobFalso({}, 403))
    with pytest.raises(ex.ErrorExportacion, match="Storage Blob Data Reader"):
        lector.leer([S1], HOY)


def test_el_proveedor_cubre_todas_las_suscripciones_con_la_exportacion():
    falso = SimpleNamespace(leer=lambda subs, desde: {(HOY, S1, f"/subscriptions/{S1}/x", "VM"): (Decimal("2"), Decimal("1.5"), "USD")})
    p = AzureProvider(None, None, None, exportaciones=falso, espera_reintento=0)
    r = p.costos_diarios([f"azure:sub/{S1}", f"azure:sub/{S2}"], 7)
    assert r.cobertura.cubiertas == [f"azure:sub/{S1}", f"azure:sub/{S2}"] and not r.cobertura.fallidas  # S2 sin gasto, no fallida
    assert [(f.resource_uid, f.billed_cost, f.effective_cost) for f in r.filas] == [(f"azure:/subscriptions/{S1}/x", Decimal("2"), Decimal("1.5"))]

    def rota(subs, desde):
        raise ex.ErrorExportacion("Blob Storage respondió 403")
    with pytest.raises(ProveedorError, match="exportaciones de costos"):
        AzureProvider(None, None, None, exportaciones=SimpleNamespace(leer=rota)).costos_diarios([f"azure:sub/{S1}"], 7)
