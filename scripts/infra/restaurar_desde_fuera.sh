#!/usr/bin/env bash
# restaurar_desde_fuera.sh — baja y descifra los dumps de un día desde el bucket.
#
# Corre donde está la llave PRIVADA de age (una máquina de trabajo, no el servidor:
# el servidor solo tiene la pública y no puede descifrar). No toca ninguna base:
# deja los .dump descifrados y verificados en un directorio local e imprime cómo
# restaurarlos en una base de ENSAYO. Nunca sobre atlas_one_prod.
#
# Uso:
#   restaurar_desde_fuera.sh --fecha AAAAMMDD --identidad ~/llaves/atlas-respaldos.age \
#       [--base atlas_one_prod] [--destino ./restauracion_AAAAMMDD] [--listar]
#
#   --fecha      día a bajar (la carpeta del bucket); con --listar sin --fecha, lista los días
#   --identidad  archivo de llave privada age (puede estar protegido con contraseña: age la pide)
#   --base       solo los dumps cuyo nombre empieza con <base>_ (por omisión, todos los del día)
#   --destino    directorio local (por omisión ./restauracion_<fecha>); no debe tener .dump previos
#   --listar     solo lista qué hay en el bucket (días, o archivos del día) y sale
#
# rclone: usa $RCLONE_CONFIG (o el rclone.conf por omisión del usuario) y $REMOTO, que
# pueden venir de un archivo .env con RESPALDO_CONF=/ruta/respaldo.env.

set -euo pipefail
umask 077

if [[ -n "${RESPALDO_CONF:-}" ]]; then
  # shellcheck source=/dev/null
  source "$RESPALDO_CONF"
fi
REMOTO="${REMOTO:?define REMOTO (p. ej. respaldos:atlas-respaldos-prod/atlas-prod-01) o RESPALDO_CONF}"
RCLONE="${RCLONE:-rclone}"
AGE="${AGE:-age}"
[[ -n "${RCLONE_CONFIG:-}" ]] && export RCLONE_CONFIG

FECHA=""
IDENTIDAD=""
BASE=""
DESTINO=""
LISTAR=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --fecha) FECHA="${2:?}"; shift 2 ;;
    --identidad) IDENTIDAD="${2:?}"; shift 2 ;;
    --base) BASE="${2:?}"; shift 2 ;;
    --destino) DESTINO="${2:?}"; shift 2 ;;
    --listar) LISTAR=1; shift ;;
    -h|--help) sed -n '2,21p' "$0"; exit 0 ;;
    *) echo "argumento desconocido: $1" >&2; exit 2 ;;
  esac
done

falla() { echo "ERROR: $*" >&2; exit 1; }

command -v "$RCLONE" >/dev/null 2>&1 || falla "no encuentro rclone"

if [[ $LISTAR -eq 1 ]]; then
  if [[ -z "$FECHA" ]]; then
    "$RCLONE" lsf "$REMOTO" --dirs-only
  else
    "$RCLONE" lsl "$REMOTO/$FECHA"
  fi
  exit 0
fi

[[ "$FECHA" =~ ^[0-9]{8}$ ]] || falla "--fecha AAAAMMDD es obligatoria"
[[ -n "$IDENTIDAD" && -r "$IDENTIDAD" ]] || falla "--identidad debe apuntar a la llave privada age (legible)"
command -v "$AGE" >/dev/null 2>&1 || falla "no encuentro age"
command -v sha256sum >/dev/null 2>&1 || falla "no encuentro sha256sum"

DESTINO="${DESTINO:-./restauracion_$FECHA}"
mkdir -p "$DESTINO"
DESTINO="$(cd "$DESTINO" && pwd)"
if compgen -G "$DESTINO/*.dump" >/dev/null; then
  falla "$DESTINO ya tiene .dump; usa otro --destino para no mezclar días"
fi

CIFRADOS="$DESTINO/.cifrados"
mkdir -p "$CIFRADOS"
trap 'rm -rf -- "$CIFRADOS"' EXIT

filtro=()
[[ -n "$BASE" ]] && filtro=(--include "${BASE}_*")

echo "Bajando $REMOTO/$FECHA → $CIFRADOS" >&2
"$RCLONE" copy "$REMOTO/$FECHA" "$CIFRADOS" "${filtro[@]}" || falla "no se pudo bajar $REMOTO/$FECHA"

mapfile -t ARCHIVOS < <(find "$CIFRADOS" -maxdepth 1 -type f -name '*.dump.age' | sort)
[[ ${#ARCHIVOS[@]} -gt 0 ]] || falla "no hay respaldos en $REMOTO/$FECHA${BASE:+ para la base $BASE} (usa --listar)"

RESTAURADOS=()
for c in "${ARCHIVOS[@]}"; do
  nombre="$(basename -- "$c" .age)"
  [[ -f "$CIFRADOS/$nombre.sha256" ]] || falla "falta $nombre.sha256 en el bucket: la subida de ese dump quedó incompleta"
  "$AGE" -d -i "$IDENTIDAD" -o "$DESTINO/$nombre" -- "$c" || falla "age no pudo descifrar $nombre (¿llave equivocada?)"
  (cd "$DESTINO" && sha256sum -c --quiet -- "$CIFRADOS/$nombre.sha256") \
    || falla "la huella de $nombre no coincide con la del servidor: el archivo está dañado"
  echo "OK  $DESTINO/$nombre ($(stat -c %s -- "$DESTINO/$nombre") bytes, huella verificada)" >&2
  RESTAURADOS+=("$nombre")
done

ejemplo="${RESTAURADOS[0]}"
for n in "${RESTAURADOS[@]}"; do
  [[ "$n" == atlas_one_prod_* ]] && ejemplo="$n"
done
base_ej="${ejemplo%%_"$FECHA"_*}"
ensayo="restauracion_${base_ej}_${FECHA}"

cat <<EOF

Listo: ${#RESTAURADOS[@]} dump(s) descifrado(s) en $DESTINO

Para revisarlo, restáuralo en una base de ENSAYO. Nunca encima de $base_ej.

  # A) En esta máquina, con un Postgres 18 desechable:
  docker run -d --name pg-restauracion -e POSTGRES_PASSWORD=ensayo postgres:18-alpine
  sleep 5
  docker exec pg-restauracion createdb -U postgres $ensayo
  docker exec -i pg-restauracion pg_restore -U postgres -d $ensayo --no-owner --no-privileges < "$DESTINO/$ejemplo"
  docker exec pg-restauracion psql -U postgres -d $ensayo -tAc "SELECT count(*), max(created_at) FROM sales_documents"
  docker rm -f pg-restauracion

  # B) En el VPS, en una base de ensayo del Postgres compartido (borrarla al terminar):
  scp "$DESTINO/$ejemplo" ionos:/srv/backups/restauracion/   # crea la carpeta antes
  ssh ionos 'docker exec postgres createdb -U postgres $ensayo \\
    && docker exec -i postgres pg_restore -U postgres -d $ensayo --no-owner --no-privileges \\
       < /srv/backups/restauracion/$ejemplo; \\
    docker exec postgres psql -U postgres -d $ensayo -tAc "SELECT count(*) FROM sales_documents"; \\
    docker exec postgres dropdb -U postgres $ensayo; rm -f /srv/backups/restauracion/$ejemplo'

Los .dump descifrados son datos reales de clientes: bórralos de esta máquina al terminar
(rm -rf "$DESTINO").
EOF
