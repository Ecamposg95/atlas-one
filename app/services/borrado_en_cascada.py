"""Borrado definitivo en cascada guiado por el esquema REAL de la base.

Antes `DELETE /platform/organizations/{id}?force=true` era una lista escrita a
mano de ~60 tablas en un orden fijo. Cada tabla nueva con `organization_id`
la rompía: el 2026-12-14 faltaban ~25 (tickets pausados, fotos, gastro,
agenda, alertas, flags…) y el borrado fallaba con un 500 en 6 de las 10
organizaciones de producción. Este módulo lee tablas, columnas y llaves
foráneas de la base (inspector de SQLAlchemy: Postgres en producción, SQLite
en pruebas) y borra hijos antes que padres. Una tabla nueva queda cubierta sola.

Reglas:
- **Alcance.** La raíz (p. ej. `organization` con `id = :org`), las filas
  semilla (en modo organización: las de toda tabla con `organization_id`,
  tenga FK o no) y, por transitividad, toda fila con una FK hacia una fila
  que se va.
- **Protegidas** (`users`, bitácoras de plataforma…): nunca se borran. Si una
  FK suya apunta a algo que se va: con NULL permitido se pone NULL; sin NULL
  permitido se aborta con un mensaje que nombra la tabla.
- **Filas ajenas.** En modo organización, si una fila de OTRA organización
  apunta a algo de ésta, se aborta: nunca se borra nada de otro cliente.
- **Ciclos** (p. ej. `organization.hq_branch_id` ↔ `branches.organization_id`):
  se rompen poniendo NULL en una columna del ciclo que lo permita.

Cómo: las filas elegidas de cada tabla se materializan en una tabla temporal
(sus columnas referidas), iterando hasta que no entra ninguna nueva; así cada
condición es de un solo nivel (`fk IN (SELECT … FROM temporal_del_padre)`) y
los ciclos no explotan. Todo corre en la transacción de quien llama: si algo
falla, su `rollback` deja la base (y las temporales) como estaban.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session


class BorradoBloqueado(Exception):
    """El borrado no puede seguir sin tocar datos que no debe. Mensaje para la pantalla."""


@dataclass(frozen=True)
class _Fk:
    tabla: str
    columnas: tuple[str, ...]
    padre: str
    columnas_padre: tuple[str, ...]
    nullable: bool


@dataclass
class _Esquema:
    columnas: dict[str, set[str]] = field(default_factory=dict)
    pk: dict[str, tuple[str, ...]] = field(default_factory=dict)
    fks: list[_Fk] = field(default_factory=list)


def _leer_esquema(db: Session) -> _Esquema:
    insp = inspect(db.connection())
    esquema = _Esquema()
    for tabla in insp.get_table_names():
        cols = insp.get_columns(tabla)
        esquema.columnas[tabla] = {c["name"] for c in cols}
        esquema.pk[tabla] = tuple(insp.get_pk_constraint(tabla).get("constrained_columns") or ())
        nulos = {c["name"]: c.get("nullable", True) for c in cols}
        for fk in insp.get_foreign_keys(tabla):
            if not fk.get("referred_table") or not fk.get("constrained_columns"):
                continue
            esquema.fks.append(_Fk(
                tabla=tabla,
                columnas=tuple(fk["constrained_columns"]),
                padre=fk["referred_table"],
                columnas_padre=tuple(fk["referred_columns"]),
                nullable=all(nulos.get(c, True) for c in fk["constrained_columns"]),
            ))
    return esquema


def _q(nombre: str) -> str:
    return '"' + nombre.replace('"', '""') + '"'


def _lista(cols) -> str:
    return ", ".join(_q(c) for c in cols)


def _tupla(cols) -> str:
    return _q(cols[0]) if len(cols) == 1 else f"({_lista(cols)})"


def borrar_en_cascada(db: Session, *, raiz: str, cond_raiz: str, params: dict,
                      semillas: Optional[dict[str, str]] = None,
                      protegidas: frozenset[str] = frozenset(),
                      org_id: Optional[int] = None,
                      seguir_opcionales: bool = True) -> dict[str, int]:
    """Borra las filas de `raiz` que cumplen `cond_raiz` y todo lo que cuelga.

    `org_id`: si se da, aborta si alguna fila de otra organización cuelga de
    lo que se va. `seguir_opcionales=False`: solo se borra lo que cuelga por
    una FK obligatoria (NOT NULL); una referencia opcional hacia lo que se va
    se suelta (NULL) y su fila se queda (p. ej. el empleado cuya sucursal base
    se borra). Devuelve {tabla: filas borradas} y `<tabla>.<col>=NULL` para
    las referencias soltadas."""
    e = _leer_esquema(db)
    semillas = {t: c for t, c in (semillas or {}).items() if t in e.columnas and t not in protegidas}
    semillas[raiz] = cond_raiz

    # Alcance por tabla: raíz + semillas + lo que apunte (FK) a algo del alcance.
    alcance = set(semillas)
    cambio = True
    while cambio:
        cambio = False
        for fk in e.fks:
            if not seguir_opcionales and fk.nullable:
                continue
            if fk.padre in alcance and fk.tabla not in alcance and fk.tabla not in protegidas:
                alcance.add(fk.tabla)
                cambio = True
    fks_alcance = [fk for fk in e.fks if fk.tabla in alcance and fk.padre in alcance
                   and (seguir_opcionales or not fk.nullable)]
    # Referencias que se sueltan (NULL) en vez de seguirse: las de tablas
    # protegidas y, sin `seguir_opcionales`, toda FK opcional hacia el alcance.
    soltar = [fk for fk in e.fks if fk.padre in alcance and fk.tabla != fk.padre
              and (fk.tabla in protegidas or (not seguir_opcionales and fk.nullable))]

    # Columnas a materializar por tabla: su PK + las que sus hijos refieren.
    guardar: dict[str, list[str]] = {}
    for t in alcance:
        cols = list(e.pk.get(t) or ())
        for fk in e.fks:
            if fk.padre == t:
                cols += [c for c in fk.columnas_padre if c not in cols]
        guardar[t] = cols
    temporal = {t: f"_cascada_{i}" for i, t in enumerate(sorted(alcance)) if guardar[t]}

    def por_fk(tabla: str) -> list[str]:
        partes = []
        for fk in fks_alcance:
            if fk.tabla == tabla and fk.padre in temporal:
                partes.append(f"{_tupla(fk.columnas)} IN (SELECT {_lista(fk.columnas_padre)} "
                              f"FROM {temporal[fk.padre]})")
        return partes

    def cond(tabla: str) -> str:
        partes = ([f"({semillas[tabla]})"] if tabla in semillas else []) + por_fk(tabla)
        return " OR ".join(partes) if partes else "1 = 0"

    def elegidas(tabla: str) -> str:
        """Las filas ya elegidas, por su PK desde la foto materializada. Tras
        romper un ciclo con NULL, recalcular `cond` perdería filas (p. ej.
        `branches.organization_id = NULL` ya no cumple `organization_id = :org`)."""
        pk = e.pk.get(tabla) or ()
        if pk and tabla in temporal:
            return f"{_tupla(pk)} IN (SELECT {_lista(pk)} FROM {temporal[tabla]})"
        return cond(tabla)

    def contar(sql: str, extra: Optional[dict] = None) -> int:
        return db.execute(text(sql), {**params, **(extra or {})}).scalar() or 0

    def ejecutar(sql: str) -> int:
        return db.execute(text(sql), params).rowcount or 0

    hechos: dict[str, int] = {}
    try:
        # 1) Materializar lo elegido, iterando hasta el punto fijo.
        for t, tmp in temporal.items():
            db.execute(text(f"CREATE TEMPORARY TABLE {tmp} AS SELECT {_lista(guardar[t])} "
                            f"FROM {_q(t)} WHERE 1 = 0"))
        for _ in range(len(alcance) + 1):
            nuevas = 0
            for t, tmp in temporal.items():
                cols = _lista(guardar[t])
                nuevas += ejecutar(
                    f"INSERT INTO {tmp} ({cols}) SELECT {cols} FROM {_q(t)} WHERE ({cond(t)}) "
                    f"AND {_tupla(guardar[t])} NOT IN (SELECT {cols} FROM {tmp})"
                    if len(guardar[t]) == 1 else
                    f"INSERT INTO {tmp} ({cols}) SELECT {cols} FROM {_q(t)} AS x WHERE ({cond(t)}) "
                    f"AND NOT EXISTS (SELECT 1 FROM {tmp} AS y WHERE "
                    + " AND ".join(f"y.{_q(c)} = x.{_q(c)}" for c in guardar[t]) + ")"
                )
            if not nuevas:
                break

        # 2) Ninguna fila de otro cliente cuelga de lo que se va.
        if org_id is not None:
            for t in sorted(alcance):
                if "organization_id" not in e.columnas[t]:
                    continue
                partes = por_fk(t)
                if not partes:
                    continue
                n = contar(f"SELECT count(*) FROM {_q(t)} WHERE ({' OR '.join(partes)}) "
                           "AND organization_id IS NOT NULL AND organization_id <> :_org_ajena",
                           {"_org_ajena": org_id})
                if n:
                    raise BorradoBloqueado(
                        f"{n} fila(s) de {t} de OTRA organización apuntan a datos de ésta. "
                        "Revísalas a mano antes de borrar; no se tocó nada."
                    )

        # 3) Soltar (NULL) lo que no se sigue; abortar si no admite NULL.
        for fk in soltar:
            if fk.padre not in temporal:
                continue
            donde = (f"{_tupla(fk.columnas)} IN (SELECT {_lista(fk.columnas_padre)} "
                     f"FROM {temporal[fk.padre]})")
            if fk.nullable:
                n = ejecutar(f"UPDATE {_q(fk.tabla)} SET "
                             + ", ".join(f"{_q(c)} = NULL" for c in fk.columnas) + f" WHERE {donde}")
                if n:
                    hechos[f"{fk.tabla}.{'+'.join(fk.columnas)}=NULL"] = n
            elif contar(f"SELECT count(*) FROM {_q(fk.tabla)} WHERE {donde}"):
                raise BorradoBloqueado(
                    f"Hay filas de {fk.tabla} ({', '.join(fk.columnas)}) que apuntan a {fk.padre} "
                    "y no se pueden soltar ni borrar. No se tocó nada."
                )

        # 4) Borrar: hijos antes que padres; los ciclos se rompen con NULL.
        pendientes = set(alcance)
        aristas = {fk for fk in fks_alcance if fk.tabla != fk.padre}
        while pendientes:
            libres = sorted(t for t in pendientes
                            if not any(a.padre == t and a.tabla in pendientes for a in aristas))
            if not libres:
                rompibles = sorted((a for a in aristas
                                    if a.tabla in pendientes and a.padre in pendientes and a.nullable),
                                   key=lambda a: (a.tabla, a.columnas))
                if not rompibles:
                    raise BorradoBloqueado(
                        "Ciclo de llaves sin columna que admita NULL entre: "
                        + ", ".join(sorted(pendientes)) + ". No se tocó nada."
                    )
                a = rompibles[0]
                n = ejecutar(f"UPDATE {_q(a.tabla)} SET " + ", ".join(f"{_q(c)} = NULL" for c in a.columnas)
                             + f" WHERE {elegidas(a.tabla)}")
                if n:
                    hechos[f"{a.tabla}.{'+'.join(a.columnas)}=NULL"] = n
                aristas.discard(a)
                continue
            for t in libres:
                n = ejecutar(f"DELETE FROM {_q(t)} WHERE {elegidas(t)}")
                if n:
                    hechos[t] = n
                pendientes.discard(t)
    finally:
        # Si hubo error, el rollback de quien llama ya las quita (DDL transaccional
        # en Postgres y SQLite); aquí solo se limpian en el camino feliz.
        for tmp in temporal.values():
            try:
                db.execute(text(f"DROP TABLE IF EXISTS {tmp}"))
            except Exception:  # noqa: BLE001 — transacción ya abortada: el rollback limpia
                break
    return hechos


# Nunca se borran al borrar una organización o una sucursal. `users` se trata
# aparte (solo los que quedan sin organización y no son de plataforma); las
# bitácoras de plataforma conservan su historia.
PROTEGIDAS = frozenset({
    "users", "platform_audit_log", "platform_announcement", "platform_incident",
})


def borrar_organizacion(db: Session, org_id: int) -> dict[str, int]:
    """Toda fila de la organización en cualquier tabla con `organization_id`
    (tenga FK o no: `cash_audit_log`, `channel_*`…) y lo que cuelga de ellas."""
    columnas = _leer_esquema(db).columnas
    semillas = {t: "organization_id = :org" for t, cols in columnas.items()
                if "organization_id" in cols and t != "organization"}
    return borrar_en_cascada(
        db, raiz="organization", cond_raiz="id = :org", params={"org": org_id},
        semillas=semillas, protegidas=PROTEGIDAS, org_id=org_id,
    )


def borrar_sucursal(db: Session, branch_id: int, org_id: int) -> dict[str, int]:
    """La sucursal y lo que cuelga de ella por FK obligatoria (existencias,
    estado por sucursal, cajas sin ventas…). Lo que la menciona de forma
    opcional (empleados, gastos, órdenes de compra, `users.branch_id`,
    `organization.hq_branch_id`) se queda con NULL."""
    return borrar_en_cascada(
        db, raiz="branches", cond_raiz="id = :branch", params={"branch": branch_id},
        protegidas=PROTEGIDAS | {"organization"}, org_id=org_id, seguir_opcionales=False,
    )


# Lo único que se va con un usuario borrado definitivamente: su membresía y sus
# conversaciones con el asistente. Todo lo demás está protegido: una referencia
# opcional se suelta (NULL) y una obligatoria (ventas, cajas, gastos,
# devoluciones…) bloquea el borrado: ese usuario se desactiva, no se borra.
_PROPIAS_DEL_USUARIO = frozenset({
    "users", "user_organizations", "ai_conversations", "ai_messages", "ai_propuestas",
})


def borrar_usuario(db: Session, user_id: int) -> dict[str, int]:
    todas = set(_leer_esquema(db).columnas)
    return borrar_en_cascada(
        db, raiz="users", cond_raiz="id = :uid", params={"uid": user_id},
        protegidas=frozenset(todas - _PROPIAS_DEL_USUARIO),
    )
