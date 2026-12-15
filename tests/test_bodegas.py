"""`/api/bodegas` (fase 1): entradas de proveedor y salidas con autorización.

Regla que se vigila: la existencia SOLO se mueve al aplicar una entrada o al
aprobar una salida, una sola vez, y deja kardex con el folio del documento.
Diseño: docs/superpowers/specs/2026-12-03-bodegas-design.md.
"""
from decimal import Decimal

import pytest

from app.models.inventory import InventoryMovement, MovementType, StockOnHand
from app.models.modules import Module, OrganizationModule
from app.models.organization import Branch, BranchType, Organization
from app.models.users import Role
from conftest import _auth_header, _make_product, _make_user

# require_module es candado también para el admin (hueco 7, RBAC.md §5).
pytestmark = pytest.mark.usefixtures("modulos_de_tienda")


def _habilitar(db, org, key="logistics"):
    if db.query(Module).filter(Module.key == key).first() is None:
        db.add(Module(key=key, name=key))
        db.flush()
    if db.query(OrganizationModule).filter_by(organization_id=org.id, module_key=key).first() is None:
        db.add(OrganizationModule(organization_id=org.id, module_key=key, is_enabled=True))
    db.commit()


def _h(user, org):
    return {**_auth_header(user), "X-Organization-ID": str(org.id)}


@pytest.fixture()
def bodega(db, org):
    b = Branch(name="Bodega Central", branch_type=BranchType.WAREHOUSE, can_sell=False,
               is_active=True, organization_id=org.id)
    db.add(b)
    db.flush()
    return b


@pytest.fixture()
def escena(db, org, bodega, branch_a, hq_branch):
    """Bodega con 10 vestidos, su bodeguero y su gerente; un admin de oficina."""
    _habilitar(db, org)
    _, v = _make_product(db, org, "Vestido", "VES-01", Decimal("900"), [(bodega.id, True)])
    _, sin_stock = _make_product(db, org, "Blusa", "BLU-01", Decimal("400"))
    db.query(StockOnHand).filter_by(variant_id=v.id, branch_id=bodega.id).one().qty_on_hand = Decimal("10")
    e = {
        "v": v, "sin_stock": sin_stock, "bodega": bodega,
        "bodeguero": _make_user(db, org, bodega, "bodeguero_t", Role.BODEGUERO),
        "gerente": _make_user(db, org, bodega, "gerente_bod_t", Role.GERENTE),
        "gerente2": _make_user(db, org, bodega, "gerente_bod2_t", Role.GERENTE),
        "ajeno": _make_user(db, org, branch_a, "bodeguero_a_t", Role.BODEGUERO),
        "admin": _make_user(db, org, hq_branch, "admin_bod_t", Role.ADMINISTRADOR),
        "cajero": _make_user(db, org, branch_a, "cajero_bod_t", Role.CAJERO),
    }
    db.commit()
    return e


def _hay(db, variant, branch):
    db.expire_all()
    s = db.query(StockOnHand).filter_by(variant_id=variant.id, branch_id=branch.id).first()
    return Decimal(s.qty_on_hand) if s else None


def _crear(client, org, user, tipo, lineas, **extra):
    return client.post("/api/bodegas/movimientos", headers=_h(user, org),
                       json={"tipo": tipo, "lineas": lineas, **extra})


def _salida(client, org, e, cantidad=3, user=None, tipo="MERMA"):
    r = _crear(client, org, user or e["bodeguero"], tipo,
               [{"variant_id": e["v"].id, "cantidad": cantidad}], motivo="Prenda rota")
    assert r.status_code == 201, r.text
    return r.json()


def _accion(client, org, user, mov, accion, json=None):
    return client.post(f"/api/bodegas/movimientos/{mov['id']}/{accion}", headers=_h(user, org), json=json)


# ── Acceso ───────────────────────────────────────────────────────────────────
def test_sin_modulo_el_bodeguero_no_entra(client, db, org, bodega):
    u = _make_user(db, org, bodega, "bod_sin_modulo", Role.BODEGUERO)
    db.commit()
    assert client.get("/api/bodegas/ubicaciones", headers=_h(u, org)).status_code == 403


def test_el_cajero_no_entra(client, org, escena):
    for ruta in ("/api/bodegas/ubicaciones", "/api/bodegas/existencias", "/api/bodegas/movimientos",
                 "/api/bodegas/pendientes"):
        assert client.get(ruta, headers=_h(escena["cajero"], org)).status_code == 403, ruta
    assert _crear(client, org, escena["cajero"], "MERMA", []).status_code == 403


def test_ubicaciones_segun_rol(client, org, escena):
    propias = client.get("/api/bodegas/ubicaciones", headers=_h(escena["bodeguero"], org)).json()
    assert [u["nombre"] for u in propias] == ["Bodega Central"]
    assert propias[0]["tipo"] == "WAREHOUSE" and propias[0]["vende"] is False
    todas = client.get("/api/bodegas/ubicaciones", headers=_h(escena["admin"], org)).json()
    assert {"Bodega Central", "Sucursal A", "HQ"} <= {u["nombre"] for u in todas}


def test_el_bodeguero_solo_opera_su_ubicacion(client, org, escena, branch_a):
    e = escena
    r = client.get(f"/api/bodegas/existencias?branch_id={branch_a.id}", headers=_h(e["bodeguero"], org))
    assert r.status_code == 403
    r = _crear(client, org, e["bodeguero"], "MERMA", [], branch_id=branch_a.id, motivo="x")
    assert r.status_code == 403
    mov = _salida(client, org, e)
    # El bodeguero de otra sucursal ni lo ve ni lo toca.
    assert client.get(f"/api/bodegas/movimientos/{mov['id']}", headers=_h(e["ajeno"], org)).status_code == 404
    assert _accion(client, org, e["ajeno"], mov, "solicitar").status_code == 404
    assert client.get("/api/bodegas/movimientos", headers=_h(e["ajeno"], org)).json()["total"] == 0


def test_otra_organizacion_no_ve_el_documento(client, db, org, escena):
    mov = _salida(client, org, escena)
    otra = Organization(name="Otra", status="ACTIVE")
    db.add(otra)
    db.flush()
    suc = Branch(name="X", branch_type=BranchType.STORE, can_sell=True, is_active=True, organization_id=otra.id)
    db.add(suc)
    db.flush()
    intruso = _make_user(db, otra, suc, "admin_otra_org", Role.ADMINISTRADOR)
    _habilitar(db, otra)    # con el módulo, para que el 404 venga del aislamiento y no del candado
    r = client.get(f"/api/bodegas/movimientos/{mov['id']}", headers=_h(intruso, otra))
    assert r.status_code == 404


# ── Existencias ──────────────────────────────────────────────────────────────
def test_existencias_sin_costos_y_con_busqueda(client, org, escena):
    e = escena
    r = client.get("/api/bodegas/existencias", headers=_h(e["bodeguero"], org)).json()
    assert r["total"] == 1
    fila = r["items"][0]
    assert (fila["sku"], fila["existencia"], fila["apartado"], fila["disponible"]) == ("VES-01", "10", "0", "10")
    assert not {"costo", "cost", "precio", "price"} & set(fila)
    # `todas` busca en el catálogo aunque ahí nunca haya existido.
    r = client.get("/api/bodegas/existencias?todas=true&q=BLU", headers=_h(e["bodeguero"], org)).json()
    assert [(f["sku"], f["existencia"]) for f in r["items"]] == [("BLU-01", "0")]


# ── Borradores ───────────────────────────────────────────────────────────────
def test_folios_consecutivos_por_organizacion(client, org, escena):
    a, b = _salida(client, org, escena), _salida(client, org, escena)
    assert (a["folio"], b["folio"]) == ("BOD-000001", "BOD-000002")
    assert a["estado"] == "BORRADOR" and a["ubicacion"] == "Bodega Central"


def test_validaciones_del_borrador(client, org, escena):
    e = escena
    assert _crear(client, org, e["bodeguero"], "INVENTADO", []).status_code == 422
    r = _crear(client, org, e["bodeguero"], "INTERNO", [])   # bodega de tienda: fase 3
    assert r.status_code == 422 and "siguiente versión" in r.json()["detail"]
    r = _crear(client, org, e["bodeguero"], "MERMA", [{"variant_id": e["v"].id, "cantidad": 0}])
    assert r.status_code == 422
    r = _crear(client, org, e["bodeguero"], "MERMA", [{"variant_id": "no-existe", "cantidad": 1}])
    assert r.status_code == 422 and "catálogo" in r.json()["detail"]
    # Renglones repetidos se suman.
    r = _crear(client, org, e["bodeguero"], "MERMA", [
        {"variant_id": e["v"].id, "cantidad": 1}, {"variant_id": e["v"].id, "cantidad": 2}], motivo="x")
    assert r.json()["renglones"] == 1 and r.json()["piezas"] == "3"


def test_editar_y_cancelar_solo_en_borrador(client, db, org, escena):
    e = escena
    mov = _salida(client, org, e, cantidad=1)
    r = client.put(f"/api/bodegas/movimientos/{mov['id']}", headers=_h(e["bodeguero"], org),
                   json={"motivo": "Mancha", "lineas": [{"variant_id": e["v"].id, "cantidad": 4}]})
    assert r.status_code == 200 and r.json()["motivo"] == "Mancha" and r.json()["piezas"] == "4"
    assert _accion(client, org, e["bodeguero"], mov, "solicitar").status_code == 200
    r = client.put(f"/api/bodegas/movimientos/{mov['id']}", headers=_h(e["bodeguero"], org), json={"motivo": "z"})
    assert r.status_code == 409
    assert client.delete(f"/api/bodegas/movimientos/{mov['id']}", headers=_h(e["bodeguero"], org)).status_code == 409
    otro = _salida(client, org, e, cantidad=1)
    r = client.delete(f"/api/bodegas/movimientos/{otro['id']}", headers=_h(e["bodeguero"], org))
    assert r.status_code == 200 and r.json()["estado"] == "CANCELADA"
    assert _hay(db, e["v"], e["bodega"]) == Decimal("10")


# ── Entrada de proveedor ─────────────────────────────────────────────────────
def test_entrada_suma_una_sola_vez_y_deja_kardex(client, db, org, escena):
    e = escena
    r = _crear(client, org, e["bodeguero"], "ENTRADA_PROVEEDOR", [
        {"variant_id": e["v"].id, "cantidad": 5},
        {"variant_id": e["sin_stock"].id, "cantidad": 2},
    ], proveedor="Textiles MX")
    assert r.status_code == 201, r.text
    mov = r.json()
    assert _hay(db, e["v"], e["bodega"]) == Decimal("10")   # el borrador no mueve nada
    r = _accion(client, org, e["bodeguero"], mov, "aplicar")
    assert r.status_code == 200 and r.json()["estado"] == "APLICADA", r.text
    assert _hay(db, e["v"], e["bodega"]) == Decimal("15")
    assert _hay(db, e["sin_stock"], e["bodega"]) == Decimal("2")   # la fila se creó
    kardex = db.query(InventoryMovement).filter_by(reference=mov["folio"]).all()
    assert len(kardex) == 2
    assert {k.movement_type for k in kardex} == {MovementType.ADJUSTMENT_IN}
    assert all("Textiles MX" in k.notes and k.branch_id == e["bodega"].id for k in kardex)
    # Aplicar otra vez no duplica.
    assert _accion(client, org, e["bodeguero"], mov, "aplicar").status_code == 409
    assert _hay(db, e["v"], e["bodega"]) == Decimal("15")


def test_entrada_vacia_no_se_aplica(client, org, escena):
    mov = _crear(client, org, escena["bodeguero"], "ENTRADA_PROVEEDOR", []).json()
    assert _accion(client, org, escena["bodeguero"], mov, "aplicar").status_code == 422


def test_el_costo_lo_captura_y_lo_ve_solo_oficina(client, org, escena):
    e = escena
    linea = [{"variant_id": e["v"].id, "cantidad": 1, "costo_unitario": 350}]
    del_bodeguero = _crear(client, org, e["bodeguero"], "ENTRADA_PROVEEDOR", linea).json()
    assert del_bodeguero["lineas"][0]["costo_unitario"] is None
    del_admin = _crear(client, org, e["admin"], "ENTRADA_PROVEEDOR", linea, branch_id=e["bodega"].id).json()
    assert del_admin["lineas"][0]["costo_unitario"] == "350"
    visto = client.get(f"/api/bodegas/movimientos/{del_admin['id']}", headers=_h(e["bodeguero"], org)).json()
    assert visto["lineas"][0]["costo_unitario"] is None
    # Si el bodeguero guarda ese borrador, el costo de oficina se conserva.
    r = client.put(f"/api/bodegas/movimientos/{del_admin['id']}", headers=_h(e["bodeguero"], org),
                   json={"lineas": [{"variant_id": e["v"].id, "cantidad": 2}]})
    assert r.status_code == 200 and r.json()["lineas"][0]["costo_unitario"] is None
    otra_vez = client.get(f"/api/bodegas/movimientos/{del_admin['id']}", headers=_h(e["admin"], org)).json()
    assert (otra_vez["lineas"][0]["cantidad"], otra_vez["lineas"][0]["costo_unitario"]) == ("2", "350")


# ── Salidas con autorización ─────────────────────────────────────────────────
def test_una_salida_no_se_aplica_directo(client, db, org, escena):
    mov = _salida(client, org, escena)
    assert _accion(client, org, escena["admin"], mov, "aplicar").status_code == 409
    assert _hay(db, escena["v"], escena["bodega"]) == Decimal("10")


def test_solicitar_exige_motivo_y_renglones(client, org, escena):
    e = escena
    sin_motivo = _crear(client, org, e["bodeguero"], "MERMA", [{"variant_id": e["v"].id, "cantidad": 1}]).json()
    r = _accion(client, org, e["bodeguero"], sin_motivo, "solicitar")
    assert r.status_code == 422 and "motivo" in r.json()["detail"]
    vacia = _crear(client, org, e["bodeguero"], "MERMA", [], motivo="x").json()
    assert _accion(client, org, e["bodeguero"], vacia, "solicitar").status_code == 422


def test_pendiente_no_descuenta_pero_aparta(client, db, org, escena):
    e = escena
    a = _salida(client, org, e, cantidad=7)
    r = _accion(client, org, e["bodeguero"], a, "solicitar")
    assert r.status_code == 200 and r.json()["estado"] == "PENDIENTE"
    assert _hay(db, e["v"], e["bodega"]) == Decimal("10")
    fila = client.get("/api/bodegas/existencias", headers=_h(e["bodeguero"], org)).json()["items"][0]
    assert (fila["existencia"], fila["apartado"], fila["disponible"]) == ("10", "7", "3")
    # Otro documento no puede tomar lo apartado.
    b = _salida(client, org, e, cantidad=4)
    r = _accion(client, org, e["bodeguero"], b, "solicitar")
    assert r.status_code == 422 and "pides 4 y hay 3" in r.json()["detail"]
    assert client.get("/api/bodegas/pendientes", headers=_h(e["admin"], org)).json()["salidas_por_aprobar"] == 1
    assert client.get("/api/bodegas/pendientes", headers=_h(e["bodeguero"], org)).json()["salidas_por_aprobar"] == 0


def test_aprobar_descuenta_una_sola_vez(client, db, org, escena):
    e = escena
    mov = _salida(client, org, e, cantidad=3, tipo="USO_INTERNO")
    _accion(client, org, e["bodeguero"], mov, "solicitar")
    r = _accion(client, org, e["gerente"], mov, "aprobar", json={"nota": "ok"})
    assert r.status_code == 200 and r.json()["estado"] == "APROBADA", r.text
    assert r.json()["resuelto_por"] == "gerente_bod_t" and r.json()["nota_resolucion"] == "ok"
    assert _hay(db, e["v"], e["bodega"]) == Decimal("7")
    k = db.query(InventoryMovement).filter_by(reference=mov["folio"]).one()
    assert k.movement_type == MovementType.ADJUSTMENT_OUT and k.qty_change == Decimal("-3")
    assert (k.qty_before, k.qty_after) == (Decimal("10"), Decimal("7"))
    assert k.notes == "Uso interno · Prenda rota" and k.user_id == e["gerente"].id
    assert _accion(client, org, e["gerente"], mov, "aprobar").status_code == 409
    assert _accion(client, org, e["gerente"], mov, "rechazar", json={"nota": "tarde"}).status_code == 409
    assert _hay(db, e["v"], e["bodega"]) == Decimal("7")


def test_rechazar_pide_nota_y_libera_lo_apartado(client, db, org, escena):
    e = escena
    mov = _salida(client, org, e, cantidad=8)
    _accion(client, org, e["bodeguero"], mov, "solicitar")
    assert _accion(client, org, e["admin"], mov, "rechazar", json={"nota": "  "}).status_code == 422
    r = _accion(client, org, e["admin"], mov, "rechazar", json={"nota": "No procede"})
    assert r.status_code == 200 and r.json()["estado"] == "RECHAZADA"
    assert _hay(db, e["v"], e["bodega"]) == Decimal("10")
    fila = client.get("/api/bodegas/existencias", headers=_h(e["bodeguero"], org)).json()["items"][0]
    assert fila["apartado"] == "0"


def test_quien_autoriza(client, db, org, escena, branch_a):
    e = escena
    mov = _salida(client, org, e)
    _accion(client, org, e["bodeguero"], mov, "solicitar")
    # El bodeguero no autoriza ni rechaza.
    assert _accion(client, org, e["bodeguero"], mov, "aprobar").status_code == 403
    assert _accion(client, org, e["bodeguero"], mov, "rechazar", json={"nota": "x"}).status_code == 403
    # El gerente no autoriza lo que él capturó; otro gerente de la sucursal sí.
    propia = _salida(client, org, e, cantidad=1, user=e["gerente"])
    _accion(client, org, e["gerente"], propia, "solicitar")
    r = _accion(client, org, e["gerente"], propia, "aprobar")
    assert r.status_code == 403 and "capturaste" in r.json()["detail"]
    assert _accion(client, org, e["gerente2"], propia, "aprobar").status_code == 200
    # El gerente de otra sucursal no llega al documento.
    forastero = _make_user(db, org, branch_a, "gerente_a_bod_t", Role.GERENTE)
    db.commit()
    assert _accion(client, org, forastero, mov, "aprobar").status_code == 404
    # El admin sí autoriza lo propio.
    suya = _salida(client, org, e, cantidad=1, user=e["admin"])
    assert suya["branch_id"] == e["admin"].branch_id   # sin elegir, cae en su sucursal
    del_admin = _crear(client, org, e["admin"], "MERMA", [{"variant_id": e["v"].id, "cantidad": 1}],
                       motivo="Rota", branch_id=e["bodega"].id).json()
    _accion(client, org, e["admin"], del_admin, "solicitar")
    assert _accion(client, org, e["admin"], del_admin, "aprobar").status_code == 200


def test_si_ya_no_alcanza_aprobar_rebota_y_nada_cambia(client, db, org, escena):
    e = escena
    mov = _salida(client, org, e, cantidad=6)
    _accion(client, org, e["bodeguero"], mov, "solicitar")
    # Mientras esperaba autorización, la existencia bajó por otro camino (una venta).
    db.query(StockOnHand).filter_by(variant_id=e["v"].id, branch_id=e["bodega"].id).one().qty_on_hand = Decimal("4")
    db.commit()
    r = _accion(client, org, e["admin"], mov, "aprobar")
    assert r.status_code == 409 and "quedan 4 y el documento pide 6" in r.json()["detail"]
    assert _hay(db, e["v"], e["bodega"]) == Decimal("4")
    assert db.query(InventoryMovement).filter_by(reference=mov["folio"]).count() == 0
    visto = client.get(f"/api/bodegas/movimientos/{mov['id']}", headers=_h(e["admin"], org)).json()
    assert visto["estado"] == "PENDIENTE" and visto["lineas"][0]["existencia"] == "4"


# ── Listado ──────────────────────────────────────────────────────────────────
def test_listado_filtra_por_tipo_y_estado(client, org, escena):
    e = escena
    a = _salida(client, org, e, cantidad=1)
    _salida(client, org, e, cantidad=1, tipo="DEVOLUCION_PROVEEDOR")
    _accion(client, org, e["bodeguero"], a, "solicitar")
    h = _h(e["bodeguero"], org)
    assert client.get("/api/bodegas/movimientos", headers=h).json()["total"] == 2
    r = client.get("/api/bodegas/movimientos?tipo=MERMA", headers=h).json()
    assert [m["folio"] for m in r["items"]] == [a["folio"]]
    r = client.get("/api/bodegas/movimientos?estado=BORRADOR", headers=h).json()
    assert [m["tipo"] for m in r["items"]] == ["DEVOLUCION_PROVEEDOR"]
    assert client.get("/api/bodegas/movimientos?desde=2099-01-01", headers=h).json()["total"] == 0
    # El admin ve los de todas las ubicaciones sin elegir.
    assert client.get("/api/bodegas/movimientos", headers=_h(e["admin"], org)).json()["total"] == 2
