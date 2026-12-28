"""Corte por adeudo (megaplan cobro, fase 3): cargos del periodo, gracia,
suspensión con aprobación o automática, reactivación al pagar y aviso a la tienda."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.models.organization import Organization
from app.models.platform import PlatformAuditLog
from app.modules.suscripciones import corte, services
from app.modules.suscripciones.models import CANCELADO, CORTESIA, CargoSuscripcion
from app.services import suspension

HOY = date(2026, 12, 21)


@pytest.fixture(autouse=True)
def _entorno(monkeypatch):
    monkeypatch.setattr(services, "hoy_mx", lambda: HOY)
    monkeypatch.delenv("ATLAS_SUSPENSION_AUTOMATICA", raising=False)
    monkeypatch.delenv("ATLAS_DIAS_GRACIA", raising=False)


def _alta(db, org, superadmin, renovacion, **datos):
    sus, _ = services.guardar_suscripcion(
        db, org, {"plan": "START", "precio_mxn": Decimal("499"), "dia_corte": 20,
                  "fecha_inicio": date(2026, 10, 20), "proxima_renovacion": renovacion, **datos},
        superadmin.id, hoy=HOY)
    db.flush()
    return sus


def test_genera_el_cargo_del_periodo_una_sola_vez(db, org, superadmin):
    _alta(db, org, superadmin, date(2026, 12, 20))
    r1 = corte.revision_diaria(db, HOY)
    r2 = corte.revision_diaria(db, HOY)
    assert (r1.cargos_generados, r2.cargos_generados) == (1, 0)
    cargos = db.query(CargoSuscripcion).filter(CargoSuscripcion.organization_id == org.id).all()
    assert len(cargos) == 1 and cargos[0].vence_el == date(2026, 12, 20)


def test_no_genera_antes_de_la_renovacion(db, org, superadmin):
    _alta(db, org, superadmin, date(2026, 12, 28))
    assert corte.revision_diaria(db, HOY).cargos_generados == 0


def test_no_reabre_un_cargo_cancelado_a_mano(db, org, superadmin):
    sus = _alta(db, org, superadmin, date(2026, 12, 20))
    corte.revision_diaria(db, HOY)
    cargo = db.query(CargoSuscripcion).filter(CargoSuscripcion.organization_id == org.id).one()
    services.cancelar_cargo(db, cargo, superadmin.id, "cortesía de diciembre", hoy=HOY)
    corte.revision_diaria(db, HOY)
    db.refresh(cargo)
    assert cargo.estado == CANCELADO


def test_dentro_de_la_gracia_no_procede_suspender(db, org, superadmin):
    _alta(db, org, superadmin, date(2026, 12, 20))  # 1 día de atraso
    res = corte.revision_diaria(db, HOY)
    assert (res.en_gracia, res.por_suspender, res.suspendidas) == (1, 0, 0)
    fila = corte.fila_de(db, org, HOY)
    assert fila.situacion == corte.EN_GRACIA and fila.dias_atraso == 1
    assert fila.suspende_el == date(2026, 12, 26)


def test_pasada_la_gracia_queda_por_suspender_pero_no_se_suspende_sola(db, org, superadmin):
    _alta(db, org, superadmin, date(2026, 11, 20))  # 31 días
    res = corte.revision_diaria(db, HOY)
    assert (res.por_suspender, res.suspendidas) == (1, 0)
    db.refresh(org)
    assert org.status != suspension.SUSPENDIDA


def test_con_suspension_automatica_suspende_por_adeudo(db, org, superadmin, monkeypatch):
    monkeypatch.setenv("ATLAS_SUSPENSION_AUTOMATICA", "1")
    _alta(db, org, superadmin, date(2026, 11, 20))
    res = corte.revision_diaria(db, HOY)
    assert res.suspendidas == 1
    assert org.status == suspension.SUSPENDIDA
    assert org.suspension_origen == suspension.ORIGEN_ADEUDO
    assert "20/11/2026" in org.suspension_motivo
    db.flush()
    fila = db.query(PlatformAuditLog).filter(PlatformAuditLog.action == "SUSPEND_ORGANIZATION").order_by(PlatformAuditLog.id.desc()).first()
    assert '"automatico": true' in fila.payload
    # repetir no vuelve a suspender
    assert corte.revision_diaria(db, HOY).suspendidas == 0


def test_los_dias_de_gracia_se_configuran(db, org, superadmin, monkeypatch):
    _alta(db, org, superadmin, date(2026, 12, 18))  # 3 días
    assert corte.fila_de(db, org, HOY).situacion == corte.EN_GRACIA
    monkeypatch.setenv("ATLAS_DIAS_GRACIA", "2")
    assert corte.fila_de(db, org, HOY).situacion == corte.POR_SUSPENDER


@pytest.mark.parametrize("datos", [{"estado": CORTESIA}, {"precio_mxn": Decimal("0")}])
def test_cortesia_y_precio_cero_nunca_se_suspenden(db, org, superadmin, monkeypatch, datos):
    monkeypatch.setenv("ATLAS_SUSPENSION_AUTOMATICA", "1")
    _alta(db, org, superadmin, date(2026, 10, 20), **datos)
    res = corte.revision_diaria(db, HOY)
    assert (res.cargos_generados, res.suspendidas, res.por_suspender) == (0, 0, 0)
    assert org.status != suspension.SUSPENDIDA


def _cargo_mas_viejo(db, org):
    return (db.query(CargoSuscripcion).filter(CargoSuscripcion.organization_id == org.id)
            .order_by(CargoSuscripcion.periodo_desde).first())


def test_pagar_reactiva_a_la_suspendida_por_adeudo(client, db, org, superadmin, auth_superadmin, auth_cajero_a, monkeypatch):
    monkeypatch.setenv("ATLAS_SUSPENSION_AUTOMATICA", "1")
    _alta(db, org, superadmin, date(2026, 11, 20))
    corte.revision_diaria(db, HOY)
    db.flush()
    assert client.get("/api/announcements/active", headers=auth_cajero_a).status_code == 403
    cargo = _cargo_mas_viejo(db, org)
    r = client.post(f"/api/platform/suscripciones/cargos/{cargo.id}/pagos",
                    json={"importe": "499.00", "metodo": "transferencia"}, headers=auth_superadmin)
    assert r.status_code == 201, r.text
    db.refresh(org)
    assert org.status == "ACTIVE" and org.suspension_origen is None
    assert client.get("/api/announcements/active", headers=auth_cajero_a).status_code == 200


def test_pagar_un_mes_no_reactiva_si_el_siguiente_ya_paso_la_gracia(client, db, org, superadmin, auth_superadmin, monkeypatch):
    monkeypatch.setenv("ATLAS_SUSPENSION_AUTOMATICA", "1")
    _alta(db, org, superadmin, date(2026, 10, 20))  # debe octubre y noviembre (31 días) y diciembre
    corte.revision_diaria(db, HOY)
    db.flush()
    cargo = _cargo_mas_viejo(db, org)
    client.post(f"/api/platform/suscripciones/cargos/{cargo.id}/pagos",
                json={"importe": "499.00", "metodo": "efectivo"}, headers=auth_superadmin)
    db.refresh(org)
    assert org.status == suspension.SUSPENDIDA


def test_pago_parcial_no_reactiva(client, db, org, superadmin, auth_superadmin, monkeypatch):
    monkeypatch.setenv("ATLAS_SUSPENSION_AUTOMATICA", "1")
    _alta(db, org, superadmin, date(2026, 11, 20))
    corte.revision_diaria(db, HOY)
    db.flush()
    cargo = _cargo_mas_viejo(db, org)
    client.post(f"/api/platform/suscripciones/cargos/{cargo.id}/pagos",
                json={"importe": "100.00", "metodo": "efectivo"}, headers=auth_superadmin)
    db.refresh(org)
    assert org.status == suspension.SUSPENDIDA


def test_pagar_no_reactiva_una_suspension_manual_por_otro_motivo(client, db, org, superadmin, auth_superadmin):
    """Suspendida a mano cuando NO debía nada: el pago posterior no la abre."""
    _alta(db, org, superadmin, date(2026, 12, 28))
    r = client.post(f"/api/platform/organizations/{org.id}/suspend", json={"motivo": "Revisión"}, headers=auth_superadmin)
    assert r.json()["suspension_origen"] == suspension.ORIGEN_MANUAL
    sus = services.obtener(db, org.id)
    cargo, _ = services.generar_cargo(db, sus, superadmin.id, hoy=HOY)
    db.flush()
    client.post(f"/api/platform/suscripciones/cargos/{cargo.id}/pagos",
                json={"importe": "499.00", "metodo": "efectivo"}, headers=auth_superadmin)
    db.refresh(org)
    assert org.status == suspension.SUSPENDIDA


def test_suspender_a_mano_a_quien_debe_cuenta_como_adeudo(client, db, org, superadmin, auth_superadmin):
    _alta(db, org, superadmin, date(2026, 11, 20))
    r = client.post(f"/api/platform/organizations/{org.id}/suspend", json={"motivo": "Adeudo"}, headers=auth_superadmin)
    assert r.json()["suspension_origen"] == suspension.ORIGEN_ADEUDO


def test_tablero_y_suspender_con_un_toque(client, db, org, superadmin, auth_superadmin, auth_admin):
    _alta(db, org, superadmin, date(2026, 11, 20))
    r = client.post("/api/platform/suscripciones/corte/revisar", headers=auth_superadmin)
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert cuerpo["cargos_generados"] == 2 and cuerpo["por_suspender"] == 1  # noviembre y diciembre
    assert cuerpo["dias_de_gracia"] == 5 and cuerpo["suspension_automatica"] is False
    item = cuerpo["items"][0]
    assert item["situacion"] == "por_suspender" and item["dias_atraso"] == 31 and item["saldo_vencido"] == "998.00"

    assert client.post(f"/api/platform/organizations/{org.id}/suspender-por-adeudo", headers=auth_admin).status_code == 403
    r = client.post(f"/api/platform/organizations/{org.id}/suspender-por-adeudo", headers=auth_superadmin)
    assert r.status_code == 200, r.text
    db.refresh(org)
    assert org.status == suspension.SUSPENDIDA and org.suspension_origen == suspension.ORIGEN_ADEUDO
    # ya suspendida: no se repite
    assert client.post(f"/api/platform/organizations/{org.id}/suspender-por-adeudo", headers=auth_superadmin).status_code == 409
    assert client.get("/api/platform/suscripciones/corte", headers=auth_superadmin).json()["items"][0]["situacion"] == "suspendida"


def test_suspender_por_adeudo_exige_adeudo(client, db, org, superadmin, auth_superadmin):
    _alta(db, org, superadmin, date(2026, 12, 28))
    assert client.post(f"/api/platform/organizations/{org.id}/suspender-por-adeudo", headers=auth_superadmin).status_code == 409


def test_aviso_vencida_lo_ven_todos_con_la_fecha_de_corte(client, db, org, superadmin, auth_admin, auth_cajero_a):
    _alta(db, org, superadmin, date(2026, 12, 20))
    for auth in (auth_admin, auth_cajero_a):
        cuerpo = client.get("/api/suscripcion/aviso", headers=auth).json()
        assert cuerpo["nivel"] == "vencida"
        assert "20/12/2026" in cuerpo["mensaje"] and "26/12/2026" in cuerpo["mensaje"]


def test_aviso_por_vencer_solo_al_admin(client, db, org, superadmin, auth_admin, auth_cajero_a):
    _alta(db, org, superadmin, date(2026, 12, 24))
    assert client.get("/api/suscripcion/aviso", headers=auth_admin).json()["nivel"] == "por_vencer"
    assert client.get("/api/suscripcion/aviso", headers=auth_cajero_a).json()["nivel"] is None


def test_sin_suscripcion_o_al_corriente_no_hay_aviso(client, db, org, superadmin, auth_admin):
    assert client.get("/api/suscripcion/aviso", headers=auth_admin).json()["nivel"] is None
    _alta(db, org, superadmin, date(2027, 1, 20))
    assert client.get("/api/suscripcion/aviso", headers=auth_admin).json()["nivel"] is None


# ───────────── Fase 4: prórroga, resumen de cobranza y alerta de víspera ─────────────

def _alertas(db, org):
    from app.models.platform import PlatformAlert
    return db.query(PlatformAlert).filter(
        PlatformAlert.organization_id == org.id, PlatformAlert.kind == corte.ALERTA_CORTE,
    ).order_by(PlatformAlert.id).all()


def test_prorroga_detiene_el_por_suspender_hasta_su_fecha(db, org, superadmin):
    _alta(db, org, superadmin, date(2026, 11, 20))  # 31 días de atraso
    assert corte.fila_de(db, org, HOY).situacion == corte.POR_SUSPENDER
    fila = corte.dar_prorroga(db, org, date(2026, 12, 28), superadmin.id, HOY)
    assert (fila.situacion, fila.suspende_el) == (corte.EN_PRORROGA, date(2026, 12, 29))
    assert corte.fila_de(db, org, date(2026, 12, 28)).situacion == corte.EN_PRORROGA
    assert corte.fila_de(db, org, date(2026, 12, 29)).situacion == corte.POR_SUSPENDER
    aviso = corte.aviso_para_tienda(db, org, es_admin=False, hoy=HOY)
    assert aviso["nivel"] == "vencida" and "prórroga hasta el 28/12/2026" in aviso["mensaje"]


def test_prorroga_no_suspende_sola_aunque_este_encendida(db, org, superadmin, monkeypatch):
    monkeypatch.setenv("ATLAS_SUSPENSION_AUTOMATICA", "1")
    _alta(db, org, superadmin, date(2026, 11, 20))
    corte.dar_prorroga(db, org, date(2026, 12, 28), superadmin.id, HOY)
    res = corte.revision_diaria(db, HOY)
    assert (res.suspendidas, res.en_prorroga) == (0, 1) and org.status != suspension.SUSPENDIDA
    assert corte.revision_diaria(db, date(2026, 12, 29)).suspendidas == 1


def test_prorroga_reactiva_a_la_suspendida_por_adeudo(db, org, superadmin):
    _alta(db, org, superadmin, date(2026, 11, 20))
    corte.suspender_por_adeudo(db, corte.fila_de(db, org, HOY), superadmin.id, automatico=False)
    assert org.status == suspension.SUSPENDIDA
    fila = corte.dar_prorroga(db, org, date(2026, 12, 26), superadmin.id, HOY)
    assert org.status == suspension.ACTIVA and fila.situacion == corte.EN_PRORROGA


def test_prorroga_valida_fechas_y_que_haya_adeudo(db, org, superadmin):
    _alta(db, org, superadmin, date(2026, 12, 28))  # al corriente
    with pytest.raises(services.ErrorSuscripcion):
        corte.dar_prorroga(db, org, date(2026, 12, 30), superadmin.id, HOY)
    sus = services.obtener(db, org.id)
    sus.proxima_renovacion = date(2026, 11, 20)
    db.flush()
    for mala in (HOY - timedelta(days=1), HOY + timedelta(days=corte.MAX_DIAS_PRORROGA + 1)):
        with pytest.raises(services.ErrorSuscripcion):
            corte.dar_prorroga(db, org, mala, superadmin.id, HOY)


def test_prorroga_se_suelta_al_ponerse_al_corriente_y_al_suspender(db, org, superadmin):
    sus = _alta(db, org, superadmin, date(2026, 12, 10))
    corte.revision_diaria(db, HOY)
    corte.dar_prorroga(db, org, date(2027, 1, 15), superadmin.id, HOY)
    cargo = db.query(CargoSuscripcion).filter(CargoSuscripcion.organization_id == org.id).one()
    services.registrar_pago(db, cargo, superadmin.id, importe=Decimal("499"), metodo="transferencia", hoy=HOY)
    corte.reactivar_si_ya_pago(db, org, superadmin.id, HOY)
    assert sus.prorroga_hasta is None

    sus.proxima_renovacion = date(2026, 11, 20)
    db.flush()
    corte.dar_prorroga(db, org, date(2026, 12, 30), superadmin.id, HOY)
    corte.suspender_por_adeudo(db, corte.fila_de(db, org, HOY), superadmin.id, automatico=False)
    assert sus.prorroga_hasta is None and org.status == suspension.SUSPENDIDA


def test_alerta_la_vispera_una_sola_vez_y_se_resuelve_al_pagar(db, org, superadmin):
    _alta(db, org, superadmin, date(2026, 12, 20))  # procede suspender el 26
    assert corte.revision_diaria(db, HOY).avisos == 0
    vispera = date(2026, 12, 25)
    assert corte.revision_diaria(db, vispera).avisos == 1
    assert corte.revision_diaria(db, vispera).avisos == 0
    (alerta,) = _alertas(db, org)
    assert "procede suspender" in alerta.title and alerta.resolved_at is None

    cargo = db.query(CargoSuscripcion).filter(CargoSuscripcion.organization_id == org.id).one()
    services.registrar_pago(db, cargo, superadmin.id, importe=Decimal("499"), metodo="efectivo", hoy=vispera)
    db.flush()
    corte.revision_diaria(db, vispera)
    assert _alertas(db, org)[0].resolved_at is not None


def test_alerta_nueva_si_la_prorroga_mueve_la_fecha(db, org, superadmin, monkeypatch):
    monkeypatch.setenv("ATLAS_SUSPENSION_AUTOMATICA", "1")
    _alta(db, org, superadmin, date(2026, 12, 20))
    corte.revision_diaria(db, date(2026, 12, 25))
    corte.dar_prorroga(db, org, date(2026, 12, 30), superadmin.id, date(2026, 12, 25))
    assert corte.revision_diaria(db, date(2026, 12, 30)).avisos == 1
    vieja, nueva = _alertas(db, org)
    assert vieja.resolved_at is not None and nueva.resolved_at is None
    assert "se suspende sola" in nueva.title


def test_resumen_de_cobranza(db, org, superadmin):
    _alta(db, org, superadmin, date(2026, 12, 24))  # vence en 3 días
    filas = corte.tablero(db, HOY)
    r = corte.resumen(db, filas, HOY)
    assert r["vence_esta_semana"] == {"tiendas": 1, "monto": "499.00"}
    assert r["vencido"]["tiendas"] == 0 and r["cobrado_este_mes"] == "0.00"
    assert [f.organizacion.id for f in corte.proximas_a_vencer(filas, HOY)] == [org.id]

    despues = date(2026, 12, 29)  # ya venció, 5 días: mañana procede suspender
    corte.revision_diaria(db, despues)
    r = corte.resumen(db, corte.tablero(db, despues), despues)
    assert r["vencido"] == {"tiendas": 1, "monto": "499.00"} and r["proceden_manana"] == 1
    assert r["vence_esta_semana"]["tiendas"] == 0

    cargo = db.query(CargoSuscripcion).filter(CargoSuscripcion.organization_id == org.id).one()
    services.registrar_pago(db, cargo, superadmin.id, importe=Decimal("499"), metodo="efectivo", hoy=despues)
    db.flush()
    r = corte.resumen(db, corte.tablero(db, despues), despues)
    assert r["cobrado_este_mes"] == "499.00" and r["vencido"]["tiendas"] == 0


def test_api_prorroga_y_tablero(client, db, org, superadmin, auth_superadmin):
    _alta(db, org, superadmin, date(2026, 11, 20))
    db.commit()
    r = client.put(f"/api/platform/organizations/{org.id}/suscripcion/prorroga",
                   json={"hasta": "2026-12-28"}, headers=auth_superadmin)
    assert r.status_code == 200 and r.json()["situacion"] == "en_prorroga"
    t = client.get("/api/platform/suscripciones/corte", headers=auth_superadmin).json()
    (item,) = [i for i in t["items"] if i["organization_id"] == org.id]
    assert item["prorroga_hasta"] == "2026-12-28" and t["resumen"]["vencido"]["tiendas"] >= 1
    r = client.put(f"/api/platform/organizations/{org.id}/suscripcion/prorroga",
                   json={"hasta": None}, headers=auth_superadmin)
    assert r.json()["situacion"] == "por_suspender"
    r = client.put(f"/api/platform/organizations/{org.id}/suscripcion/prorroga",
                   json={"hasta": "2020-01-01"}, headers=auth_superadmin)
    assert r.status_code == 422


def test_quien_debe_dos_meses_tiene_dos_cargos(db, org, superadmin):
    _alta(db, org, superadmin, date(2026, 11, 20))  # nov y dic ya empezaron
    assert corte.revision_diaria(db, HOY).cargos_generados == 2
    assert corte.revision_diaria(db, HOY).cargos_generados == 0
    fila = corte.fila_de(db, org, HOY)
    assert (fila.saldo_vencido, fila.vencido_desde) == (Decimal("998.00"), date(2026, 11, 20))


def test_a_la_suspendida_no_se_le_acumulan_meses(db, org, superadmin):
    _alta(db, org, superadmin, date(2026, 11, 20))
    corte.suspender_por_adeudo(db, corte.fila_de(db, org, HOY), superadmin.id, automatico=False)
    assert corte.revision_diaria(db, HOY).cargos_generados == 1
    assert corte.revision_diaria(db, date(2027, 2, 21)).cargos_generados == 0
