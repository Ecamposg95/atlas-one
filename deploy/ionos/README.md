# Deploy de Atlas ONE sin root

Los tres archivos de esta carpeta se instalan a mano en el servidor, con dueño root. No se actualizan solos:
cuando cambien aquí, se revisa el diff y se reinstalan.

| Archivo | Qué hace |
|---|---|
| `entrada.sh` | Único comando de la llave de GitHub Actions: valida que el SHA esté en `main` y llama a `deploy.sh` |
| `deploy.sh` | build → cambio de contenedor → salud y commit verificado → vuelta a la imagen anterior si falla |
| `docker-compose.yml` | Cómo corre el contenedor: imagen por commit, volúmenes, límites y healthcheck |

La tarea `Deploy a IONOS` de `.github/workflows/ci.yml` corre con la variable del repo `DESPLIEGUE_SEGURO=true` y
sólo manda el SHA. Mientras la variable no exista, sigue corriendo la tarea anterior.

La guía de instalación y la operación (rutas, llaves, vuelta atrás) viven en el repo privado `atlas-infra`,
`apps/atlas-one/instalacion-deploy.md`.
