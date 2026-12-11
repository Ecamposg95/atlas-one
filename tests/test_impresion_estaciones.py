"""Centro de impresión: estaciones (una por computadora) y su papel.

Se prueba el CONTRATO y el ALCANCE: quién configura qué computadora, que el JSON
guardado se valide, y que las etiquetas tomen el papel de la computadora.
"""
import base64

from app.modules.impresion.models import EstacionImpresion
from app.models.organization import Organization
from tests.test_labels_api import _h, tienda  # noqa: F401  (fixture)

PC1 = "3f2b8c1e-0000-4000-8000-00000000c001"
PC2 = "3f2b8c1e-0000-4000-8000-00000000c002"


def _hd(auth, org, device=PC1):
    return {**_h(auth, org), "X-Device-ID": device}


ETIQUETAS_102 = {"rol": "etiquetas", "cola": "ZebraEtiquetas",
                 "papel_etiqueta": {"ancho_mm": 102, "alto_mm": 51, "dpi": 203, "dx": 8}}
TICKETS = {"rol": "tickets", "cola": "TM-T88VI", "papel_ticket": {"ancho_mm": 80}}


def test_sin_configurar_es_null(client, org, auth_cajero_a):
    r = client.get("/api/impresion/estacion", headers=_hd(auth_cajero_a, org))
    assert r.status_code == 200 and r.json() == {"estacion": None}


def test_sin_identificador_de_dispositivo_es_422(client, org, auth_cajero_a):
    for malo in ("", "no-storage", "x" * 80, "../../etc"):
        r = client.get("/api/impresion/estacion", headers={**_h(auth_cajero_a, org), "X-Device-ID": malo})
        assert r.status_code == 422, malo
        assert "identificador" in r.json()["detail"]


def test_la_cajera_configura_su_computadora(client, db, org, branch_a, auth_cajero_a):
    r = client.put("/api/impresion/estacion", headers=_hd(auth_cajero_a, org),
                   json={"nombre": " Caja 1 ", "impresoras": [ETIQUETAS_102, TICKETS]})
    assert r.status_code == 200, r.text
    est = r.json()
    assert est["nombre"] == "Caja 1"
    assert est["branch_id"] == branch_a.id and est["es_esta_computadora"] is True
    assert est["impresoras"][0]["papel_etiqueta"]["ancho_mm"] == 102
    assert est["impresoras"][1]["papel_ticket"] == {"ancho_mm": 80}
    # Volver a guardar actualiza, no duplica.
    client.put("/api/impresion/estacion", headers=_hd(auth_cajero_a, org),
               json={"nombre": "Caja 1", "impresoras": [TICKETS]})
    assert db.query(EstacionImpresion).filter_by(organization_id=org.id).count() == 1
    r = client.get("/api/impresion/estacion", headers=_hd(auth_cajero_a, org))
    assert [i["rol"] for i in r.json()["estacion"]["impresoras"]] == ["tickets"]


def test_validaciones(client, org, auth_cajero_a):
    malos = [
        {"impresoras": [ETIQUETAS_102, ETIQUETAS_102]},  # rol repetido
        {"impresoras": [{"rol": "etiquetas", "cola": "rm -rf /;"}]},  # cola que el agente rechaza
        {"impresoras": [{"rol": "etiquetas", "cola": "Z", "papel_etiqueta": {"ancho_mm": 500}}]},
        {"impresoras": [{"rol": "etiquetas", "cola": "Z", "papel_etiqueta": {"dpi": 600}}]},
        {"impresoras": [{"rol": "tickets", "cola": "T", "papel_ticket": {"ancho_mm": 76}}]},
        {"impresoras": [{"rol": "cocina", "cola": "K"}]},
        {"nombre": "x" * 81},
    ]
    for cuerpo in malos:
        r = client.put("/api/impresion/estacion", headers=_hd(auth_cajero_a, org), json=cuerpo)
        assert r.status_code == 422, cuerpo


def test_papel_por_omision_segun_rol(client, org, auth_cajero_a):
    r = client.put("/api/impresion/estacion", headers=_hd(auth_cajero_a, org),
                   json={"impresoras": [{"rol": "etiquetas", "cola": "Zebra"}]})
    papel = r.json()["impresoras"][0]["papel_etiqueta"]
    assert (papel["ancho_mm"], papel["alto_mm"], papel["dpi"], papel["medio"]) == (51, 25, 203, "gap")


def test_json_corrupto_se_descarta_sin_tumbar(client, db, org, branch_a, auth_cajero_a):
    db.add(EstacionImpresion(organization_id=org.id, device_id=PC1, branch_id=branch_a.id,
                             impresoras=[{"rol": "etiquetas", "cola": "Ok"}, {"rol": "???"}, "basura"]))
    db.commit()
    r = client.get("/api/impresion/estacion", headers=_hd(auth_cajero_a, org))
    assert r.status_code == 200
    assert [i["cola"] for i in r.json()["estacion"]["impresoras"]] == ["Ok"]


def test_alcance_de_la_oficina(client, db, org, branch_a, branch_b, auth_cajero_a, auth_gerente_a, auth_admin):
    # Una computadora en A (la configura la cajera) y otra en B.
    client.put("/api/impresion/estacion", headers=_hd(auth_cajero_a, org),
               json={"nombre": "Caja A", "impresoras": [TICKETS]})
    db.add(EstacionImpresion(organization_id=org.id, device_id=PC2, branch_id=branch_b.id, nombre="Caja B"))
    db.commit()
    otra = db.query(EstacionImpresion).filter_by(device_id=PC2).one()

    assert client.get("/api/impresion/estaciones", headers=_hd(auth_cajero_a, org)).status_code == 403
    r = client.get("/api/impresion/estaciones", headers=_hd(auth_gerente_a, org))
    assert [e["nombre"] for e in r.json()] == ["Caja A"]
    r = client.get("/api/impresion/estaciones", headers=_hd(auth_admin, org))
    assert sorted(e["nombre"] for e in r.json()) == ["Caja A", "Caja B"]

    # Gerente de A no toca la de B (404, no 403: no confirma que exista).
    r = client.put(f"/api/impresion/estaciones/{otra.id}", headers=_hd(auth_gerente_a, org),
                   json={"nombre": "Hackeada"})
    assert r.status_code == 404
    # La oficina sí, a distancia.
    r = client.put(f"/api/impresion/estaciones/{otra.id}", headers=_hd(auth_admin, org),
                   json={"nombre": "Caja B", "impresoras": [ETIQUETAS_102]})
    assert r.status_code == 200 and r.json()["es_esta_computadora"] is False
    assert client.delete(f"/api/impresion/estaciones/{otra.id}", headers=_hd(auth_cajero_a, org)).status_code == 403
    assert client.delete(f"/api/impresion/estaciones/{otra.id}", headers=_hd(auth_admin, org)).status_code == 204


def test_otra_organizacion_no_se_asoma(client, db, org, auth_admin):
    otra = Organization(name="Ajena", status="ACTIVE")
    db.add(otra)
    db.flush()
    ajena = EstacionImpresion(organization_id=otra.id, device_id=PC1, nombre="Ajena")
    db.add(ajena)
    db.commit()
    assert client.get("/api/impresion/estacion", headers=_hd(auth_admin, org)).json() == {"estacion": None}
    assert all(e["nombre"] != "Ajena" for e in client.get("/api/impresion/estaciones", headers=_hd(auth_admin, org)).json())
    r = client.put(f"/api/impresion/estaciones/{ajena.id}", headers=_hd(auth_admin, org), json={"nombre": "x"})
    assert r.status_code == 404


# ── Etiquetas con el papel de la computadora ────────────────────────────────
def test_etiquetas_toman_el_papel_de_la_computadora(client, tienda, org, auth_admin):
    _, variante = tienda["chamarra"]
    client.put("/api/impresion/estacion", headers=_hd(auth_admin, org), json={"impresoras": [ETIQUETAS_102]})

    r = client.post("/api/labels/preview", headers=_hd(auth_admin, org), json={"variant_id": variante.id})
    cuerpo = r.json()
    assert (cuerpo["width"], cuerpo["height"]) == (815, 408) and cuerpo["formato"] is None
    assert cuerpo["papel"]["dx"] == 8 and "^LH8,0" in cuerpo["zpl"]

    r = client.post("/api/labels/jobs", headers=_hd(auth_admin, org),
                    json={"items": [{"variant_id": variante.id, "copies": 2}]})
    zpl = base64.b64decode(r.json()["content_base64"]).decode()
    assert "^PW815" in zpl and "^PQ2" in zpl

    # Otra computadora sin configurar: la de siempre.
    r = client.post("/api/labels/preview", headers=_hd(auth_admin, org, PC2), json={"variant_id": variante.id})
    assert (r.json()["width"], r.json()["height"], r.json()["formato"]) == (408, 200, "51x25")

    # El papel explícito manda (pantalla de configuración antes de guardar).
    r = client.post("/api/labels/preview", headers=_hd(auth_admin, org),
                    json={"variant_id": variante.id, "papel": {"ancho_mm": 51, "alto_mm": 51}})
    assert (r.json()["height"], r.json()["formato"]) == (406, "51x51")


def test_papel_donde_no_cabe(client, db, tienda, org, auth_admin):
    _, variante = tienda["chamarra"]
    # Un Code 128 largo no cabe a lo ancho de un rollo de 20 mm.
    variante.barcode = "LV-CHAMARRA-SLIM-NEGRA-M"
    db.commit()
    chico = {"ancho_mm": 20, "alto_mm": 10}
    r = client.post("/api/labels/preview", headers=_hd(auth_admin, org),
                    json={"variant_id": variante.id, "papel": chico})
    assert r.status_code == 422 and ("no cabe" in r.json()["detail"] or "chica" in r.json()["detail"])
    r = client.post("/api/labels/jobs", headers=_hd(auth_admin, org),
                    json={"items": [{"variant_id": variante.id, "copies": 1}], "papel": chico})
    assert r.status_code == 200 and r.json()["labels"] == 0 and r.json()["skipped"]


def test_herramientas_de_calibracion(client, tienda, org, auth_cajero_a):
    papel = {"ancho_mm": 51, "alto_mm": 51, "dx": -4}
    h = _hd(auth_cajero_a, org)
    for herramienta, esperado in (("prueba", "^PQ1"), ("alineacion", "^GB408,406"), ("guardar_en_impresora", "^JUS")):
        r = client.post("/api/labels/calibracion", headers=h, json={"herramienta": herramienta, "papel": papel})
        assert r.status_code == 200, r.text
        zpl = base64.b64decode(r.json()["content_base64"]).decode()
        assert esperado in zpl and "^LH-4,0" in zpl
    r = client.post("/api/labels/calibracion", headers=h, json={"herramienta": "formatear"})
    assert r.status_code == 422
