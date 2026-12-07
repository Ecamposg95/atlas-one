# Atlas ONE WMS — `wms.atlasone.com.mx`

La pantalla de Bodega publicada como aplicación aparte. Es el primer producto
con subdominio propio; sirve de molde para los que sigan.

## Qué es y qué no

- **Es** un segundo punto de entrada del mismo frontend: `frontend/wms/index.html`
  → `frontend/src/wms/` (entrada, armazón y rutas `/login`, `/bodega`,
  `/bodega/movimientos/:id`). Reutiliza las pantallas de `pages/bodega/`, los
  componentes de `components/ui/`, la sesión (`store/authStore.ts`) y el
  cliente de la API (`api/client.ts`).
- **No es** otro backend ni otra base. Habla con la misma API (`/api/bodegas`
  y `/api/auth`); los permisos los decide el backend igual que en `app.`.
- `/bodega` sigue existiendo en `app.atlasone.com.mx`. Las dos entradas enseñan
  la misma pantalla.

## Por qué aparte

Un push a `main` reconstruye la imagen y reinicia el único contenedor de la app:
la API deja de responder **entre 9 y 14 segundos** (medido en los cinco
despliegues del 2026-12-01 al 2026-12-04: del `Container atlas-one-prod Recreate`
al primer `/health` 200, con sondeo cada 5 s). WMS son archivos estáticos:

- `deploy-wms` (CI) los publica en cada push a `main`, sin tocar el contenedor.
- Si el push **solo** toca `frontend/wms/`, `frontend/src/wms/` o
  `frontend/vite.wms.config.ts`, el job `cambios` apaga `deploy-ionos`: la app
  no se redespliega. Cualquier otro archivo (incluidas las pantallas compartidas
  de `pages/bodega/`) despliega la app como siempre.

## Comandos

```bash
cd frontend
npm run dev:wms      # Vite en :5174, /api y /static → localhost:8000
npm run build:wms    # tsc + build a frontend/dist-wms/
```

## En el servidor

```
/srv/wms/
  actual -> releases/<sha>      # enlace relativo; cambia de un golpe (mv -T)
  releases/<sha>/               # index.html, assets/, version.txt — se guardan 3
```

Volver a la versión anterior: `ln -sfn releases/<sha anterior> /srv/wms/actual.n && mv -T /srv/wms/actual.n /srv/wms/actual`.

### Alta inicial (una sola vez, a mano)

**Estado 2026-12-04:** los tres pasos están hechos y `https://wms.atlasone.com.mx`
sirve con certificado de Let's Encrypt (respaldos `Caddyfile.bak-20261204-wms` y
`docker-compose.yml.bak-20261204-wms` en `/srv/caddy/`; recrear Caddy cortó menos
de 2 s). Si Caddy intentó el certificado antes de que existiera el DNS, un
`caddy reload` normal no lo reintenta («config is unchanged»): usa
`caddy reload --force`.

**Subdominios reservados.** `pos`, `erp`, `crm`, `analytics`, `commerce`,
`manufacturing`, `hcm` y `scm` ya tienen registro `A` (DNS only) y un bloque
común en el `Caddyfile` que los manda a `app.atlasone.com.mx` con redirección
**temporal** (respaldo `Caddyfile.bak-20261204-subdominios`). Al publicar un
producto: saca su nombre de esa lista y dale su bloque propio, como el de `wms`.
`financials` es un proyecto aparte (contenedor `financials`), no de este repo.

Hasta que estos tres pasos existan, `deploy-wms` publica en disco y deja un
aviso amarillo «todavía no sirve esta versión»; no falla.

1. **DNS** (Cloudflare): registro `A` `wms` → IP del VPS, en modo **DNS only**
   (nube gris), igual que `app` (ver `ionos-vps.md` § TLS).
2. **Montar la carpeta en Caddy**: en el compose de `/srv/caddy/`, añadir el
   volumen `/srv/wms:/srv/wms:ro` junto al de `/srv/landing` y recrear `caddy`.
   Ojo: reiniciar Caddy corta unos segundos a TODOS los sitios del servidor
   (`ionos-vps.md`); hazlo fuera de horario de tienda.
3. **Ruta en el `Caddyfile`** (el destino de `reverse_proxy` es el mismo que ya
   usa el bloque de `app.atlasone.com.mx`):

   ```caddyfile
   wms.atlasone.com.mx {
       encode zstd gzip

       # La API y los archivos del backend (favicon, fotos) son los de la app.
       @backend path /api/* /static/* /health
       handle @backend {
           reverse_proxy atlas-one-prod:8000
       }

       # Archivos con hash: no cambian nunca. Si falta uno, 404 (no el index).
       handle /assets/* {
           root * /srv/wms/actual
           header Cache-Control "public, max-age=31536000, immutable"
           file_server
       }

       handle {
           root * /srv/wms/actual
           header Cache-Control "no-cache"
           try_files {path} /index.html
           file_server
       }
   }
   ```

   Después: `docker exec caddy caddy reload --config /etc/caddy/Caddyfile`
   (recarga sin corte) y comprobar `curl https://wms.atlasone.com.mx/version.txt`.

## Sesión

Cada subdominio guarda su propia sesión (`localStorage` y la cookie
`access_token` son por dominio): quien ya entró en `app.` vuelve a escribir su
usuario en `wms.`. Compartirla exige emitir la cookie para `.atlasone.com.mx` y
recuperar la sesión desde ella al abrir; no está hecho.

## Límites conocidos

- El módulo `logistics` debe estar encendido en la organización
  (`require_module`), igual que para `/bodega` en `app.`.
- Sin manifiesto PWA propio: no se instala como aplicación.
- Un rol que no es de bodega puede iniciar sesión y ve «Tu usuario no tiene
  acceso a Bodega»; no se le redirige a `app.`.
