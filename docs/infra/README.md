# Infraestructura

La documentación del servidor de producción vive en el repositorio privado
`Ecamposg95/atlas-infra`. Este repositorio es público y sólo conserva lo que el deploy
necesita ejecutar (`Dockerfile`, `.github/workflows/ci.yml`, `scripts/infra/`).

| Antes aquí | Ahora en `atlas-infra` |
|---|---|
| `docs/infra/ionos-vps.md` (runbook del VPS, respaldos) | `servidor/atlas-prod-01.md` |
| `docs/infra/deployment-map.md` (qué rama alimenta cada dominio) | `apps/atlas-one/deployment-map.md` |
| `docs/infra/wms-subdominio.md` (montaje de `wms.atlasone.com.mx`) | `apps/atlas-one/wms-subdominio.md` |
| `docs/superpowers/specs/2026-09-01-atlas-one-migracion-ionos-design.md` | `apps/atlas-one/historia/` |
| `docs/superpowers/plans/2026-09-01-migracion-atlas-one-ionos.md` | `apps/atlas-one/historia/` |

Cómo se despliega (sin datos del servidor): [`../DEPLOY.md`](../DEPLOY.md).
