"""Azure Repos para las solicitudes (plan 15, A6): el API de Azure DevOps simulado, nunca el real."""

import base64
import json
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import conftest  # noqa: E402,F401

import pytest  # noqa: E402

from app.dominios.activos import golden_paths  # noqa: E402
from app.services import azure_devops as ado  # noqa: E402
from app.services import github_app  # noqa: E402

REPO = "contoso/Plataforma/pos-infra"
BASE = "https://dev.azure.com/contoso/Plataforma/_apis/git/repositories/pos-infra"


class AdoFalso:
    """Responde como la REST de Azure DevOps y anota cada llamada."""

    def __init__(self, visibilidad="private", falla_pr=False, pr=None):
        self.llamadas, self.visibilidad, self.falla_pr = [], visibilidad, falla_pr
        self.pr = pr or {"status": "active", "lastMergeSourceCommit": {"commitId": "c2"}}

    def __call__(self, metodo, url, json=None, timeout=None, headers=None):
        self.llamadas.append((metodo, url.split("?")[0], json, headers))
        r = lambda codigo, cuerpo=None, texto="": SimpleNamespace(  # noqa: E731
            status_code=codigo, headers={"content-type": "application/json"}, content=b"x" if cuerpo is not None or texto else b"",
            json=lambda: cuerpo if cuerpo is not None else {"message": "no"}, text=texto)
        ruta = url.split("?")[0]
        if "/_apis/projects/" in ruta:
            return r(200, {"visibility": self.visibilidad})
        if ruta.endswith("/items") and metodo == "GET":
            return r(404) if "versionType=branch" in url else r(200, texto="module \"x\" {}\n")
        if ruta.endswith("/refs") and metodo == "GET":
            return r(200, {"value": [{"name": "refs/heads/main", "objectId": "b0"}]})
        if ruta.endswith("/pushes"):
            return r(201, {"commits": [{"commitId": "c1"}]})
        if ruta.endswith("/pullrequests"):
            return r(400, {"message": "TF401179: ya hay un PR"}) if self.falla_pr else r(201, {"pullRequestId": 42})
        if "/pullrequests/" in ruta:
            return r(200, self.pr)
        return r(201, {})


@pytest.fixture
def falso(monkeypatch):
    f = AdoFalso()
    monkeypatch.setattr(ado.requests, "request", f)
    monkeypatch.setattr(ado, "_token", lambda: "t")
    return f


def test_abre_el_pr_con_un_commit_sobre_la_rama_base(falso):
    numero, url, sha = ado.abrir_pr(REPO, "main", "feature/gp-1", "infra/terraform/gp_db_x.tf", "codigo", "feat: x", "cuerpo", exige_privado=True)
    assert (numero, sha) == (42, "c1") and url == "https://dev.azure.com/contoso/Plataforma/_git/pos-infra/pullrequest/42"
    empuje = next(j for m, u, j, _ in falso.llamadas if u.endswith("/pushes"))
    assert empuje["refUpdates"] == [{"name": "refs/heads/feature/gp-1", "oldObjectId": "0" * 40}] and empuje["commits"][0]["parents"] == ["b0"]
    assert base64.b64decode(empuje["commits"][0]["changes"][0]["newContent"]["content"]).decode() == "codigo"
    pr = next(j for m, u, j, _ in falso.llamadas if u.endswith("/pullrequests"))
    assert (pr["sourceRefName"], pr["targetRefName"]) == ("refs/heads/feature/gp-1", "refs/heads/main")
    assert all(h["Authorization"] == "Bearer t" for *_, h in falso.llamadas)  # identidad, nunca un PAT
    assert not any(m == "POST" and u.endswith("/refs") for m, u, *_ in falso.llamadas)


def test_si_el_pr_falla_borra_la_rama_y_un_proyecto_publico_no_recibe_nada(falso):
    falso.falla_pr = True
    with pytest.raises(github_app.ErrorGitHub, match="TF401179"):  # la misma familia de error que GitHub
        ado.abrir_pr(REPO, "main", "feature/gp-1", "f.tf", "c", "t", "b")
    borrado = next(j for m, u, j, _ in falso.llamadas if m == "POST" and u.endswith("/refs"))
    assert borrado == [{"name": "refs/heads/feature/gp-1", "oldObjectId": "c1", "newObjectId": "0" * 40}]
    falso.llamadas.clear()
    falso.visibilidad = "public"
    with pytest.raises(ado.ErrorAzureDevOps, match="no lo es"):
        ado.abrir_pr(REPO, "main", "feature/gp-2", "f.tf", "c", "t", "b", exige_privado=True)
    assert not any(m == "POST" for m, *_ in falso.llamadas)


def test_revisa_el_pr_y_publica_el_check_en_el_commit(falso):
    assert ado.revisar_pr(REPO, 42, "infra/terraform/gp_db_x.tf") == ("abierto", "c2", 'module "x" {}\n')
    falso.pr = {"status": "completed", "lastMergeSourceCommit": {"commitId": "c3"}}
    assert ado.revisar_pr(REPO, 42, "f.tf") == ("fusionado", "c3", None)
    ado.publicar_estado(REPO, "c2", False, "No cumple: región", "https://panel/#/activos/pedir")
    m, u, cuerpo, _ = falso.llamadas[-1]
    assert u == f"{BASE}/commits/c2/statuses" and cuerpo["state"] == "failed" and cuerpo["context"] == {"genre": "cloudops", "name": "guardrails"}


def test_el_proveedor_sale_del_formato_del_repositorio(monkeypatch):
    assert golden_paths.cliente(REPO) is ado and golden_paths.cliente("acme/nexpos") is github_app
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps({"pos": {"repo": REPO, "location": "eastus2"},
                                                    "mal": {"repo": "a/b/c/d", "location": "eastus2"}}))
    assert list(golden_paths.proyectos()) == ["pos"]  # cuatro segmentos no es ni GitHub ni Azure DevOps
