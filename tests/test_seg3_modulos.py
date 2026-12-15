"""Auditoría de seguridad, tercer paquete (2026-12-11): huecos 7 y 23 de docs/RBAC.md.

Hueco 23 — el seed de presets (corre en cada deploy) ya no pisa lo editado desde
la plataforma, y aplicar un preset nunca enciende un módulo no construido.

Hueco 7 — `require_module` es candado también para ADMINISTRADOR y DUEÑO; solo el
SUPERADMIN de plataforma conserva el paso.
"""
from decimal import Decimal

import pytest

from app.models.modules import IndustryPreset, Module, OrganizationModule
from app.models.products import ProductVariant
from app.models.users import Role
from app.modules.tenants.models import IndustryType
from app.services.capabilities_service import apply_industry_preset
from app.services.estado_modulos import esta_disponible, estado_de, OCULTO, EN_CONSTRUCCION
from scripts.init_presets_v2 import ATLAS_POS_MODS, seed_modules_and_presets

from tests.conftest import _auth_header, _make_product, _make_user


def _preset(db, clave):
    fila = db.query(IndustryPreset).filter(IndustryPreset.industry_type == clave).first()
    assert fila is not None, clave
    return fila


def _modulo(db, org, clave, encendido=True):
    if db.query(Module).filter(Module.key == clave).first() is None:
        db.add(Module(key=clave, name=clave))
        db.flush()
    fila = db.query(OrganizationModule).filter(
        OrganizationModule.organization_id == org.id,
        OrganizationModule.module_key == clave,
    ).first()
    if fila is None:
        db.add(OrganizationModule(organization_id=org.id, module_key=clave, is_enabled=encendido))
    else:
        fila.is_enabled = encendido
    db.flush()


def _encendidos(db, org):
    return {
        m.module_key for m in db.query(OrganizationModule).filter(
            OrganizationModule.organization_id == org.id,
            OrganizationModule.is_enabled.is_(True),
        )
    }


# ── Hueco 23: el seed no pisa la plataforma ──────────────────────────────────

class TestSeedNoPisaLaPlataforma:
    def test_preset_editado_en_plataforma_sobrevive_al_seed(self, client, db, auth_superadmin):
        seed_modules_and_presets(db)
        fila = _preset(db, "ATLAS_POS")
        editada = ["core", "pos", "catalog", "inventory", "quotes"]

        r = client.put(f"/api/platform/presets/{fila.id}", headers=auth_superadmin,
                       json={"modules": editada, "display_name": "POS de la casa"})
        assert r.status_code == 200, r.text
        assert r.json()["editado_en_plataforma"] is True

        seed_modules_and_presets(db)   # el deploy siguiente
        db.expire_all()
        fila = _preset(db, "ATLAS_POS")
        assert fila.modules == editada
        assert fila.display_name == "POS de la casa"

    def test_preset_sin_editar_sigue_al_codigo(self, db):
        seed_modules_and_presets(db)
        fila = _preset(db, "ATLAS_POS")
        fila.modules = ["core"]          # deriva sin pasar por la plataforma
        db.flush()

        seed_modules_and_presets(db)
        db.expire_all()
        assert set(_preset(db, "ATLAS_POS").modules) == set(ATLAS_POS_MODS + ["labels", "crm"])

    def test_devolver_el_preset_al_codigo(self, client, db, auth_superadmin):
        seed_modules_and_presets(db)
        fila = _preset(db, "ATLAS_POS")
        client.put(f"/api/platform/presets/{fila.id}", headers=auth_superadmin, json={"modules": ["core"]})
        r = client.put(f"/api/platform/presets/{fila.id}", headers=auth_superadmin,
                       json={"editado_en_plataforma": False})
        assert r.status_code == 200 and r.json()["editado_en_plataforma"] is False

        seed_modules_and_presets(db)
        db.expire_all()
        assert "pos" in _preset(db, "ATLAS_POS").modules

    def test_preset_creado_en_plataforma_nace_marcado(self, client, db, auth_superadmin):
        r = client.post("/api/platform/presets", headers=auth_superadmin, json={
            "industry_type": "GIRO_DE_LA_CASA", "display_name": "De la casa", "modules": ["core"],
        })
        assert r.status_code == 201, r.text
        assert r.json()["editado_en_plataforma"] is True


# ── Hueco 23: aplicar un preset no enciende lo no construido ─────────────────

class TestPresetNoEnciendeLoOculto:
    def test_el_preset_de_belleza_si_trae_modulos_no_construidos(self, db):
        """Premisa de las pruebas de abajo: si deja de ser cierta, cambia el preset."""
        seed_modules_and_presets(db)
        mods = _preset(db, "ATLAS_ONE_BEAUTY_WELLNESS").modules
        assert estado_de("commissions") == OCULTO and "commissions" in mods
        assert estado_de("appointments") == EN_CONSTRUCCION and "appointments" in mods

    def test_reaplicar_preset_no_enciende_ocultos_ni_en_construccion(self, client, db, org, auth_superadmin):
        seed_modules_and_presets(db)
        org.industry_type = IndustryType.ATLAS_ONE_BEAUTY_WELLNESS
        db.flush()

        r = client.post(f"/api/platform/organizations/{org.id}/apply-preset", headers=auth_superadmin)
        assert r.status_code == 200, r.text
        encendidos = _encendidos(db, org)
        assert "commissions" not in encendidos
        assert "memberships" not in encendidos
        assert "appointments" not in encendidos
        assert {"pos", "crm", "catalog"} <= encendidos
        assert all(esta_disponible(k) for k in encendidos)

    def test_tampoco_crea_la_fila_apagada_ni_toca_lo_que_ya_estaba(self, db, org):
        """Lo que la plataforma encendió a mano sigue encendido: el preset nunca apaga."""
        seed_modules_and_presets(db)
        _modulo(db, org, "appointments", encendido=True)
        apply_industry_preset(db, org.id, IndustryType.ATLAS_ONE_BEAUTY_WELLNESS)
        assert "appointments" in _encendidos(db, org)
        assert db.query(OrganizationModule).filter(
            OrganizationModule.organization_id == org.id,
            OrganizationModule.module_key == "commissions",
        ).first() is None


# ── Hueco 7: el módulo apagado es candado también para el admin ──────────────

@pytest.fixture()
def dueno(db, org, hq_branch):
    return _make_user(db, org, hq_branch, "dueno_seg3", Role.DUEÑO)


class TestModuloApagadoParaElAdmin:
    def test_admin_con_modulo_apagado_recibe_403(self, client, db, org, auth_admin):
        _modulo(db, org, "quotes", encendido=False)
        r = client.get("/api/quotes/", headers=auth_admin)
        assert r.status_code == 403
        assert "quotes" in r.json()["detail"]

    def test_admin_sin_fila_del_modulo_recibe_403(self, client, db, org, auth_admin):
        assert client.get("/api/purchases/", headers=auth_admin).status_code == 403

    def test_dueno_con_modulo_apagado_recibe_403(self, client, db, org, dueno):
        _modulo(db, org, "crm", encendido=False)
        r = client.get("/api/customers/", headers=_auth_header(dueno))
        assert r.status_code == 403

    def test_admin_con_modulo_encendido_pasa(self, client, db, org, auth_admin):
        _modulo(db, org, "quotes")
        _modulo(db, org, "crm")
        assert client.get("/api/quotes/", headers=auth_admin).status_code == 200
        assert client.get("/api/customers/", headers=auth_admin).status_code == 200

    def test_admin_con_modulo_base_encendido_crea_producto(self, client, db, org, auth_admin, catalog_module_enabled):
        r = client.post("/api/products/", headers=auth_admin, json={"name": "Taza", "sku": "TAZA-1", "price": 50})
        assert r.status_code not in (401, 403), r.text

    def test_clave_alterna_abre_la_puerta(self, client, db, org, auth_admin):
        _modulo(db, org, "warehouse")      # clave vieja de logistics
        r = client.get("/api/bodegas/", headers=auth_admin)
        assert r.status_code != 403

    def test_superadmin_pasa_con_modulo_apagado(self, client, db, org, auth_superadmin):
        _modulo(db, org, "quotes", encendido=False)
        assert client.get("/api/quotes/", headers=auth_superadmin).status_code == 200


# ── Editar la variante única es editar el producto ───────────────────────────

class TestVarianteUnicaSinModuloDeVariantes:
    """Conteo, ficha y escáner ligan códigos con PUT /products/variants/{id} en
    cualquier giro: con el bypass fuera, sin esto el admin de una tienda sin
    tallas perdería el «ligar código» del conteo (y el gerente ya lo perdía)."""

    def test_ligar_codigo_a_la_unica_variante_con_catalog(self, client, db, org, branch_a, auth_admin, catalog_module_enabled):
        _modulo(db, org, "variants", encendido=False)
        _, v = _make_product(db, org, "Taza", "TAZA-1", 50, [(branch_a.id, True)])
        r = client.put(f"/api/products/variants/{v.id}", headers=auth_admin, json={"barcode": "7501234567890"})
        assert r.status_code == 200, r.text

    def test_ponerle_talla_exige_variants(self, client, db, org, branch_a, auth_admin, catalog_module_enabled):
        _modulo(db, org, "variants", encendido=False)
        _, v = _make_product(db, org, "Blusa", "BLU-1", 50, [(branch_a.id, True)])
        r = client.put(f"/api/products/variants/{v.id}", headers=auth_admin, json={"size": "M"})
        assert r.status_code == 403

    def test_producto_con_tallas_exige_variants(self, client, db, org, branch_a, auth_admin, catalog_module_enabled):
        _modulo(db, org, "variants", encendido=False)
        p, v = _make_product(db, org, "Blusa", "BLU-2", 50, [(branch_a.id, True)])
        db.add(ProductVariant(product_id=p.id, sku="BLU-2-M", price=Decimal("50"), size="M", organization_id=org.id))
        db.flush()
        r = client.put(f"/api/products/variants/{v.id}", headers=auth_admin, json={"barcode": "7500000000001"})
        assert r.status_code == 403

        _modulo(db, org, "variants")
        r = client.put(f"/api/products/variants/{v.id}", headers=auth_admin, json={"barcode": "7500000000001"})
        assert r.status_code == 200, r.text

    def test_sin_catalog_no_se_edita(self, client, db, org, branch_a, auth_admin):
        _modulo(db, org, "catalog", encendido=False)
        _, v = _make_product(db, org, "Taza", "TAZA-2", 50, [(branch_a.id, True)])
        r = client.put(f"/api/products/variants/{v.id}", headers=auth_admin, json={"barcode": "7501234567899"})
        assert r.status_code == 403
