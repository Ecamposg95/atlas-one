#!/usr/bin/env bash
# respaldo_fuera.sh — copia cifrada de los dumps del día a un bucket fuera del servidor.
#
# Corre en el VPS (atlas-prod-01) después de /srv/backups/pg_backup.sh (03:30), por
# /etc/cron.d/respaldo-fuera (04:15). Detalle y alta única en docs/infra/ionos-vps.md,
# "Respaldos fuera del servidor".
#
# Qué hace, en orden:
#   1. Busca los dumps del día en $ORIGEN (por omisión /srv/backups/*_<AAAAMMDD>_*.dump).
#   2. Cifra cada uno con `age` contra la llave PÚBLICA (el servidor no puede descifrar).
#   3. Lo sube a $REMOTO/<AAAAMMDD>/<dump>.age junto con <dump>.sha256 (huella del dump
#      sin cifrar, la usa restaurar_desde_fuera.sh para comprobar el descifrado).
#   4. Verifica la subida con `rclone check` (hash si el bucket lo expone; si no, tamaño).
#   5. Poda las carpetas de día con más de $RETENCION_DIAS días (si PODAR=1).
#
# Idempotente: si el <dump>.sha256 remoto ya coincide con el dump local y el .age está
# en el bucket, ese dump no se vuelve a subir. Correrlo dos veces el mismo día no duplica.
#
# Uso:  respaldo_fuera.sh [--fecha AAAAMMDD]
# Configuración: /etc/atlas-respaldos/respaldo.env (o la ruta de $RESPALDO_CONF).
# Sale con código distinto de 0 ante cualquier falla; la bitácora dice cuál.

set -euo pipefail
umask 077

CONF="${RESPALDO_CONF:-/etc/atlas-respaldos/respaldo.env}"
if [[ ! -r "$CONF" ]]; then
  echo "respaldo-fuera: no puedo leer la configuración $CONF" >&2
  exit 2
fi
# shellcheck source=/dev/null
source "$CONF"

# --- Valores por omisión (el .env los sobreescribe) ---------------------------------
ORIGEN="${ORIGEN:-/srv/backups}"
REMOTO="${REMOTO:?REMOTO no está definido en $CONF (p. ej. respaldos:atlas-respaldos-prod/atlas-prod-01)}"
AGE_DESTINATARIOS="${AGE_DESTINATARIOS:-/etc/atlas-respaldos/destinatarios.age}"
RETENCION_DIAS="${RETENCION_DIAS:-30}"
PODAR="${PODAR:-1}"
PATRON="${PATRON:-*_@FECHA@_*.dump}"
OBLIGATORIAS="${OBLIGATORIAS:-atlas_one_prod}"
MINUTOS_QUIETO="${MINUTOS_QUIETO:-10}"
VERIFICAR_DESCARGA="${VERIFICAR_DESCARGA:-0}"
BITACORA="${BITACORA:-/var/log/respaldo-fuera.log}"
SYSLOG="${SYSLOG:-1}"
DIR_ESTADO="${DIR_ESTADO:-/var/lib/atlas-respaldos}"
DIR_TMP="${DIR_TMP:-/var/tmp}"
CANDADO="${CANDADO:-/run/lock/respaldo-fuera.lock}"
PING_EXITO_URL="${PING_EXITO_URL:-}"
RCLONE="${RCLONE:-rclone}"
AGE="${AGE:-age}"
export RCLONE_CONFIG="${RCLONE_CONFIG:-/etc/atlas-respaldos/rclone.conf}"

FECHA="$(date +%Y%m%d)"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --fecha) FECHA="${2:?--fecha necesita AAAAMMDD}"; shift 2 ;;
    -h|--help) sed -n '2,23p' "$0"; exit 0 ;;
    *) echo "respaldo-fuera: argumento desconocido: $1" >&2; exit 2 ;;
  esac
done
if [[ ! "$FECHA" =~ ^[0-9]{8}$ ]]; then
  echo "respaldo-fuera: fecha inválida '$FECHA' (se espera AAAAMMDD)" >&2
  exit 2
fi

# --- Bitácora ------------------------------------------------------------------------
log() {
  local linea
  linea="$(date '+%Y-%m-%d %H:%M:%S') [$FECHA] $*"
  printf '%s\n' "$linea" >>"$BITACORA" 2>/dev/null || true
  printf '%s\n' "$linea" >&2
  if [[ "$SYSLOG" == "1" ]] && command -v logger >/dev/null 2>&1; then
    logger -t respaldo-fuera -- "$*" || true
  fi
}

TMP=""
al_salir() {
  local codigo=$?
  [[ -n "$TMP" && -d "$TMP" ]] && rm -rf -- "$TMP"
  if [[ $codigo -ne 0 ]]; then
    log "FALLA: terminó con código $codigo"
  fi
  exit "$codigo"
}
trap al_salir EXIT

falla() { log "ERROR: $*"; exit 1; }

# --- Precondiciones ------------------------------------------------------------------
command -v "$RCLONE" >/dev/null 2>&1 || falla "no encuentro rclone ($RCLONE)"
command -v "$AGE" >/dev/null 2>&1 || falla "no encuentro age ($AGE)"
command -v sha256sum >/dev/null 2>&1 || falla "no encuentro sha256sum"
[[ -r "$AGE_DESTINATARIOS" ]] || falla "no puedo leer la llave pública age $AGE_DESTINATARIOS"
[[ -r "$RCLONE_CONFIG" ]] || falla "no puedo leer la configuración de rclone $RCLONE_CONFIG"
[[ -d "$ORIGEN" ]] || falla "no existe el directorio de dumps $ORIGEN"
[[ "$RETENCION_DIAS" =~ ^[0-9]+$ && "$RETENCION_DIAS" -ge 1 ]] || falla "RETENCION_DIAS inválido: $RETENCION_DIAS"
if grep -q 'AGE-SECRET-KEY' "$AGE_DESTINATARIOS"; then
  falla "$AGE_DESTINATARIOS contiene una llave PRIVADA; en el servidor solo va la pública (age1...)"
fi
mkdir -p "$DIR_ESTADO"

# Un solo proceso a la vez (un cron atrasado + una corrida a mano no se pisan).
exec 9>"$CANDADO"
command -v flock >/dev/null 2>&1 && { flock -n 9 || falla "otra corrida tiene el candado $CANDADO"; }

log "inicio: origen=$ORIGEN remoto=$REMOTO"

# --- 1. Dumps del día ----------------------------------------------------------------
patron_dia="${PATRON//@FECHA@/$FECHA}"
mapfile -t DUMPS < <(find "$ORIGEN" -maxdepth 1 -type f -name "$patron_dia" -size +0c | sort)
[[ ${#DUMPS[@]} -gt 0 ]] || falla "no hay dumps del día en $ORIGEN ($patron_dia); ¿corrió pg_backup.sh? ver /var/log/pg-backup.log"

for base in $OBLIGATORIAS; do
  encontrado=0
  for f in "${DUMPS[@]}"; do
    [[ "$(basename -- "$f")" == "${base}_${FECHA}_"* ]] && encontrado=1
  done
  [[ $encontrado -eq 1 ]] || falla "falta el dump del día de la base obligatoria $base"
done

# Un dump que se sigue escribiendo no se sube a medias.
ahora="$(date +%s)"
for f in "${DUMPS[@]}"; do
  mtime="$(stat -c %Y -- "$f")"
  if (( ahora - mtime < MINUTOS_QUIETO * 60 )); then
    falla "$(basename -- "$f") cambió hace menos de $MINUTOS_QUIETO min; ¿pg_backup.sh sigue corriendo?"
  fi
done

# --- 2-3. Cifrar y subir lo que falte ------------------------------------------------
"$RCLONE" lsf "$REMOTO" --max-depth 1 >/dev/null || falla "no puedo listar $REMOTO (credenciales, red o bucket)"

TMP="$(mktemp -d "$DIR_TMP/respaldo-fuera.XXXXXX")"
# Lo que se sube va en subir/ (rclone check lo compara entero); la bitácora de check, fuera.
SUB="$TMP/subir"
mkdir -p "$SUB"
DIA_REMOTO="$REMOTO/$FECHA"
# En S3 una carpeta vacía no existe y en el backend local lsf falla: ambas = "nada subido".
REMOTOS="$("$RCLONE" lsf "$DIA_REMOTO" --files-only 2>/dev/null || true)"

subidos=0
saltados=0
for f in "${DUMPS[@]}"; do
  nombre="$(basename -- "$f")"
  (cd "$ORIGEN" && sha256sum -- "$nombre") >"$SUB/$nombre.sha256"

  if grep -qxF -- "$nombre.age" <<<"$REMOTOS" && grep -qxF -- "$nombre.sha256" <<<"$REMOTOS"; then
    if "$RCLONE" cat "$DIA_REMOTO/$nombre.sha256" 2>/dev/null | cmp -s - "$SUB/$nombre.sha256"; then
      log "ya estaba: $nombre"
      rm -f -- "$SUB/$nombre.sha256"
      saltados=$((saltados + 1))
      continue
    fi
    log "el dump $nombre cambió desde la subida anterior; se vuelve a subir"
  fi

  "$AGE" -R "$AGE_DESTINATARIOS" -o "$SUB/$nombre.age" -- "$f" || falla "age no pudo cifrar $nombre"
  # Primero el .age; el .sha256 al final marca la subida como completa.
  "$RCLONE" copyto "$SUB/$nombre.age" "$DIA_REMOTO/$nombre.age" || falla "no se pudo subir $nombre.age"
  "$RCLONE" copyto "$SUB/$nombre.sha256" "$DIA_REMOTO/$nombre.sha256" || falla "no se pudo subir $nombre.sha256"
  log "subido: $nombre ($(stat -c %s -- "$SUB/$nombre.age") bytes cifrados)"
  subidos=$((subidos + 1))
done

# --- 4. Verificar --------------------------------------------------------------------
if [[ $subidos -gt 0 ]]; then
  args_check=(check "$SUB" "$DIA_REMOTO" --one-way)
  [[ "$VERIFICAR_DESCARGA" == "1" ]] && args_check+=(--download)
  "$RCLONE" "${args_check[@]}" 2>>"$TMP/check.log" || {
    log "$(tail -n 20 "$TMP/check.log" 2>/dev/null)"
    falla "rclone check encontró diferencias entre lo local y $DIA_REMOTO"
  }
  log "verificado: $subidos archivo(s) coinciden con $DIA_REMOTO"
fi

# Comprobación final por listado: cada dump del día tiene su .age y su .sha256 arriba.
REMOTOS="$("$RCLONE" lsf "$DIA_REMOTO" --files-only)" || falla "no puedo listar $DIA_REMOTO"
for f in "${DUMPS[@]}"; do
  nombre="$(basename -- "$f")"
  grep -qxF -- "$nombre.age" <<<"$REMOTOS" || falla "después de subir, falta $nombre.age en $DIA_REMOTO"
  grep -qxF -- "$nombre.sha256" <<<"$REMOTOS" || falla "después de subir, falta $nombre.sha256 en $DIA_REMOTO"
done

# --- 5. Podar ------------------------------------------------------------------------
if [[ "$PODAR" == "1" ]]; then
  corte="$(date -d "$FECHA -$RETENCION_DIAS days" +%Y%m%d)"
  podados=0
  while IFS= read -r dir; do
    dia="${dir%/}"
    [[ "$dia" =~ ^[0-9]{8}$ ]] || continue   # solo carpetas de día; lo demás no se toca
    if [[ "$dia" < "$corte" ]]; then
      "$RCLONE" purge "$REMOTO/$dia" || falla "no se pudo podar $REMOTO/$dia (¿la llave no tiene permiso de borrar? usa PODAR=0 y la regla de ciclo de vida del bucket)"
      log "podado: $dia (anterior a $corte)"
      podados=$((podados + 1))
    fi
  done < <("$RCLONE" lsf "$REMOTO" --dirs-only)
  log "poda: $podados carpeta(s) anteriores a $corte"
else
  log "poda desactivada (PODAR=0): la retención la aplica el ciclo de vida del bucket"
fi

printf '%s %s subidos=%s ya_estaban=%s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$FECHA" "$subidos" "$saltados" >"$DIR_ESTADO/ultimo_exito"
log "OK: ${#DUMPS[@]} dump(s) del día fuera del servidor (subidos=$subidos, ya_estaban=$saltados)"

if [[ -n "$PING_EXITO_URL" ]] && command -v curl >/dev/null 2>&1; then
  curl -fsS -m 10 --retry 3 -o /dev/null "$PING_EXITO_URL" || log "aviso: no se pudo avisar a PING_EXITO_URL (el respaldo sí quedó)"
fi
