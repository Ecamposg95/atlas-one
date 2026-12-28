"""Plataforma, fase 3 (2026-12-15): acceso.

- Freno a la adivinanza: tras 5 fallos del mismo equipo + usuario, 429 con
  Retry-After; un acierto limpia el contador; el mensaje no dice si el usuario
  existe.
- Sesiones: cada JWT lleva `tv`; cambiar la contraseña, desactivar, quitar el
  rol de plataforma o «cerrar sesiones» las anula. Un token viejo sin `tv`
  sigue valiendo (el deploy no saca a nadie).
- Verificación en dos pasos (TOTP): alta en dos tiempos, login con challenge,
  un código no se reusa, y un SUPERADMIN se la quita a quien perdió el teléfono.
"""
import time

import pytest

from app.core.security import create_access_token, intentos_login, totp
from app.core.security.sesiones import token_de_sesion
from app.models.platform import PlatformAuditLog
from app.models.users import PlatformRole, Role, User
from tests.conftest import _make_user


def _login(client, usuario, clave="test1234"):
    return client.post("/api/auth/login", data={"username": usuario, "password": clave})


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


# ── Freno de intentos ────────────────────────────────────────────────────────
def test_mismo_mensaje_para_usuario_inexistente_y_clave_mala(client, cajero_a):
    a = _login(client, "no_existe_nadie", "x")
    b = _login(client, cajero_a.username, "mala")
    assert a.status_code == b.status_code == 401
    assert a.json()["detail"] == b.json()["detail"] == "Usuario o contraseña incorrectos."


def test_cinco_fallos_frenan_y_avisan_cuanto_esperar(client, cajero_a):
    for _ in range(intentos_login.LIMITE_IP_USUARIO):
        assert _login(client, cajero_a.username, "mala").status_code == 401
    r = _login(client, cajero_a.username)  # aun con la clave buena
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) > 0
    assert "Espera" in r.json()["detail"]


def test_un_acierto_limpia_el_contador(client, cajero_a):
    for _ in range(intentos_login.LIMITE_IP_USUARIO - 1):
        _login(client, cajero_a.username, "mala")
    assert _login(client, cajero_a.username).status_code == 200
    for _ in range(intentos_login.LIMITE_IP_USUARIO - 1):
        assert _login(client, cajero_a.username, "mala").status_code == 401


def test_la_ventana_caduca():
    class R:  # basta con lo que lee ip_de
        client = type("C", (), {"host": "10.0.0.9"})()
    t0 = 1000.0
    for i in range(intentos_login.LIMITE_IP_USUARIO):
        intentos_login.registrar_fallo(R, "pepa", ahora=t0 + i)
    assert intentos_login.segundos_de_espera("10.0.0.9", "pepa", ahora=t0 + 10) > 0
    assert intentos_login.segundos_de_espera(
        "10.0.0.9", "pepa", ahora=t0 + intentos_login.VENTANA_SEG + 10) == 0


def _equipo(ip):
    return type("R", (), {"client": type("C", (), {"host": ip})()})


def test_un_equipo_de_fuera_probando_muchos_usuarios_se_frena():
    intentos_login.reiniciar()
    R = _equipo("201.150.3.7")
    for i in range(intentos_login.LIMITE_IP):
        intentos_login.registrar_fallo(R, f"usuario{i}", ahora=1000.0 + i)
    assert intentos_login.segundos_de_espera("201.150.3.7", "otra", ahora=1100.0) > 0
    intentos_login.reiniciar()


def test_wms_y_crm_no_se_frenan_entre_si_por_compartir_la_red_del_servidor():
    """Entran por su gente desde su contenedor: los fallos de una bodega no
    dejan fuera a las demás, pero quien se equivoca sí espera."""
    intentos_login.reiniciar()
    R = _equipo("172.18.0.7")
    for i in range(intentos_login.LIMITE_IP * 2):
        intentos_login.registrar_fallo(R, f"bodeguero{i}", ahora=1000.0 + i)
    assert intentos_login.segundos_de_espera("172.18.0.7", "otra", ahora=1100.0) == 0
    for i in range(intentos_login.LIMITE_IP_USUARIO):
        intentos_login.registrar_fallo(R, "pepa", ahora=1100.0 + i)
    assert intentos_login.segundos_de_espera("172.18.0.7", "pepa", ahora=1110.0) > 0
    intentos_login.reiniciar()


# ── Sesiones ─────────────────────────────────────────────────────────────────
def test_token_viejo_sin_tv_sigue_valiendo(client, cajero_a):
    viejo = create_access_token({"sub": cajero_a.username})
    assert client.get("/api/auth/2fa", headers=_bearer(viejo)).status_code == 200


def test_cambiar_clave_desde_plataforma_cierra_sesiones(client, db, cajero_a, auth_superadmin):
    token = _login(client, cajero_a.username).json()["access_token"]
    assert client.get("/api/auth/2fa", headers=_bearer(token)).status_code == 200
    r = client.put(f"/api/platform/users/{cajero_a.id}", json={"password": "otraclave123"},
                   headers=auth_superadmin)
    assert r.status_code == 200, r.text
    r = client.get("/api/auth/2fa", headers=_bearer(token))
    assert r.status_code == 401
    assert "sesión se cerró" in r.json()["detail"]


def test_desactivar_cierra_sesiones(client, db, cajero_a, auth_superadmin):
    token = _login(client, cajero_a.username).json()["access_token"]
    r = client.delete(f"/api/platform/users/{cajero_a.id}", headers=auth_superadmin)
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(User, cajero_a.id).token_version == 1
    assert client.get("/api/auth/2fa", headers=_bearer(token)).status_code in (401, 403)


def test_superadmin_cierra_sesiones_de_otro_y_queda_en_bitacora(client, db, cajero_a, auth_superadmin):
    token = _login(client, cajero_a.username).json()["access_token"]
    r = client.post(f"/api/platform/users/{cajero_a.id}/revoke-sessions", headers=auth_superadmin)
    assert r.status_code == 200, r.text
    assert client.get("/api/auth/2fa", headers=_bearer(token)).status_code == 401
    # Vuelve a entrar sin problema.
    nuevo = _login(client, cajero_a.username).json()["access_token"]
    assert client.get("/api/auth/2fa", headers=_bearer(nuevo)).status_code == 200
    assert db.query(PlatformAuditLog).filter(PlatformAuditLog.action == "REVOKE_SESSIONS").count() == 1


def test_cerrar_mis_sesiones(client, cajero_a):
    t1 = _login(client, cajero_a.username).json()["access_token"]
    t2 = _login(client, cajero_a.username).json()["access_token"]
    assert client.post("/api/auth/logout-all", headers=_bearer(t1)).status_code == 200
    assert client.get("/api/auth/2fa", headers=_bearer(t2)).status_code == 401


def test_quitar_rol_de_plataforma_cierra_sus_sesiones(client, db, org, hq_branch, superadmin, auth_superadmin):
    soporte = _make_user(db, org, hq_branch, "soporte_x", Role.ADMINISTRADOR, PlatformRole.SUPPORT)
    token = _login(client, soporte.username).json()["access_token"]
    r = client.delete(f"/api/platform/admins/{soporte.id}", headers=auth_superadmin)
    assert r.status_code == 200, r.text
    assert client.get("/api/auth/2fa", headers=_bearer(token)).status_code == 401


# ── Verificación en dos pasos ────────────────────────────────────────────────
def test_totp_coincide_con_el_vector_del_rfc():
    # RFC 6238, apéndice B (SHA-1, 8 dígitos → los últimos 6).
    secreto = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # "12345678901234567890"
    assert totp.codigo_en(secreto, ahora=59) == "287082"
    assert totp.codigo_en(secreto, ahora=1111111109) == "081804"


def test_secreto_se_guarda_cifrado():
    s = totp.nuevo_secreto()
    guardado = totp.cifrar(s)
    assert s not in guardado
    assert totp.descifrar(guardado) == s
    assert totp.descifrar("basura") is None


def _activar(client, headers, clave="test1234"):
    r = client.post("/api/auth/2fa/iniciar", json={"password": clave}, headers=headers)
    assert r.status_code == 200, r.text
    secreto = r.json()["secreto"]
    assert r.json()["uri"].startswith("otpauth://totp/")
    r = client.post("/api/auth/2fa/activar", json={"code": totp.codigo_en(secreto)}, headers=headers)
    assert r.status_code == 200, r.text
    return secreto


def test_alta_pide_clave_y_codigo(client, superadmin, auth_superadmin):
    r = client.post("/api/auth/2fa/iniciar", json={"password": "mala"}, headers=auth_superadmin)
    assert r.status_code == 400
    r = client.post("/api/auth/2fa/iniciar", json={"password": "test1234"}, headers=auth_superadmin)
    secreto = r.json()["secreto"]
    # Sin confirmar, el login sigue sin segundo paso.
    assert "access_token" in _login(client, superadmin.username).json()
    r = client.post("/api/auth/2fa/activar", json={"code": "000000"}, headers=auth_superadmin)
    if totp.codigo_en(secreto) != "000000":
        assert r.status_code == 400
    assert client.get("/api/auth/2fa", headers=auth_superadmin).json() == {"activo": False, "pendiente": True}


def test_login_con_dos_pasos(client, db, superadmin, auth_superadmin):
    secreto = _activar(client, auth_superadmin)
    r = _login(client, superadmin.username)
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["requires_2fa"] is True and "access_token" not in cuerpo
    assert "access_token" not in r.cookies
    reto = cuerpo["challenge"]
    # El challenge no abre sesión por sí solo.
    assert client.get("/api/auth/2fa", headers=_bearer(reto)).status_code == 401
    # Código malo → 401; ya usado (el de la activación) → 401.
    assert client.post("/api/auth/login/2fa", json={"challenge": reto, "code": "12"}).status_code == 401
    assert client.post("/api/auth/login/2fa",
                       json={"challenge": reto, "code": totp.codigo_en(secreto)}).status_code == 401
    # El siguiente paso de 30 s sí entra, y una sola vez.
    siguiente = totp.codigo_en(secreto, ahora=time.time() + totp.PASO_SEG)
    r = client.post("/api/auth/login/2fa", json={"challenge": reto, "code": siguiente})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["username"] == superadmin.username
    assert client.get("/api/auth/2fa", headers=_bearer(r.json()["access_token"])).json()["activo"] is True
    assert client.post("/api/auth/login/2fa", json={"challenge": reto, "code": siguiente}).status_code == 401


def test_challenge_de_otro_uso_o_vencido_no_sirve(client, superadmin, auth_superadmin):
    _activar(client, auth_superadmin)
    sesion = token_de_sesion(superadmin)  # token normal: no es challenge
    r = client.post("/api/auth/login/2fa", json={"challenge": sesion, "code": "123456"})
    assert r.status_code == 401 and "venció" in r.json()["detail"]
    vencido = token_de_sesion(superadmin, minutos=-1, uso="2fa")
    assert client.post("/api/auth/login/2fa", json={"challenge": vencido, "code": "123456"}).status_code == 401


def test_desactivar_pide_clave_y_codigo_vigente(client, db, superadmin, auth_superadmin):
    secreto = _activar(client, auth_superadmin)
    siguiente = totp.codigo_en(secreto, ahora=time.time() + totp.PASO_SEG)
    r = client.post("/api/auth/2fa/desactivar", json={"password": "mala", "code": siguiente},
                    headers=auth_superadmin)
    assert r.status_code == 400
    r = client.post("/api/auth/2fa/desactivar", json={"password": "test1234", "code": siguiente},
                    headers=auth_superadmin)
    assert r.status_code == 200, r.text
    assert "access_token" in _login(client, superadmin.username).json()


def test_superadmin_quita_dos_pasos_a_otro(client, db, org, hq_branch, auth_superadmin):
    otro = _make_user(db, org, hq_branch, "soporte_tel", Role.ADMINISTRADOR, PlatformRole.SUPPORT)
    h_otro = _bearer(token_de_sesion(otro))
    _activar(client, h_otro)
    lista = client.get("/api/platform/users", headers=auth_superadmin).json()
    assert next(u for u in lista if u["id"] == otro.id)["totp_activo"] is True
    r = client.post(f"/api/platform/users/{otro.id}/reset-2fa", headers=auth_superadmin)
    assert r.status_code == 200, r.text
    assert "access_token" in _login(client, otro.username).json()
    assert client.get("/api/auth/2fa", headers=h_otro).status_code == 401  # sesiones cerradas
    assert db.query(PlatformAuditLog).filter(PlatformAuditLog.action == "RESET_2FA").count() == 1


def test_no_se_quita_la_propia_por_plataforma(client, superadmin, auth_superadmin):
    _activar(client, auth_superadmin)
    r = client.post(f"/api/platform/users/{superadmin.id}/reset-2fa", headers=auth_superadmin)
    assert r.status_code == 409


def test_cambio_de_contexto_conserva_la_version(client, db, superadmin, branch_a):
    superadmin.token_version = 3
    db.flush()
    token = token_de_sesion(superadmin)
    r = client.post(f"/api/auth/context/switch?branch_id={branch_a.id}", headers=_bearer(token))
    assert r.status_code == 200, r.text
    assert client.get("/api/auth/2fa", headers=_bearer(r.json()["access_token"])).status_code == 200
