"""`/api/bodegas` (fase 2): traspasos con tránsito, recepción y diferencias, y
la bitácora del día.

Regla que se vigila: las piezas nunca se duplican ni se pierden sin dejar
rastro. Enviar las saca del origen; recibir mete al destino lo contado (sin
pasar de lo enviado); lo que no cuadra no es de nadie hasta que oficina lo
resuelve. Diseño: docs/superpowers/specs/2026-12-03-bodegas-design.md §4.
"""
from decimal import Decimal

import pytest

from app.models.inventory import InventoryMovement, MovementType
from app.models.users import Role
from conftest import _make_user
from test_bodegas import _accion, _crear, _h, _hay, bodega, escena  # noqa: F401  (fixtures)


@pytest.fixture()
def t(db, org, escena, branch_a):
    """La escena de bodega + quien recibe en la tienda A."""
    escena["tienda"] = branch_a
    escena["de_tienda"] = _make_user(db, org, branch_a, "bodeguero_tienda_t", Role.BODEGUERO)
    escena["gerente_tienda"] = _make_user(db, org, branch_a, "gerente_tienda_t", Role.GERENTE)
    db.commit()
    return escena


def _traspaso(client, org, e, cantidad=4, user=None, destino="tienda"):
    r = _crear(client, org, user or e["bodeguero"], "TRASPASO",
               [{"variant_id": e["v"].id, "cantidad": cantidad}],
               destino_branch_id=e[destino].id if destino else None)
    assert r.status_code == 201, r.text
    return r.json()


def _enviado(client, org, e, cantidad=4):
    mov = _traspaso(client, org, e, cantidad)
    r = _accion(client, org, e["bodeguero"], mov, "enviar")
    assert r.status_code == 200, r.text
    return r.json()


def _recibir(client, org, user, mov, cantidad=None):
    cuerpo = None if cantidad is None else {
        "lineas": [{"linea_id": mov["lineas"][0]["id"], "cantidad_recibida": cantidad}]}
    return _accion(client, org, user, mov, "recibir", cuerpo)


def _resolver(client, org, user, mov, como, nota=None):
    return _accion(client, org, user, mov, "resolver",
                   {"lineas": [{"linea_id": mov["lineas"][0]["id"], "resolucion": como}], "nota": nota})


# ── Borrador y destino ───────────────────────────────────────────────────────
def test_el_destino_debe_ser_otra_ubicacion_de_la_organizacion(client, org, t):
    mismo = _crear(client, org, t["bodeguero"], "TRASPASO", [], destino_branch_id=t["bodega"].id)
    assert mismo.status_code == 422
    ajeno = _crear(client, org, t["bodeguero"], "TRASPASO", [], destino_branch_id=999999)
    assert ajeno.status_code == 404
    destinos = client.get("/api/bodegas/destinos", headers=_h(t["bodeguero"], org)).json()
    assert {t["bodega"].id, t["tienda"].id} <= {d["id"] for d in destinos}


def test_sin_destino_no_se_envia_y_se_puede_elegir_despues(client, org, t):
    mov = _traspaso(client, org, t, destino=None)
    assert _accion(client, org, t["bodeguero"], mov, "enviar").status_code == 422
    r = client.put(f"/api/bodegas/movimientos/{mov['id']}", headers=_h(t["bodeguero"], org),
                   json={"destino_branch_id": t["tienda"].id})
    assert r.status_code == 200 and r.json()["destino"] == t["tienda"].name
    assert _accion(client, org, t["bodeguero"], mov, "enviar").status_code == 200


def test_el_borrador_no_lo_ve_el_destino(client, org, t):
    mov = _traspaso(client, org, t)
    r = client.get(f"/api/bodegas/movimientos/{mov['id']}", headers=_h(t["de_tienda"], org))
    assert r.status_code == 404


# ── Enviar ───────────────────────────────────────────────────────────────────
def test_enviar_saca_del_origen_y_no_entra_al_destino(client, db, org, t):
    mov = _enviado(client, org, t, 4)
    assert mov["estado"] == "EN_TRANSITO"
    assert _hay(db, t["v"], t["bodega"]) == Decimal("6")
    assert _hay(db, t["v"], t["tienda"]) in (None, Decimal("0"))
    k = db.query(InventoryMovement).filter_by(reference=mov["folio"]).all()
    assert [(m.movement_type, m.qty_change, m.branch_id) for m in k] == [
        (MovementType.TRANSFER_OUT, Decimal("-4"), t["bodega"].id)]
    # Enviar otra vez no descuenta dos veces.
    assert _accion(client, org, t["bodeguero"], mov, "enviar").status_code == 409
    assert _hay(db, t["v"], t["bodega"]) == Decimal("6")


def test_no_se_envia_mas_de_lo_disponible_ni_lo_apartado(client, db, org, t):
    de_mas = _traspaso(client, org, t, 11)
    assert _accion(client, org, t["bodeguero"], de_mas, "enviar").status_code == 422
    salida = _crear(client, org, t["bodeguero"], "MERMA", [{"variant_id": t["v"].id, "cantidad": 8}],
                    motivo="Rotas").json()
    assert _accion(client, org, t["bodeguero"], salida, "solicitar").status_code == 200
    mov = _traspaso(client, org, t, 3)   # hay 10, 8 apartadas: solo 2 libres
    r = _accion(client, org, t["bodeguero"], mov, "enviar")
    assert r.status_code == 422 and "2 disponibles" in r.json()["detail"]
    assert _hay(db, t["v"], t["bodega"]) == Decimal("10")


def test_solo_el_origen_envia_y_en_transito_no_se_cancela(client, org, t):
    mov = _traspaso(client, org, t)
    # El de la tienda ni lo ve; el cajero no entra al módulo.
    assert _accion(client, org, t["de_tienda"], mov, "enviar").status_code == 404
    assert _accion(client, org, t["cajero"], mov, "enviar").status_code == 403
    _accion(client, org, t["bodeguero"], mov, "enviar")
    r = client.delete(f"/api/bodegas/movimientos/{mov['id']}", headers=_h(t["bodeguero"], org))
    assert r.status_code == 409


# ── Recibir ──────────────────────────────────────────────────────────────────
def test_recibir_completo_entra_al_destino_una_sola_vez(client, db, org, t):
    mov = _enviado(client, org, t, 4)
    # El origen no puede recibir por el destino.
    assert _recibir(client, org, t["bodeguero"], mov).status_code == 403
    r = _recibir(client, org, t["de_tienda"], mov)
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert cuerpo["estado"] == "RECIBIDO" and cuerpo["recibido_por"]
    assert cuerpo["lineas"][0]["cantidad_recibida"] == "4"
    assert _hay(db, t["v"], t["tienda"]) == Decimal("4")
    assert _recibir(client, org, t["de_tienda"], mov).status_code == 409
    assert _hay(db, t["v"], t["tienda"]) == Decimal("4")
    assert _hay(db, t["v"], t["bodega"]) == Decimal("6")


def test_por_recibir_y_contadores(client, org, t):
    mov = _enviado(client, org, t, 4)
    lista = client.get("/api/bodegas/movimientos?por_recibir=true", headers=_h(t["de_tienda"], org)).json()
    assert [m["id"] for m in lista["items"]] == [mov["id"]]
    assert client.get("/api/bodegas/pendientes", headers=_h(t["de_tienda"], org)).json()["por_recibir"] == 1
    # Al origen no le toca recibirlo, pero sí lo ve en su historial.
    assert client.get("/api/bodegas/pendientes", headers=_h(t["bodeguero"], org)).json()["por_recibir"] == 0
    assert client.get("/api/bodegas/pendientes", headers=_h(t["admin"], org)).json()["por_recibir"] == 1
    historial = client.get("/api/bodegas/movimientos", headers=_h(t["de_tienda"], org)).json()
    assert mov["id"] in [m["id"] for m in historial["items"]]


def test_faltante_deja_diferencia_y_solo_entra_lo_contado(client, db, org, t):
    mov = _enviado(client, org, t, 4)
    r = _recibir(client, org, t["de_tienda"], mov, 3)
    assert r.json()["estado"] == "CON_DIFERENCIA"
    assert _hay(db, t["v"], t["tienda"]) == Decimal("3")
    assert _hay(db, t["v"], t["bodega"]) == Decimal("6")   # la pieza que falta no es de nadie
    assert client.get("/api/bodegas/pendientes", headers=_h(t["admin"], org)).json()["diferencias_por_resolver"] == 1
    bandeja = client.get("/api/bodegas/movimientos?por_autorizar=true", headers=_h(t["admin"], org)).json()
    assert [m["estado"] for m in bandeja["items"]] == ["CON_DIFERENCIA"]


# ── Resolver ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("como,en_bodega,en_tienda", [
    ("MERMA", "6", "3"),          # se da de baja
    ("REGRESO", "7", "3"),        # nunca salió: vuelve al origen
    ("ERROR_CONTEO", "6", "4"),   # sí llegó: entra al destino
])
def test_resolver_un_faltante(client, db, org, t, como, en_bodega, en_tienda):
    mov = _enviado(client, org, t, 4)
    _recibir(client, org, t["de_tienda"], mov, 3)
    # El bodeguero no resuelve; una resolución de sobrante no aplica a un faltante.
    assert _resolver(client, org, t["de_tienda"], mov, como).status_code == 403
    assert _resolver(client, org, t["admin"], mov, "RECHAZO").status_code == 422
    r = _resolver(client, org, t["gerente_tienda"], mov, como, nota="Revisado")
    assert r.status_code == 200, r.text
    assert r.json()["estado"] == "RECIBIDO" and r.json()["lineas"][0]["resolucion"] == como
    assert _hay(db, t["v"], t["bodega"]) == Decimal(en_bodega)
    assert _hay(db, t["v"], t["tienda"]) == Decimal(en_tienda)
    # Resolver dos veces no mueve dos veces.
    assert _resolver(client, org, t["admin"], mov, como).status_code == 409
    assert _hay(db, t["v"], t["bodega"]) == Decimal(en_bodega)


def test_sobrante_no_entra_hasta_resolverse(client, db, org, t):
    mov = _enviado(client, org, t, 4)
    _recibir(client, org, t["de_tienda"], mov, 5)
    assert _hay(db, t["v"], t["tienda"]) == Decimal("4")   # solo lo enviado
    assert _resolver(client, org, t["admin"], mov, "MERMA").status_code == 422
    assert _resolver(client, org, t["admin"], mov, "ERROR_CONTEO").status_code == 200
    assert _hay(db, t["v"], t["tienda"]) == Decimal("5")
    assert _hay(db, t["v"], t["bodega"]) == Decimal("5")   # salió una más de lo anotado


def test_sobrante_rechazado_no_mueve_nada(client, db, org, t):
    mov = _enviado(client, org, t, 4)
    _recibir(client, org, t["de_tienda"], mov, 5)
    assert _resolver(client, org, t["admin"], mov, "RECHAZO").status_code == 200
    assert (_hay(db, t["v"], t["bodega"]), _hay(db, t["v"], t["tienda"])) == (Decimal("6"), Decimal("4"))


def test_sobrante_sin_existencia_en_el_origen_rebota(client, db, org, t):
    mov = _enviado(client, org, t, 10)                # el origen queda en 0
    _recibir(client, org, t["de_tienda"], mov, 11)
    r = _resolver(client, org, t["admin"], mov, "ERROR_CONTEO")
    assert r.status_code == 409
    assert _hay(db, t["v"], t["tienda"]) == Decimal("10")


# ── Bitácora del día ─────────────────────────────────────────────────────────
def test_bitacora_arma_las_tarjetas_del_dia(client, org, t):
    mov = _enviado(client, org, t, 4)
    _recibir(client, org, t["de_tienda"], mov, 3)
    entrada = _crear(client, org, t["bodeguero"], "ENTRADA_PROVEEDOR",
                     [{"variant_id": t["v"].id, "cantidad": 5}], proveedor="Calzado MX").json()
    _accion(client, org, t["bodeguero"], entrada, "aplicar")
    borrador = _traspaso(client, org, t, 1)           # sin enviar: no aparece

    b = client.get("/api/bodegas/bitacora", headers=_h(t["bodeguero"], org)).json()
    assert b["ubicacion"] == t["bodega"].name
    assert (b["total_entradas"], b["total_salidas"]) == ("5", "4")
    por_clave = {x["clave"]: x for x in b["tarjetas"]}
    tienda = por_clave[f"sucursal:{t['tienda'].id}"]
    assert tienda["titulo"] == t["tienda"].name and tienda["total_salidas"] == "4" and not tienda["entradas"]
    persona = por_clave[f"persona:{t['bodeguero'].id}"]
    assert persona["total_entradas"] == "5" and "Calzado MX" in persona["entradas"][0]["concepto"]
    assert borrador["folio"] not in str(b)

    # Vista desde la tienda: le entró lo que contó.
    bt = client.get("/api/bodegas/bitacora", headers=_h(t["de_tienda"], org)).json()
    assert (bt["total_entradas"], bt["total_salidas"]) == ("3", "0")
    assert bt["tarjetas"][0]["clave"] == f"sucursal:{t['bodega'].id}"
    # Otro día: vacía. Otra ubicación: no es suya.
    assert client.get("/api/bodegas/bitacora?fecha=2020-01-01", headers=_h(t["bodeguero"], org)).json()["tarjetas"] == []
    assert client.get(f"/api/bodegas/bitacora?branch_id={t['tienda'].id}",
                      headers=_h(t["bodeguero"], org)).status_code == 403


def test_bitacora_cuenta_el_regreso_al_origen(client, org, t):
    mov = _enviado(client, org, t, 4)
    _recibir(client, org, t["de_tienda"], mov, 3)
    _resolver(client, org, t["admin"], mov, "REGRESO")
    b = client.get("/api/bodegas/bitacora", headers=_h(t["bodeguero"], org)).json()
    assert (b["total_entradas"], b["total_salidas"]) == ("1", "4")
