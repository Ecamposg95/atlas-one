"""Candados de bodega: vigila que nadie los quite.

SQLite no ejecuta `FOR UPDATE`, así que aquí no se prueba la exclusión real
(eso va contra un Postgres desechable). Sí se afirma que las cuatro
transiciones siguen tomando el documento con candado, que las tres que leen
o mueven existencia la toman en orden de id, y que el script de arranque
agrega el rol nuevo al tipo de Postgres.
"""
import inspect

from app.modules.bodegas import services
from scripts import railway_init


def _fuente(fn) -> str:
    return "".join(inspect.getsource(fn).split())


def test_el_documento_se_relee_con_candado():
    assert ".with_for_update().populate_existing()" in _fuente(services._con_candado)
    for fn in (services.aplicar_entrada, services.solicitar, services.aprobar, services.rechazar):
        assert "mov=_con_candado(db,mov)" in _fuente(fn), fn.__name__


def test_las_existencias_se_toman_en_orden_de_id():
    assert ".order_by(StockOnHand.id).with_for_update().populate_existing()" in _fuente(services._existencia)
    for fn in (services.aplicar_entrada, services.solicitar, services.aprobar):
        assert "candado=True" in _fuente(fn), fn.__name__


def test_el_estado_se_decide_despues_del_candado():
    for fn, guardia in ((services.aplicar_entrada, "_exigir_borrador(mov)"),
                        (services.solicitar, "_exigir_borrador(mov)"),
                        (services.aprobar, "ifmov.estado!=PENDIENTE"),
                        (services.rechazar, "ifmov.estado!=PENDIENTE")):
        fuente = _fuente(fn)
        assert fuente.index("_con_candado(db,mov)") < fuente.index(guardia), fn.__name__


def test_el_traspaso_toma_documento_y_existencias_con_candado():
    orden = ".order_by(StockOnHand.id).with_for_update().populate_existing()"
    assert orden in _fuente(services._candado_existencias)
    for fn, guardia in ((services.enviar, "_exigir_borrador(mov)"),
                        (services.recibir, "mov.estado!=EN_TRANSITO"),
                        (services.resolver, "mov.estado!=CON_DIFERENCIA")):
        fuente = _fuente(fn)
        assert fuente.index("mov=_con_candado(db,mov)") < fuente.index(guardia), fn.__name__
    assert "candado=True" in _fuente(services.enviar) and "candado=True" in _fuente(services.recibir)
    # Resolver toca origen y destino: los toma juntos, en un solo orden.
    assert "_candado_existencias(db,[mov.branch_id,mov.destino_branch_id],ids)" in _fuente(services.resolver)
    assert ".with_for_update()" in _fuente(services._mover)


def test_el_arranque_agrega_las_columnas_de_recepcion():
    fuente = inspect.getsource(railway_init)
    for col in ("recibido_at", "recibido_por_user_id"):
        assert f'("movimientos_bodega", "{col}"' in fuente


def test_el_arranque_agrega_el_rol_al_tipo_de_postgres():
    fuente = inspect.getsource(railway_init.asegurar_valores_de_rol)
    assert "ALTER TYPE role ADD VALUE IF NOT EXISTS" in fuente and "AUTOCOMMIT" in fuente
    assert "asegurar_valores_de_rol(engine)" in inspect.getsource(railway_init.run_migrations)
