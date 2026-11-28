# Infraestructura — VPS IONOS `atlas-prod-01`

> Última actualización: 2026-11-28 — respaldos fuera del servidor (preparados, sin
> instalar). Revisión del servidor en vivo (lo que corre, respaldos, acceso): 2026-11-18.
> Corte de producción de Railway a este servidor: 2026-09-22.

**Este servidor es producción desde el 2026-09-22** (`app.atlasone.com.mx`, cliente
real cobrando — Kaory, Ginebra, Imaltzin, Eleven Fashion, Novedades America, entre
otras). También aloja la landing de Atlas ONE y otros proyectos con repositorio propio
(rmazh, hrflow, cortex-agent — ver "Qué corre ahí"). Railway ya no sirve producción de Atlas
One — ver [`deployment-map.md`](deployment-map.md): el proyecto `atlas-bos` ya no
existe en la cuenta de Railway (comprobado el 2026-11-18).

## El servidor

```
host    atlas-prod-01
ip      74.208.190.44
so      Ubuntu 24.04 LTS
specs   12 vCore · 24 GB RAM · 720 GB NVMe
acceso  ssh ionos     (alias en ~/.ssh/config de cada máquina → root@74.208.190.44)
```

El alias `ionos` no viene con el repo: cada máquina de trabajo lo define en su
`~/.ssh/config` con su propia llave, y esa llave pública debe estar en
`/root/.ssh/authorized_keys` del servidor.

```
Host ionos
    HostName 74.208.190.44
    User root
    IdentityFile ~/.ssh/id_ed25519
    IdentitiesOnly yes
```

**Dar acceso a una máquina nueva** (hecho así el 2026-11-18): desde una máquina que ya
entra, agregar la llave pública de la nueva con `>>` (nunca `>`: ese archivo también tiene
la llave de despliegue del CI y borrarla deja sin deploy a `main`):

```bash
ssh ionos 'echo "<contenido de id_ed25519.pub de la máquina nueva>" >> ~/.ssh/authorized_keys'
```

Si ninguna máquina entra, la consola KVM del panel de IONOS acepta la contraseña de root
aunque sshd no (la restricción de abajo es de sshd, no de la consola). Huella ED25519 del
servidor, para comprobar el primer contacto:
`SHA256:S8yZEYcvwfy9nzVsooXLMHQA1dx5wUDNgttiYyFAgRs`.

Acceso solo por llave pública: `PasswordAuthentication no` en
`/etc/ssh/sshd_config.d/01-hardening.conf`. `ufw` abierto únicamente en 22, 80 y
443 (tcp, más 443/udp para HTTP/3); `fail2ban` vigilando sshd.

> **El prefijo `01-` del archivo de hardening no es cosmético.** sshd resuelve
> por *primera coincidencia* y el `50-cloud-init.conf` de Ubuntu fuerza
> `PasswordAuthentication yes`. Un archivo `99-` no tendría ningún efecto y
> creerías estar protegido sin estarlo.

## Qué corre ahí

```
                       ┌──────────────────────────┐
      :443 ───────────▶│  caddy  (TLS automático) │
                       └────────────┬─────────────┘
                                    │  red docker "edge"
        ┌──────────────────┬────────┴─────────┬──────────────────────┐
        ▼                  ▼                  ▼                      ▼
  /srv/landing       atlas-one-prod         rmazh                  hrflow-*
  atlasone.com.mx    app.atlasone.com.mx    rmazh.atlasone.com.mx  hrflow.atlasone.com.mx
                     PRODUCCIÓN             (otro repositorio)     (otro repositorio)
                           │                  │                      │
                           └──────────────────┼──────────────────────┘
                                              ▼
                                    postgres (18-alpine), compartido
                                    ├ atlas_one_prod  ← main, datos reales de las tiendas
                                    ├ rmazh_prod
                                    └ hrflow_*
```

De este repositorio solo es `atlas-one-prod`. `rmazh`, `hrflow` (web, api, face, redis) y
`cortex-agent` son otros proyectos que comparten el servidor, el Caddy y el Postgres; su
operación (incluido si `rmazh` ya atiende tráfico real aquí o sigue en Railway) se
documenta en sus repositorios, no en este. Lo que importa desde Atlas One: **un reinicio
del servidor, de `caddy` o de `postgres` los tumba a todos a la vez.**

| Ruta | Contenido |
|---|---|
| `/srv/caddy/` | `Caddyfile` + compose del proxy |
| `/srv/apps/postgres/` | Postgres compartido (Atlas One, rmazh, hrflow), volumen `pgdata_v18` |
| `/srv/apps/atlas-one-prod/` | **Producción.** `src/` recibe el código por push de CI/CD (ver abajo); `docker-compose.yml` con `context: ./src` |
| `/srv/landing/` | Landing estática de `atlasone.com.mx`: un solo `index.html`, cuya fuente es `landing/index.html` de este repo (ver "Landing") |
| `/srv/apps/{rmazh,hrflow,cortex-agent}/` | Otros proyectos (repositorios propios) |
| `/srv/backups/` | Dumps + `pg_backup.sh` (cron diario 03:30 en `/etc/cron.d/pg-backup`, retención 14 días). **En el mismo disco**: la copia fuera del servidor está preparada pero sin instalar, ver "Respaldos fuera del servidor" |
| `/etc/atlas-respaldos/` | (al instalar) `respaldo.env`, `rclone.conf` y la llave pública age del respaldo fuera del servidor; solo root |

El entorno demo/beta (`atlas-one-beta`, base `atlas_one_beta`) que corrió aquí hasta el
2026-09-22 se retiró en el corte de producción — `app.atlasone.com.mx` sirve hoy
`atlas-one-prod`, no una demo. El 2026-10-22 se bajaron y borraron los contenedores
`atlas-one` (copia congelada de Kaory del 2026-07-28, semilla de la migración) y
`atlas-one-beta`, junto con sus imágenes y las imágenes sin contenedor (4.4 GB
recuperados): llevaban dos meses sin una sola petición que no fuera su propio
healthcheck y sin ruta en Caddy. Quedan en disco, por si hacen falta, sus carpetas
`/srv/apps/atlas-one{,-beta}/` (compose + `.env` + `src/`), sus volúmenes de fotos
(`atlas-one_*`, `atlas-one-beta_*`) y las bases `atlas_one` (26 MB) y `atlas_one_beta`
(14 MB, cuentas QA). Para revivir un demo: `docker compose up -d --build` en esa carpeta
y una ruta nueva en el `Caddyfile`. De Atlas One solo corre `atlas-one-prod`.

**No hay QA ni beta en marcha** (comprobado el 2026-11-18), aunque el servidor lo
aparente: las carpetas `/srv/apps/atlas-one{,-beta}/` no se tocan desde el 2026-07-29,
`atlas_one_beta` tiene 13 organizaciones de prueba y cero conexiones, y el encabezado del
`Caddyfile` conserva un comentario viejo ("rama staging … base demo atlas_one_beta") que
ya no describe la ruta de `app.atlasone.com.mx`. Lo único vivo de ese entorno es su dump
nocturno. Un cambio se prueba hoy en local o contra una base de ensayo, no en un beta.

## Redesplegar

**Automático:** cada push a `main` dispara `.github/workflows/ci.yml`, job
`deploy-ionos` — ver [`../DEPLOY.md`](../DEPLOY.md) para el pipeline completo (envía el
código por `tar`+SSH con una llave de despliegue dedicada, construye, levanta, verifica
el commit desplegado y el `/health`). Ya no se usa `git archive`/`scp` manual ni una
llave de despliegue de GitHub *en* el servidor: el código entra por push desde el
runner de CI, no por `git pull` local.

**Manual (rollback o depuración), mismo destino que usa CI:**

```bash
# Vaciar el código fuente antes (app/static se respeta): tar -x no borra lo que
# el repo dejó de tener y un archivo huérfano puede tirar el build de tsc.
ssh ionos 'cd /srv/apps/atlas-one-prod/src && rm -rf frontend/src frontend/public scripts && find app -mindepth 1 -maxdepth 1 ! -name static -exec rm -rf {} +'
git archive --format=tar HEAD | ssh ionos 'tar -x -C /srv/apps/atlas-one-prod/src'
# El job de CI escribe este archivo; a mano hay que escribirlo o el contenedor seguirá
# anunciando el commit anterior.
git rev-parse HEAD | ssh ionos 'cat > /srv/apps/atlas-one-prod/src/.commit_desplegado'
ssh ionos 'cd /srv/apps/atlas-one-prod && docker compose build && docker compose up -d'
```

El `build` y el `up -d` van **juntos**: construir sin levantar deja el contenedor
corriendo la imagen vieja, y `docker inspect -f "{{.State.StartedAt}}"` lo delata
sin necesidad de adivinar. Verifica siempre contra el contenedor, no contra el
`src/` del servidor:

```bash
ssh ionos 'docker exec atlas-one-prod cat /app/.commit_desplegado'
ssh ionos 'docker exec atlas-one-prod grep -c "<algo del cambio>" /app/app/routers/<archivo>.py'
```

El `.env` **no** entra en la imagen: lo aporta `env_file:` del `docker-compose.yml` del
servidor en tiempo de ejecución.

## Landing (`atlasone.com.mx`)

Caddy sirve `/srv/landing` tal cual (`file_server`). Es **un solo archivo**,
`index.html`, sin imágenes ni build: la fuente vive en `landing/index.html` de este
repo desde el 2026-11-18 (identidad Atlas Horizon; antes no tenía fuente versionada).

**El pipeline no la publica.** `deploy-ionos` solo reconstruye `atlas-one-prod`; el
archivo viaja en el repo pero nadie lo copia a `/srv/landing`. Publicar es manual, con
respaldo antes y por archivo temporal + `mv` para que nadie reciba medio archivo:

```bash
ssh ionos 'cp -p /srv/landing/index.html /srv/backups/landing_index_antes_de_<qué>_<fecha>.html'
git show main:landing/index.html | ssh ionos 'cat > /srv/landing/index.html.nuevo \
  && chown 1000:1000 /srv/landing/index.html.nuevo && chmod 644 /srv/landing/index.html.nuevo \
  && mv /srv/landing/index.html.nuevo /srv/landing/index.html'
# Verificar que el dominio sirve exactamente lo del repo (las dos huellas deben coincidir):
git show main:landing/index.html | sha256sum; curl -s https://atlasone.com.mx/ | sha256sum
```

Se publica desde `main` (`git show main:…`), no desde el árbol de trabajo, para que lo
servido siempre corresponda a un commit. Volver atrás = copiar el respaldo de regreso.
El respaldo de la landing anterior (añil y ticket térmico) es
`/srv/backups/landing_index_antes_de_horizon_20261118.html`; como no termina en `.dump`,
la retención de 14 días no lo borra.

## TLS

Caddy pide y renueva los certificados de Let's Encrypt solo. Los registros DNS
viven en Cloudflare y **deben estar en modo "DNS only" (nube gris)**: con el
proxy naranja, Cloudflare termina el TLS y Caddy nunca completa el desafío.

## Base de datos

Postgres **18**, no 17. Producción corre 18-alpine y el `docker-compose.yml` de
desarrollo aún dice `postgres:17-alpine`.

> Postgres 18 monta el volumen en `/var/lib/postgresql`, **no** en
> `/var/lib/postgresql/data`. Con la ruta antigua el contenedor entra en bucle de
> reinicio con un mensaje sobre "unused mount/volume".

Respaldos automáticos de todas las bases a `/srv/backups`, diarios a las 03:30,
con 14 días de retención. El cron no está en el `crontab` de root sino en
`/etc/cron.d/pg-backup` (bitácora en `/var/log/pg-backup.log`); `crontab -l` vacío no
significa que no haya respaldo. Comprobar el de hoy:

```bash
ssh ionos 'ls -lht /srv/backups | grep atlas_one_prod | head -3'
```

> **Estos respaldos viven en el mismo disco que la base.** Si el servidor se pierde
> (disco, cuenta de IONOS, intrusión con root, un `rm` equivocado), se pierden la base y
> sus 14 días de dumps a la vez. La copia cifrada fuera del servidor está preparada en
> `scripts/infra/` pero **no está instalada** hasta que se haga el alta de "Respaldos
> fuera del servidor" (abajo); mientras tanto, este riesgo sigue abierto.

La retención solo borra `*.dump`. Los respaldos manuales previos a una escritura
(`atlas_one_prod_antes_de_<qué>_<fecha>.sql.gz`, ver
[`../playbooks/altas-de-clientes.md`](../playbooks/altas-de-clientes.md)) **no caducan
solos**: hay que borrarlos a mano cuando ya no sirvan.

El script respalda **todas** las bases del Postgres, también las de ensayo. Al
2026-11-18 seguían vivas `atlas_one_ensayo_taza`, `atlas_one_ensayo_taza2`,
`rmazh_ensayo` y `rmazh_ensayo2` (~1.5 GB entre las cuatro, más su dump de cada noche);
una base de ensayo se borra al terminar el ensayo.

## Respaldos fuera del servidor

> Estado al 2026-11-28: **preparado en el repo, sin instalar en el servidor.** Hasta que
> alguien haga el alta de abajo, el único respaldo es el de `/srv/backups`, en el mismo
> disco.

Cada noche, 45 minutos después del dump local, `scripts/infra/respaldo_fuera.sh` cifra
los dumps del día y los sube a un bucket S3 compatible (Backblaze B2, o Cloudflare R2),
con 30 días de retención allá:

```
03:30  pg_backup.sh   → /srv/backups/<base>_<AAAAMMDD>_<HHMM>.dump   (14 días, mismo disco)
04:15  respaldo_fuera → age -R llave pública → rclone → bucket/atlas-prod-01/<AAAAMMDD>/
                          <dump>.age      el dump cifrado
                          <dump>.sha256   huella del dump sin cifrar (para verificar al bajar)
```

| Archivo del repo | Dónde va en el servidor |
|---|---|
| `scripts/infra/respaldo_fuera.sh` | `/usr/local/sbin/respaldo_fuera.sh` (root, 700) |
| `scripts/infra/respaldo-fuera.cron` | `/etc/cron.d/respaldo-fuera` (root, 644; sin punto en el nombre o cron lo ignora) |
| `scripts/infra/respaldo.env.ejemplo` | `/etc/atlas-respaldos/respaldo.env` (root, 600) |
| `scripts/infra/restaurar_desde_fuera.sh` | **No va al servidor**: corre donde está la llave privada |
| `scripts/infra/test_respaldo_fuera.sh` | Tampoco: prueba local contra un bucket en un directorio temporal |

Igual que la landing, **el pipeline no instala nada de esto**: `deploy-ionos` solo
reconstruye `atlas-one-prod`, y `src/scripts` del servidor se vacía en cada deploy, así
que el script no se corre desde ahí sino desde `/usr/local/sbin`.

**Por qué `age` con solo la llave pública en el servidor** (y no un remoto `crypt` de
rclone): `crypt` cifra con una contraseña que tiene que vivir en el `rclone.conf` del
servidor, así que quien se lleve el servidor descifra todos los respaldos del bucket.
Con `age` el servidor solo puede *cifrar*; la llave privada vive fuera (gestor de
contraseñas) y un servidor robado no lee ni un respaldo viejo. De paso, el `.age` es un
archivo normal: se puede bajar y descifrar sin rclone.

**Qué garantiza el script:** falla (código ≠ 0, renglón `ERROR` en la bitácora) si no hay
dumps del día, si falta el de `atlas_one_prod`, si un dump cambió hace menos de 10 minutos
(pg_backup sigue escribiendo), si encuentra una llave privada en el servidor, si no puede
listar el bucket, o si `rclone check` no cuadra lo subido. Es idempotente: si el
`.sha256` de arriba coincide con el dump local, no lo vuelve a subir; correrlo dos veces
el mismo día no duplica, y si un dump se regeneró sube solo ese. Una corrida a la vez
(`flock`). Solo mira `/srv/backups` en primer nivel: los `.sql.gz` manuales previos a una
escritura y la carpeta `/srv/backups/rmazh/` no suben.

### Alta (una sola vez)

Lo hace el dueño; nada de esto lo puede hacer un agente sin las cuentas.

**1. Bucket y llave (Backblaze B2, recomendado).** B2 deja crear una llave que escribe
pero **no puede borrar**: un servidor robado no puede vaciar el bucket.

- Crear el bucket `atlas-respaldos-prod`, **privado**, con **Object Lock** activado y
  retención por omisión de 30 días en modo *Governance* (los archivos no se pueden borrar
  ni sobrescribir antes de 30 días, ni con la llave del servidor).
- Regla de ciclo de vida: ocultar archivos a los 31 días de subidos y borrar los ocultos
  1 día después (`daysFromUploadingToHiding: 31`, `daysFromHidingToDeleting: 1`). Esa
  regla es la retención; el script no borra (`PODAR=0`).
- Llave de aplicación **restringida a ese bucket** con `listBuckets, listFiles, readFiles,
  writeFiles` y **sin `deleteFiles`**. Leer no es riesgo: lo de arriba está cifrado y el
  servidor no tiene con qué descifrarlo; el script lo usa para la huella y `rclone check`.
  Con la CLI: `b2 key create --bucket atlas-respaldos-prod atlas-prod-01-respaldos
  listBuckets,listFiles,readFiles,writeFiles`. Guardar `keyID` y `applicationKey`.
- Otra llave **solo de lectura** (`listBuckets, listFiles, readFiles`) para la máquina
  donde se restaura.

*Si se usa Cloudflare R2:* el token de R2 "Object Read & Write" del bucket también puede
borrar. Compensarlo con un *bucket lock* de 30 días y una regla de ciclo de vida que borre
a los 31; con esas dos reglas `PODAR=0` igual. Si no hay bucket lock, `PODAR=1` y el script
poda las carpetas de día con más de 30 días.

**2. Par de llaves age, FUERA del servidor** (en la laptop del dueño):

```bash
age-keygen -o atlas-respaldos.key       # imprime "Public key: age1..."
age-keygen -y atlas-respaldos.key       # la pública, para el servidor
```

`atlas-respaldos.key` (empieza con `AGE-SECRET-KEY-`) es la **única** forma de leer los
respaldos: guardarla en el gestor de contraseñas como archivo adjunto y en una segunda
copia fuera de línea (USB en un cajón). Si se pierde, los respaldos del bucket son ruido.
Se puede proteger con contraseña: `age -p -o atlas-respaldos.key.age atlas-respaldos.key`
(age la pide al descifrar). Para que una segunda persona pueda restaurar sin compartir
la llave, generar otro par y poner las dos públicas en `destinatarios.age`, una por línea.

**3. Instalar en el VPS** (Ubuntu 24.04 trae los dos en `universe`):

```bash
ssh ionos 'apt-get update && apt-get install -y age rclone'
ssh ionos 'install -d -m 700 /etc/atlas-respaldos /var/lib/atlas-respaldos'
# Llave PÚBLICA (la línea age1...), nunca la privada: el script se niega a correr si la ve.
echo 'age1...' | ssh ionos 'cat > /etc/atlas-respaldos/destinatarios.age && chmod 600 /etc/atlas-respaldos/destinatarios.age'
# Script, cron y configuración, siempre desde main:
git show main:scripts/infra/respaldo_fuera.sh | ssh ionos 'cat > /usr/local/sbin/respaldo_fuera.sh && chmod 700 /usr/local/sbin/respaldo_fuera.sh'
git show main:scripts/infra/respaldo.env.ejemplo | ssh ionos 'cat > /etc/atlas-respaldos/respaldo.env && chmod 600 /etc/atlas-respaldos/respaldo.env'
```

`/etc/atlas-respaldos/rclone.conf` (root, 600) con la llave del paso 1. Escribirlo en el
servidor con `nano`, no pegarlo en un chat ni en el repo:

```ini
[respaldos]
type = b2
account = <keyID>
key = <applicationKey>
hard_delete = false
```

Para R2 la sección es `type = s3`, `provider = Cloudflare`, `access_key_id`,
`secret_access_key`, `endpoint = https://<account_id>.r2.cloudflarestorage.com`,
`acl = private`, `no_check_bucket = true`.

Revisar `respaldo.env`: `REMOTO=respaldos:atlas-respaldos-prod/atlas-prod-01`, `PODAR=0`
con Object Lock + ciclo de vida, y en `OBLIGATORIAS` las bases sin las que la noche cuenta
como fallida (comprobar los nombres con `ls /srv/backups`).

**4. Primera corrida a mano y luego el cron:**

```bash
ssh ionos '/usr/local/sbin/respaldo_fuera.sh && cat /var/lib/atlas-respaldos/ultimo_exito'
ssh ionos 'rclone --config /etc/atlas-respaldos/rclone.conf lsl respaldos:atlas-respaldos-prod/atlas-prod-01/$(date +%Y%m%d)'
ssh ionos '/usr/local/sbin/respaldo_fuera.sh'      # la segunda dice "ya estaba" en todo
git show main:scripts/infra/respaldo-fuera.cron | ssh ionos 'cat > /etc/cron.d/respaldo-fuera && chmod 644 /etc/cron.d/respaldo-fuera'
```

Antes de dar el alta por terminada, hacer la prueba de restauración de abajo una vez. Un
respaldo que nunca se restauró no es un respaldo.

### Prueba de restauración (mensual, primer lunes)

En la laptop donde está la llave privada, con rclone configurado con la llave **de solo
lectura** (un `respaldo.env` propio con `REMOTO` y `RCLONE_CONFIG`):

```bash
export RESPALDO_CONF=~/atlas-respaldos/respaldo.env
scripts/infra/restaurar_desde_fuera.sh --listar                       # días disponibles
scripts/infra/restaurar_desde_fuera.sh --fecha <AAAAMMDD> --base atlas_one_prod \
    --identidad ~/atlas-respaldos/atlas-respaldos.key --destino /tmp/restauracion
```

Baja, descifra, comprueba la huella contra la del servidor e imprime los comandos para
restaurar en una base de **ensayo** (`restauracion_atlas_one_prod_<fecha>`), en un
Postgres 18 desechable local o en el compartido del VPS. Nunca sobre `atlas_one_prod`.
Pasa si `pg_restore` termina sin errores y `SELECT count(*) FROM sales_documents` da lo
mismo que producción tenía esa noche (cerca de lo de hoy menos las ventas del día). Borrar
la base de ensayo y los `.dump` descifrados al terminar: son datos reales de las tiendas.
Anotar la fecha y el resultado aquí:

| Fecha | Día restaurado | Resultado |
|---|---|---|
| — | — | pendiente (primera prueba al hacer el alta) |

### Qué vigilar

- **Que corrió hoy:** `cat /var/lib/atlas-respaldos/ultimo_exito` debe tener la fecha de
  hoy después de las 04:15. Si existe `/srv/backups/check_health.sh`, sumarle la misma
  comprobación que ya hace con el dump de `atlas_one_prod` (desde las 05:00, para que
  no avise de madrugada antes de que el cron corra):

  ```bash
  if [ "$(date +%H)" -ge 5 ] && ! grep -qs "$(date +%Y%m%d)" /var/lib/atlas-respaldos/ultimo_exito; then
    FALLAS="${FALLAS}\nNo subió el respaldo fuera del servidor de hoy"
  fi
  ```
- **Aviso sin depender del servidor:** `PING_EXITO_URL` en `respaldo.env` (healthchecks.io
  gratis, o similar) recibe un ping solo cuando todo salió bien; si un día no llega,
  el servicio avisa por correo. Es la única alarma que también suena si el servidor
  entero desaparece.
- **Bitácora:** `/var/log/respaldo-fuera.log` y syslog (`journalctl -t respaldo-fuera`).
  Buscar `ERROR`.
- **El bucket:** que el tamaño crezca y se estabilice en ~30 días de dumps (la regla de
  ciclo de vida funcionando), y la factura del proveedor.
- **La llave privada:** que siga en el gestor de contraseñas. Probarla en la restauración
  mensual es la forma de saberlo.

## Monitoreo

Los eventos de Docker (`die`, `oom`, `health_status`) son la señal de caída.
En Docker 29 el campo de la plantilla es `{{.Action}}`; `{{.Status}}` fue
eliminado y hace que `docker events` falle al instante — un monitor construido
así queda mudo, y el silencio se ve igual que "todo bien".

```bash
docker events --filter event=die --filter event=oom --filter event=health_status \
  --format "{{.Actor.Attributes.name}} :: {{.Action}} :: exit={{.Actor.Attributes.exitCode}}"
```

## Pendientes

- ~~Llave de despliegue de GitHub en el servidor para hacer `git pull` en el propio
  VPS~~ — resuelto distinto de lo previsto: el código llega por `tar`+SSH desde el
  runner de CI (una llave de despliegue en GitHub Actions, no en el servidor), ver
  `docs/DEPLOY.md`.
- Reverse DNS (PTR) de la IP hacia `atlas-prod-01.atlasone.com.mx`
- `rmazh.mx` (servidor **74.208.195.59**, distinto a este) tiene el certificado
  vencido desde el 2026-07-19 y ese dominio se imprime en cada ticket
- ~~Apagar el proyecto `atlas-bos` en Railway~~ — al 2026-11-18 ya no aparece en la
  cuenta y `atlas-one.up.railway.app` responde 404. **Ya no hay rollback a Railway**: el
  único camino de vuelta es el de `docs/DEPLOY.md §4` más los respaldos de `/srv/backups`
  (y, cuando se instale, la copia del bucket).
- **Respaldos fuera del servidor: preparados, sin instalar.** Scripts en `scripts/infra/`
  desde el 2026-11-28; falta el alta de "Respaldos fuera del servidor" (bucket, llaves,
  instalación, primera prueba de restauración). Hasta entonces los respaldos viven solo
  en el mismo disco que la base.
- **Actualizaciones y reinicio del servidor.** Al 2026-11-18: 112 días encendido, 57
  actualizaciones por aplicar y `/var/run/reboot-required` presente. Hacerlo fuera del
  horario de las tiendas; reinicia también rmazh y hrflow.
- Borrar las bases de ensayo que ya cumplieron (ver "Base de datos") y decidir el destino
  de los restos del demo: bases `atlas_one` y `atlas_one_beta`, sus carpetas, sus
  volúmenes y el comentario viejo del `Caddyfile`.
