"""Plataforma, fase 4 (2026-12-15): una sola regla de venta y el día de México.

Las cifras de plataforma (tablero, salud, alertas, pivotes) salen de
`app/services/metricas_plataforma.py`: misma regla que los reportes de la
tienda. Antes contaban «todo lo que no está cancelado» (cotizaciones y pedidos
incluidos) y cortaban el día a la medianoche UTC (18:00 en México).
"""
import json
from datetime import datetime, timedelta, timezone

from app.models.organization import Organization
from app.models.platform import PlatformAlert
from app.models.sales import DocumentStatus, DocumentType
from app.services import metricas_plataforma as mp
from tests.test_metricas_ventas import _cliente, _devolucion, _fiada, _v, _venta


def _sembrar(db, org, branch_a, cajero_a, products_setup):
    """Hoy: 100 cobrada, 50 fiada, una devolución de 30; ruido que no es venta."""
    var = _v(products_setup)
    v = _venta(db, org, branch_a, cajero_a, var, "100")
    _fiada(db, org, branch_a, cajero_a, var, _cliente(db, org), "50")
    _devolucion(db, org, branch_a, cajero_a, v, "30")
    # No son venta: cotización, pedido pendiente sin cliente, cancelada.
    _venta(db, org, branch_a, cajero_a, var, "1000", status=DocumentStatus.PENDING,
           doc_type=DocumentType.QUOTE, pagado="0")
    _venta(db, org, branch_a, cajero_a, var, "2000", status=DocumentStatus.PENDING, pagado="0")
    _venta(db, org, branch_a, cajero_a, var, "4000", status=DocumentStatus.CANCELLED)


def test_regla_de_plataforma_igual_a_la_tienda(db, org, branch_a, cajero_a, products_setup):
    _sembrar(db, org, branch_a, cajero_a, products_setup)
    neta, tickets = mp.neta_por_org(db, mp.periodo_ultimos(1))[org.id]
    assert (neta, tickets) == (120.0, 2)  # 100 + 50 − 30


def test_tablero_salud_y_lideres_usan_la_regla(client, db, org, branch_a, cajero_a, products_setup,
                                               auth_superadmin):
    _sembrar(db, org, branch_a, cajero_a, products_setup)
    k = client.get("/api/platform/stats/kpis-extended?range=7d", headers=auth_superadmin).json()
    assert k["revenue"]["total"] == 120.0
    assert k["sales_count"]["total"] == 2
    assert len(k["revenue"]["spark"]) == 7 and k["revenue"]["spark"][-1] == 120.0

    top = client.get("/api/platform/stats/top-tenants", headers=auth_superadmin).json()
    assert [(t["id"], t["revenue"], t["transactions"]) for t in top] == [(org.id, 120.0, 2)]

    fila = next(r for r in client.get("/api/platform/health/matrix", headers=auth_superadmin).json()
                if r["organization_id"] == org.id)
    assert (fila["revenue_7d"], fila["sales_count_7d"], fila["days_since_last_sale"]) == (120.0, 2, 0)

    suc = client.get("/api/platform/stats/top-branches", headers=auth_superadmin).json()
    assert suc[0]["revenue_30d"] == 120.0


def test_la_venta_de_la_noche_es_del_dia_de_mexico(client, db, org, branch_a, cajero_a, products_setup,
                                                   auth_superadmin):
    ayer = mp.hoy_mx() - timedelta(days=1)
    # 20:00 de México = 02:00 UTC del día siguiente: antes caía en "hoy".
    _venta(db, org, branch_a, cajero_a, _v(products_setup), "80", dia=ayer, hora=20)
    puntos = client.get("/api/platform/stats/trends-multi?range=7d", headers=auth_superadmin).json()["points"]
    por_fecha = {p["date"]: p["revenue"] for p in puntos}
    assert por_fecha[ayer.isoformat()] == 80.0
    assert por_fecha[mp.hoy_mx().isoformat()] == 0.0


def test_limites_utc_son_medianoche_de_mexico():
    p = mp.Periodo(mp.hoy_mx(), mp.hoy_mx())
    a, b = mp.limites_utc(p)
    assert b - a == timedelta(days=1)
    assert a.astimezone(mp.hoy_mx.__globals__["MX"]).hour == 0


def test_rutas_muertas_ya_no_existen(client, auth_superadmin):
    for url in ("/api/platform/stats/global", "/api/platform/stats/trends",
                "/api/platform/stats/industry-distribution", "/api/platform/stats/tenant-size-distribution",
                "/api/platform/stats/branch-distribution", "/api/platform/control-tower/sales-now"):
        assert client.get(url, headers=auth_superadmin).status_code == 404, url


def test_escaneo_de_alertas_no_pierde_las_ya_creadas(client, db, org, branch_a, cajero_a, products_setup,
                                                    auth_superadmin):
    """Una alerta repetida ya no deshace las que el mismo escaneo insertó antes."""
    var = _v(products_setup)
    otra = Organization(name="Otra", status="ACTIVE")
    db.add(otra)
    db.flush()
    from app.models.organization import Branch, BranchType
    b2 = Branch(name="B2", branch_type=BranchType.STORE, can_sell=True, is_active=True, organization_id=otra.id)
    db.add(b2)
    db.flush()
    hace5 = mp.hoy_mx() - timedelta(days=5)
    _venta(db, org, branch_a, cajero_a, var, "100", dia=hace5)   # promedio > 0 y nada en 24 h
    _venta(db, otra, b2, cajero_a, var, "100", dia=hace5)
    # La segunda organización ya tiene su alerta de esta hora: choca al final.
    hora = datetime.utcnow().replace(minute=0, second=0, microsecond=0)
    db.add(PlatformAlert(organization_id=otra.id, severity="warning", kind="no_sales_24h",
                         title="ya estaba", detail=json.dumps({}), first_seen=hora))
    db.commit()
    r = client.post("/api/platform/alerts/scan", headers=auth_superadmin)
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.query(PlatformAlert).filter(PlatformAlert.organization_id == org.id,
                                          PlatformAlert.kind == "no_sales_24h").count() == 1
