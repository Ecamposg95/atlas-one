"""Plataforma, fase 5 (2026-12-15): las listas se paginan sin perder filas.

El frontend trae usuarios/sucursales/organizaciones página por página
(`traerTodo`) y la bitácora con `offset`: las páginas deben ser disjuntas y,
juntas, dar la lista completa.
"""
from datetime import datetime, timezone

from app.models.platform import PlatformAuditLog
from app.models.users import Role
from tests.conftest import _make_user


def test_usuarios_por_paginas_sin_huecos_ni_repetidos(client, db, org, branch_a, auth_superadmin):
    for i in range(7):
        _make_user(db, org, branch_a, f"pag_{i}", Role.CAJERO)
    db.commit()
    todos = [u["id"] for u in client.get("/api/platform/users?limit=1000", headers=auth_superadmin).json()]
    paginado = []
    for skip in range(0, len(todos) + 3, 3):
        r = client.get(f"/api/platform/users?skip={skip}&limit=3", headers=auth_superadmin)
        assert r.status_code == 200
        paginado += [u["id"] for u in r.json()]
    assert paginado == todos


def test_bitacora_mismo_instante_no_se_repite_entre_paginas(client, db, superadmin, auth_superadmin):
    instante = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    for i in range(6):
        db.add(PlatformAuditLog(actor_user_id=superadmin.id, action="PRUEBA", entity_type="X",
                                entity_id=str(i), created_at=instante))
    db.commit()
    vistos = []
    for offset in (0, 2, 4):
        r = client.get(f"/api/platform/audit/logs?action=PRUEBA&limit=2&offset={offset}", headers=auth_superadmin)
        assert r.status_code == 200
        cuerpo = r.json()
        assert cuerpo["total"] == 6
        vistos += [it["entity_id"] for it in cuerpo["items"]]
    assert sorted(vistos) == [str(i) for i in range(6)]
