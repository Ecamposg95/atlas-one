"""Regresiones de la auditoría funcional del backend (2026-09-22) — caja.

* A-3 `close-guided` no comparaba la sucursal: un GERENTE de A cerraba la caja
  de un cajero de B.
* M-3 `close-guided` solo aceptaba GERENTE: la dueña (ADMINISTRADOR) recibía
  403 al cerrar el turno de su cajera.
* A-4 `GET /cash/branch-summary?branch_id=` solo filtraba por organización: un
  GERENTE de A veía el corte consolidado de B.
* M-4 `PATCH /cash/sessions/{id}/opening-balance` tenía la misma fuga que A-3:
  un GERENTE de A reescribía el fondo inicial de una sesión de B.
"""
from decimal import Decimal

from app.models.cash import CashSession, CashSessionStatus
from app.models.users import Role
from conftest import _make_user


def _h(headers, org):
    return {**headers, "X-Organization-ID": str(org.id)}


def _abrir(db, org, branch, user, opening=Decimal("100")):
    s = CashSession(
        user_id=user.id, branch_id=branch.id, organization_id=org.id,
        opening_balance=opening, status=CashSessionStatus.OPEN,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


# ---------------------------------------------------------------- M-3
def test_m3_administrador_puede_cerrar_el_turno_de_su_cajera(
    client, db, org, branch_a, cajero_a, admin_user, auth_admin
):
    session = _abrir(db, org, branch_a, cajero_a)

    r = client.post(
        f"/api/cash/sessions/{session.id}/close-guided",
        json={"counted_cash": "100.00", "notes": "cierre remoto por la dueña"},
        headers=_h(auth_admin, org),
    )
    assert r.status_code == 200, r.text
    db.refresh(session)
    assert session.status == CashSessionStatus.CLOSED


# ---------------------------------------------------------------- A-3
def test_a3_gerente_no_cierra_la_caja_de_otra_sucursal(
    client, db, org, branch_a, branch_b, gerente_a, auth_gerente_a
):
    cajero_b = _make_user(db, org, branch_b, "cajero_b_reg_a3", Role.CAJERO)
    session_b = _abrir(db, org, branch_b, cajero_b, Decimal("50"))
    assert gerente_a.branch_id == branch_a.id

    r = client.post(
        f"/api/cash/sessions/{session_b.id}/close-guided",
        json={"counted_cash": "50.00", "notes": "cierre desde otra sucursal"},
        headers=_h(auth_gerente_a, org),
    )
    assert r.status_code == 403, r.text
    db.refresh(session_b)
    assert session_b.status == CashSessionStatus.OPEN


def test_a3_gerente_si_cierra_la_caja_de_su_propia_sucursal(
    client, db, org, branch_a, cajero_a, gerente_a, auth_gerente_a
):
    session_a = _abrir(db, org, branch_a, cajero_a, Decimal("50"))
    r = client.post(
        f"/api/cash/sessions/{session_a.id}/close-guided",
        json={"counted_cash": "50.00", "notes": "cierre del gerente de la sucursal"},
        headers=_h(auth_gerente_a, org),
    )
    assert r.status_code == 200, r.text
    db.refresh(session_a)
    assert session_a.status == CashSessionStatus.CLOSED


def test_a3_el_cajero_sigue_cerrando_su_propio_turno(
    client, db, org, branch_a, cajero_a, auth_cajero_a
):
    session = _abrir(db, org, branch_a, cajero_a, Decimal("50"))
    r = client.post(
        f"/api/cash/sessions/{session.id}/close-guided",
        json={"counted_cash": "50.00", "notes": "cierre propio"},
        headers=_h(auth_cajero_a, org),
    )
    assert r.status_code == 200, r.text


# ---------------------------------------------------------------- A-4
def test_a4_gerente_no_ve_el_corte_de_otra_sucursal(
    client, db, org, branch_a, branch_b, gerente_a, auth_gerente_a
):
    cajero_b = _make_user(db, org, branch_b, "cajero_b_reg_a4", Role.CAJERO)
    _abrir(db, org, branch_b, cajero_b, Decimal("200"))

    r = client.get("/api/cash/branch-summary", params={"branch_id": branch_b.id},
                   headers=_h(auth_gerente_a, org))
    assert r.status_code == 403, r.text


def test_a4_gerente_si_ve_el_corte_de_la_suya(
    client, db, org, branch_a, cajero_a, gerente_a, auth_gerente_a
):
    _abrir(db, org, branch_a, cajero_a, Decimal("200"))
    r = client.get("/api/cash/branch-summary", params={"branch_id": branch_a.id},
                   headers=_h(auth_gerente_a, org))
    assert r.status_code == 200, r.text
    assert r.json()["branch_id"] == branch_a.id


def test_a4_admin_sigue_consolidando_cualquier_sucursal(
    client, db, org, branch_b, admin_user, auth_admin
):
    cajero_b = _make_user(db, org, branch_b, "cajero_b_reg_a4b", Role.CAJERO)
    _abrir(db, org, branch_b, cajero_b, Decimal("200"))
    r = client.get("/api/cash/branch-summary", params={"branch_id": branch_b.id},
                   headers=_h(auth_admin, org))
    assert r.status_code == 200, r.text
    assert r.json()["branch_id"] == branch_b.id


# ---------------------------------------------------------------- M-4
_CORRECCION = {"opening_balance": "777.00", "reason": "Fondo capturado mal al abrir"}


def test_m4_gerente_no_corrige_el_fondo_de_otra_sucursal(
    client, db, org, branch_a, branch_b, gerente_a, auth_gerente_a
):
    cajero_b = _make_user(db, org, branch_b, "cajero_b_reg_m4", Role.CAJERO)
    session_b = _abrir(db, org, branch_b, cajero_b, Decimal("100"))
    assert gerente_a.branch_id == branch_a.id

    r = client.patch(f"/api/cash/sessions/{session_b.id}/opening-balance",
                     json=_CORRECCION, headers=_h(auth_gerente_a, org))
    assert r.status_code == 403, r.text
    db.refresh(session_b)
    assert session_b.opening_balance == Decimal("100")


def test_m4_gerente_si_corrige_el_fondo_de_su_sucursal(
    client, db, org, branch_a, cajero_a, gerente_a, auth_gerente_a
):
    session_a = _abrir(db, org, branch_a, cajero_a, Decimal("100"))
    r = client.patch(f"/api/cash/sessions/{session_a.id}/opening-balance",
                     json=_CORRECCION, headers=_h(auth_gerente_a, org))
    assert r.status_code == 200, r.text
    db.refresh(session_a)
    assert session_a.opening_balance == Decimal("777.00")


def test_m4_admin_corrige_cualquier_sucursal(
    client, db, org, branch_b, admin_user, auth_admin
):
    cajero_b = _make_user(db, org, branch_b, "cajero_b_reg_m4b", Role.CAJERO)
    session_b = _abrir(db, org, branch_b, cajero_b, Decimal("100"))
    r = client.patch(f"/api/cash/sessions/{session_b.id}/opening-balance",
                     json=_CORRECCION, headers=_h(auth_admin, org))
    assert r.status_code == 200, r.text
    db.refresh(session_b)
    assert session_b.opening_balance == Decimal("777.00")


def test_m4_el_cajero_sigue_corrigiendo_su_propio_fondo(
    client, db, org, branch_a, cajero_a, auth_cajero_a
):
    session = _abrir(db, org, branch_a, cajero_a, Decimal("100"))
    r = client.patch(f"/api/cash/sessions/{session.id}/opening-balance",
                     json=_CORRECCION, headers=_h(auth_cajero_a, org))
    assert r.status_code == 200, r.text
    db.refresh(session)
    assert session.opening_balance == Decimal("777.00")


# ---------------------------------------------------------------- M-5
# Doble cierre del mismo turno. `with_for_update()` es un no-op en SQLite: la
# exclusión real la prueba `scripts/prueba_concurrencia_ventas.py` (escenario
# «cierre») contra Postgres. Aquí: que el candado siga puesto y que el cierre
# no se fíe de la copia que el endpoint cargó antes de tomarlo.
def test_m5_el_cierre_toma_candado_de_la_sesion_y_relee_la_fila(db):
    import inspect

    from sqlalchemy.dialects import postgresql

    from app.routers import cash as cash_router

    src = "".join(inspect.getsource(cash_router._apply_close_to_session).split())
    candado = src.find("_lock_cash_session_query(db.query(CashSession)")
    assert candado != -1, "el cierre debe bloquear la fila del turno"
    assert ".populate_existing()" in src[candado:candado + 200]
    assert candado < src.find("session.status=CashSessionStatus.CLOSED")

    q = cash_router._lock_cash_session_query(
        db.query(CashSession).filter(CashSession.id == 1))
    assert "FOR UPDATE" in str(q.statement.compile(dialect=postgresql.dialect()))


def test_m5_el_segundo_cierre_no_usa_la_copia_vieja_del_turno(
    db, org, branch_a, cajero_a
):
    """El segundo de dos cierres simultáneos obtiene el candado con el turno ya
    cargado como OPEN. Sin releer, lo volvía a cerrar: pisaba el conteo y la
    diferencia del primero y dejaba dos SESSION_CLOSED. Se reproduce sin hilos:
    la sesión de SQLAlchemy tiene la copia vieja y la base ya dice CLOSED."""
    from datetime import datetime, timezone

    import pytest
    from fastapi import HTTPException

    from app.models.cash_audit import CashAuditEvent, CashAuditLog
    from app.routers import cash as cash_router

    session = _abrir(db, org, branch_a, cajero_a)
    copia = db.query(CashSession).filter(CashSession.id == session.id).one()
    assert copia.status == CashSessionStatus.OPEN

    # El primer cierre ya se confirmó (otra transacción): la copia no se entera.
    db.query(CashSession).filter(CashSession.id == session.id).update({
        "status": CashSessionStatus.CLOSED,
        "closed_at": datetime.now(timezone.utc),
        "closing_balance": Decimal("100"),
        "difference": Decimal("0"),
    }, synchronize_session=False)
    assert copia.status == CashSessionStatus.OPEN

    with pytest.raises(HTTPException) as exc:
        cash_router._apply_close_to_session(db, copia, cajero_a, Decimal("40"), "segundo")
    assert exc.value.status_code == 409

    db.expire_all()
    cerrada = db.query(CashSession).filter(CashSession.id == session.id).one()
    assert cerrada.closing_balance == Decimal("100")
    assert db.query(CashAuditLog).filter(
        CashAuditLog.session_id == session.id,
        CashAuditLog.event_type == CashAuditEvent.SESSION_CLOSED,
    ).count() == 0


def test_m5_cerrar_dos_veces_por_close_guided_da_409(
    client, db, org, branch_a, cajero_a, auth_cajero_a
):
    session = _abrir(db, org, branch_a, cajero_a)
    url = f"/api/cash/sessions/{session.id}/close-guided"
    cuerpo = {"counted_cash": "100.00", "notes": "cierre"}
    r1 = client.post(url, json=cuerpo, headers=_h(auth_cajero_a, org))
    assert r1.status_code == 200, r1.text
    r2 = client.post(url, json={**cuerpo, "counted_cash": "40.00"}, headers=_h(auth_cajero_a, org))
    assert r2.status_code == 409
    db.refresh(session)
    assert session.closing_balance == Decimal("100.00")
