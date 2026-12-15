#!/bin/bash
# Deploy de Atlas ONE en el servidor. Lo llama entrada.sh con el clon ya en el commit a desplegar.
# Orden: build -> reemplazo del contenedor -> salud -> commit verificado. Si la versión nueva no queda sana,
# vuelve la imagen anterior. Las migraciones corren al arrancar el contenedor (scripts/railway_init.py) y NO se
# revierten: por eso son aditivas.
#
# Se instala a mano con dueño root, igual que docker-compose.yml. Del commit sólo salen el Dockerfile y el código.
#
#   deploy.sh <sha>                    deploy normal
#   deploy.sh <sha> --imagen-existente volver a una imagen anterior ya construida, sin build
set -euo pipefail
umask 077

SHA="$1"
MODO="${2:-}"
APP="${ATLAS_ONE_APP_DIR:-/srv/apps/atlas-one-prod}"
SRC="$APP/src"
ENVF="$APP/.env"
EST="$APP/estado"                             # del usuario deploy: candado, logs y la etiqueta en uso
NOMBRE=atlas-one-prod                         # contenedor, imagen y proyecto de compose (de él cuelgan los volúmenes)
ESPERA_SALUD="${ATLAS_ONE_ESPERA_SALUD:-300}"  # segundos; el arranque migra antes de servir
CONSERVAR=3                                   # imágenes atlas-one-prod:<sha> que se guardan
LOG="$EST/deploy-$(date -u +%Y%m%d-%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1

compose() { ATLAS_ONE_APP_DIR="$APP" docker compose -p "$NOMBRE" -f "$APP/docker-compose.yml" "$@"; }
sano() { [ "$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$NOMBRE" 2>/dev/null)" = healthy ]; }
esperar_salud() {
  local fin=$((SECONDS + ESPERA_SALUD))
  while [ $SECONDS -lt $fin ]; do
    sano && return 0
    sleep 3
  done
  return 1
}
levantar() { ATLAS_ONE_TAG="$1" compose up -d --no-build; }
commit_en_contenedor() { docker exec "$NOMBRE" cat /app/.commit_desplegado 2>/dev/null || true; }

cd "$APP"
echo "== deploy atlas-one $(date -u +%FT%TZ) -> $SHA ${MODO} =="
[ -f "$ENVF" ] || { echo "falta $ENVF"; exit 1; }
ANTERIOR="$(cat "$EST/.tag_actual" 2>/dev/null || true)"
echo "versión anterior: ${ANTERIOR:-ninguna}"

if [ "$MODO" = "--imagen-existente" ]; then
  docker image inspect "$NOMBRE:$SHA" >/dev/null 2>&1 || { echo "no existe la imagen $NOMBRE:$SHA"; exit 1; }
else
  echo "-- build"
  # El commit viaja dentro de la imagen: es lo que distingue "desplegado" de "creí que sí".
  echo "$SHA" > "$SRC/.commit_desplegado"
  docker build --quiet -t "$NOMBRE:$SHA" "$SRC"
fi

echo "-- reemplazo del contenedor"
levantar "$SHA"

echo "-- esperando salud (hasta ${ESPERA_SALUD}s)"
if esperar_salud && [ "$(commit_en_contenedor)" = "$SHA" ]; then
  echo "$SHA" > "$EST/.tag_actual"
  # Limpieza: quedan la imagen en uso, la anterior y las más recientes hasta $CONSERVAR. Nada de esto debe tumbar
  # un deploy que ya quedó sano (con pipefail, un grep sin resultados es un error): por eso el `|| true`.
  { docker images "$NOMBRE" --format '{{.Tag}}' | grep -E '^[0-9a-f]{40}$' | grep -vx -e "$SHA" -e "${ANTERIOR:-x}" \
      | tail -n +$((CONSERVAR - 1)) | while read -r viejo; do docker rmi "$NOMBRE:$viejo" >/dev/null 2>&1 || true; done; } || true
  { ls -1t "$EST"/deploy-*.log 2>/dev/null | tail -n +21 | xargs -r rm -f; } || true
  echo "== DEPLOY OK $(date -u +%FT%TZ) =="
  exit 0
fi

# El log de la app se queda en el servidor: esta salida viaja por SSH al log de GitHub Actions.
docker logs "$NOMBRE" --tail 80 > "$EST/fallo-$(date -u +%Y%m%d-%H%M%S).log" 2>&1 || true
echo "-- la versión nueva no quedó sana o no corre el commit pedido (su log quedó en $EST/fallo-*.log)"
if [ -n "$ANTERIOR" ] && [ "$ANTERIOR" != "$SHA" ] && docker image inspect "$NOMBRE:$ANTERIOR" >/dev/null 2>&1; then
  echo "-- vuelta a $ANTERIOR"
  levantar "$ANTERIOR"
  esperar_salud && echo "versión anterior sana otra vez" || echo "ATENCIÓN: la versión anterior tampoco está sana"
else
  echo "ATENCIÓN: no hay versión anterior a la que volver"
fi
echo "== DEPLOY FALLIDO $(date -u +%FT%TZ) =="
exit 1
