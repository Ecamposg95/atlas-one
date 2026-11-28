#!/usr/bin/env bash
# test_respaldo_fuera.sh — prueba de punta a punta de respaldo_fuera.sh y
# restaurar_desde_fuera.sh contra un "bucket" en un directorio temporal.
#
# Uso:  scripts/infra/test_respaldo_fuera.sh [--dobles]
#
# Con rclone y age instalados usa los de verdad (remoto rclone de tipo `local` y una
# llave age generada para la prueba). Sin ellos, o con --dobles, usa dobles mínimos de
# rclone/age escritos aquí abajo: prueban la lógica del script (qué sube, qué salta,
# qué poda, qué falla), no el cifrado real. Todo vive en un mktemp -d que se borra al
# final; nada toca el repo ni /srv. No necesita root.

set -euo pipefail

AQUI="$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SUBIR="$AQUI/respaldo_fuera.sh"
BAJAR="$AQUI/restaurar_desde_fuera.sh"

DOBLES=0
[[ "${1:-}" == "--dobles" ]] && DOBLES=1
if ! command -v rclone >/dev/null 2>&1 || ! command -v age >/dev/null 2>&1 || ! command -v age-keygen >/dev/null 2>&1; then
  DOBLES=1
fi

T="$(mktemp -d "${TMPDIR:-/tmp}/test-respaldo-fuera.XXXXXX")"
trap 'rm -rf -- "$T"' EXIT
mkdir -p "$T/origen" "$T/bucket" "$T/etc" "$T/estado" "$T/tmp" "$T/bin"

# --- Dobles de rclone y age -----------------------------------------------------------
if [[ $DOBLES -eq 1 ]]; then
  cat >"$T/bin/rclone" <<'EOF'
#!/usr/bin/env bash
# Doble de rclone: solo los subcomandos y banderas que usan los scripts.
set -euo pipefail
ruta() { local r="$1"; echo "${r#*:}"; }
cmd="$1"; shift
pos=(); files=0; dirs=0; include=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --files-only) files=1; shift ;;
    --dirs-only) dirs=1; shift ;;
    --max-depth) shift 2 ;;
    --one-way|--download) shift ;;
    --include) include="$2"; shift 2 ;;
    *) pos+=("$1"); shift ;;
  esac
done
case "$cmd" in
  lsf)
    d="$(ruta "${pos[0]}")"; [[ -d "$d" ]] || { echo "directory not found" >&2; exit 3; }
    for e in "$d"/*; do
      [[ -e "$e" ]] || continue
      if [[ -d "$e" ]]; then [[ $files -eq 1 ]] || echo "$(basename "$e")/"
      else [[ $dirs -eq 1 ]] || basename "$e"; fi
    done ;;
  lsl) ls -l "$(ruta "${pos[0]}")" ;;
  cat) cat "$(ruta "${pos[0]}")" ;;
  copyto) d="$(ruta "${pos[1]}")"; mkdir -p "$(dirname "$d")"; cp "$(ruta "${pos[0]}")" "$d" ;;
  copy)
    s="$(ruta "${pos[0]}")"; d="$(ruta "${pos[1]}")"; [[ -d "$s" ]] || exit 3; mkdir -p "$d"
    for e in "$s"/*; do
      [[ -f "$e" ]] || continue
      # shellcheck disable=SC2053
      [[ -z "$include" || "$(basename "$e")" == $include ]] && cp "$e" "$d/"
    done ;;
  check)
    s="$(ruta "${pos[0]}")"; d="$(ruta "${pos[1]}")"; mal=0
    for e in "$s"/*; do
      [[ -f "$e" ]] || continue
      n="$(basename "$e")"
      cmp -s "$e" "$d/$n" || { echo "ERROR : $n: differ" >&2; mal=1; }
    done
    exit $mal ;;
  purge) rm -rf -- "$(ruta "${pos[0]}")" ;;
  *) echo "doble de rclone: subcomando no soportado $cmd" >&2; exit 9 ;;
esac
EOF
  cat >"$T/bin/age" <<'EOF'
#!/usr/bin/env bash
# Doble de age: "cifra" anteponiendo una cabecera y pasando el contenido a base64.
set -euo pipefail
modo=cifrar; sal=""; ent=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -R|-i) shift 2 ;;
    -d) modo=descifrar; shift ;;
    -o) sal="$2"; shift 2 ;;
    --) ent="$2"; shift 2 ;;
    *) ent="$1"; shift ;;
  esac
done
if [[ $modo == cifrar ]]; then
  { echo "DOBLE-AGE"; base64 <"$ent"; } >"$sal"
else
  [[ "$(head -n1 "$ent")" == DOBLE-AGE ]] || { echo "no es un archivo age" >&2; exit 1; }
  tail -n +2 "$ent" | base64 -d >"$sal"
fi
EOF
  chmod +x "$T/bin/rclone" "$T/bin/age"
  echo "age1doblequesolosirveparalaprueba" >"$T/etc/destinatarios.age"
  echo "IDENTIDAD-DOBLE" >"$T/identidad.age"
  MODO="dobles de rclone/age"
else
  age-keygen -o "$T/identidad.age" 2>/dev/null
  age-keygen -y "$T/identidad.age" >"$T/etc/destinatarios.age"
  MODO="rclone $(rclone version | head -n1 | awk '{print $2}') y age $(age --version) reales"
fi
export PATH="$T/bin:$PATH"

printf '[prueba]\ntype = local\n' >"$T/etc/rclone.conf"
cat >"$T/etc/respaldo.env" <<EOF
ORIGEN=$T/origen
REMOTO=prueba:$T/bucket/atlas-prod-01
RCLONE_CONFIG=$T/etc/rclone.conf
AGE_DESTINATARIOS=$T/etc/destinatarios.age
RETENCION_DIAS=30
PODAR=1
BITACORA=$T/respaldo-fuera.log
SYSLOG=0
DIR_ESTADO=$T/estado
DIR_TMP=$T/tmp
CANDADO=$T/candado
EOF
export RESPALDO_CONF="$T/etc/respaldo.env"
B="$T/bucket/atlas-prod-01"
mkdir -p "$B"

# --- Utilidades -----------------------------------------------------------------------
pasan=0
ok() { echo "  ok  $*"; pasan=$((pasan + 1)); }
mal() { echo "  MAL $*" >&2; echo "--- bitácora ---" >&2; tail -n 30 "$T/respaldo-fuera.log" >&2 || true; exit 1; }
debe_fallar() {  # debe_fallar "<texto esperado en la bitácora>" [args...]
  local esperado="$1"; shift
  if "$SUBIR" "$@" 2>/dev/null; then mal "debió fallar ($esperado)"; fi
  tail -n 2 "$T/respaldo-fuera.log" | grep -qF -- "$esperado" || mal "falló, pero no por \"$esperado\""
}
dump() {  # dump <nombre> : contenido aleatorio, escrito hace una hora
  head -c "$((20000 + RANDOM))" /dev/urandom >"$T/origen/$1"
  touch -d '-1 hour' "$T/origen/$1"
}

HOY="$(date +%Y%m%d)"
VIEJO="$(date -d "$HOY -31 days" +%Y%m%d)"
RECIENTE="$(date -d "$HOY -29 days" +%Y%m%d)"

echo "Probando respaldo fuera del servidor ($MODO) en $T"

# 1. Subida inicial + poda
dump "atlas_one_prod_${HOY}_0330.dump"
dump "rmazh_prod_${HOY}_0330.dump"
dump "atlas_one_prod_${VIEJO}_0330.dump"          # de otro día: no se sube hoy
echo "manual" >"$T/origen/atlas_one_prod_antes_de_algo_${HOY}.sql.gz"
mkdir -p "$B/$VIEJO" "$B/$RECIENTE" "$B/otros"
echo x >"$B/$VIEJO/viejo.dump.age"; echo x >"$B/$RECIENTE/reciente.dump.age"; echo x >"$B/otros/nota.txt"

"$SUBIR" 2>/dev/null || mal "la primera corrida falló"
for n in "atlas_one_prod_${HOY}_0330.dump" "rmazh_prod_${HOY}_0330.dump"; do
  [[ -s "$B/$HOY/$n.age" && -s "$B/$HOY/$n.sha256" ]] || mal "no subió $n"
  cmp -s "$B/$HOY/$n.age" "$T/origen/$n" && mal "$n subió sin cifrar"
done
[[ "$(find "$B/$HOY" -type f | wc -l)" -eq 4 ]] || mal "subió archivos de más: $(ls "$B/$HOY")"
ok "sube cifrados los dos dumps de hoy (y solo esos) con su huella"
[[ ! -e "$B/$VIEJO" ]] || mal "no podó la carpeta de hace 31 días"
[[ -e "$B/$RECIENTE" && -e "$B/otros/nota.txt" ]] || mal "podó de más"
ok "poda lo de más de 30 días y respeta lo reciente y lo que no es carpeta de día"
grep -q "subidos=2" "$T/estado/ultimo_exito" || mal "no escribió ultimo_exito"
ok "deja la marca ultimo_exito"

# 2. Idempotencia
touch -d '-2 hours' "$B/$HOY"/*
antes="$(stat -c '%Y %s' "$B/$HOY"/* | sha256sum)"
"$SUBIR" 2>/dev/null || mal "la segunda corrida falló"
[[ "$(stat -c '%Y %s' "$B/$HOY"/* | sha256sum)" == "$antes" ]] || mal "la segunda corrida volvió a subir"
grep -q "subidos=0 ya_estaban=2" "$T/estado/ultimo_exito" || mal "la segunda corrida no reportó 2 ya subidos"
ok "una segunda corrida el mismo día no vuelve a subir nada"

# 3. Un dump regenerado se vuelve a subir, solo ese
dump "rmazh_prod_${HOY}_0330.dump"
"$SUBIR" 2>/dev/null || mal "la corrida con dump cambiado falló"
grep -q "subidos=1 ya_estaban=1" "$T/estado/ultimo_exito" || mal "no resubió solo el dump cambiado"
ok "si un dump cambia, se vuelve a subir solo ese"

# 4. Restauración de ida y vuelta
"$BAJAR" --fecha "$HOY" --identidad "$T/identidad.age" --destino "$T/rest" >"$T/rest.out" 2>&1 || { cat "$T/rest.out"; mal "la restauración falló"; }
for n in "atlas_one_prod_${HOY}_0330.dump" "rmazh_prod_${HOY}_0330.dump"; do
  cmp -s "$T/rest/$n" "$T/origen/$n" || mal "$n restaurado no es idéntico al original"
done
grep -q "restauracion_atlas_one_prod_${HOY}" "$T/rest.out" || mal "no imprimió la base de ensayo"
grep -q "pg_restore" "$T/rest.out" || mal "no imprimió cómo restaurar"
ok "baja, descifra y verifica: idénticos byte a byte; imprime la receta de ensayo"
"$BAJAR" --fecha "$HOY" --identidad "$T/identidad.age" --destino "$T/rest_base" --base rmazh_prod >/dev/null 2>&1 || mal "--base falló"
[[ "$(find "$T/rest_base" -maxdepth 1 -name '*.dump' | wc -l)" -eq 1 ]] || mal "--base no filtró"
ok "--base baja solo esa base"

# 5. Restauración detecta un archivo dañado en el bucket
cp "$B/$HOY/rmazh_prod_${HOY}_0330.dump.sha256" "$T/sha.bak"
printf '%064d  %s\n' 0 "rmazh_prod_${HOY}_0330.dump" >"$B/$HOY/rmazh_prod_${HOY}_0330.dump.sha256"
if "$BAJAR" --fecha "$HOY" --identidad "$T/identidad.age" --destino "$T/rest2" >/dev/null 2>&1; then
  mal "la restauración aceptó una huella que no coincide"
fi
cp "$T/sha.bak" "$B/$HOY/rmazh_prod_${HOY}_0330.dump.sha256"
ok "la restauración rechaza un dump cuya huella no coincide"

# 6. Fallas que deben salir con código distinto de 0
debe_fallar "no hay dumps del día" --fecha 20000101
ok "falla si no hay dumps del día"
rm "$T/origen/atlas_one_prod_${HOY}_0330.dump"
debe_fallar "falta el dump del día de la base obligatoria atlas_one_prod"
ok "falla si falta el dump de atlas_one_prod"
dump "atlas_one_prod_${HOY}_0330.dump"; touch "$T/origen/atlas_one_prod_${HOY}_0330.dump"
debe_fallar "cambió hace menos de 10 min"
ok "falla si un dump cambió hace menos de 10 minutos"
touch -d '-1 hour' "$T/origen/atlas_one_prod_${HOY}_0330.dump"
cp "$T/etc/destinatarios.age" "$T/pub.bak"
echo "AGE-SECRET-KEY-1FALSA" >>"$T/etc/destinatarios.age"
debe_fallar "contiene una llave PRIVADA"
cp "$T/pub.bak" "$T/etc/destinatarios.age"
ok "falla si en el servidor hay una llave privada"
sed -i "s#^REMOTO=.*#REMOTO=prueba:$T/no-existe#" "$RESPALDO_CONF"
debe_fallar "no puedo listar"
ok "falla si no puede listar el remoto"
grep -q "FALLA: terminó con código" "$T/respaldo-fuera.log" || mal "las fallas no quedan en la bitácora"
ok "las fallas quedan en la bitácora"

echo "OK: $pasan comprobaciones ($MODO)"
