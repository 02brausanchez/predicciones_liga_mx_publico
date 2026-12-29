# Predicciones Liguilla Liga MX

Aplicación web progresiva (PWA) para que los clientes de dos establecimientos —**Los Peques** y **El Nuevo Milenio**— pronostiquen el marcador exacto de los partidos de la **Liguilla de la Liga MX** y ganen un premio canjeable en el local.

- Sin registro ni datos personales: cada participante se identifica con un UUID v4 anónimo generado en su navegador.
- Datos aislados por establecimiento: las predicciones, códigos y encargados de un negocio nunca se mezclan con los del otro.
- Alcance exclusivo: fase de eliminación (Cuartos de Final, Semifinales y Final).

## Contenido

- [Rutas de la aplicación](#rutas-de-la-aplicación)
- [Funcionalidades (v2.2)](#funcionalidades-v22)
- [Arquitectura](#arquitectura)
- [Tecnologías](#tecnologías)
- [Estructura de `desarrollo/`](#estructura-de-desarrollo)
- [Configuración local](#configuración-local)
- [Pruebas](#pruebas)
- [Despliegue en DigitalOcean](#despliegue-en-digitalocean)
- [Operación y mantenimiento](#operación-y-mantenimiento)
- [Créditos y activos gráficos](#créditos-y-activos-gráficos)

## Rutas de la aplicación

Las tres rutas son independientes; cada negocio tiene su propio código QR.

| Ruta | Quién la usa | Qué hace |
| --- | --- | --- |
| `/p/los-peques` | Clientes de Los Peques | Aceptar reglas, pronosticar, ver historial, llave de Liguilla y recompensas. |
| `/p/el-nuevo-milenio` | Clientes de El Nuevo Milenio | Lo mismo, con datos, horario y premio propios del negocio. |
| `/personal` | Encargados y Administrador | Acceso con selector de rol: PIN de 4 dígitos por encargado o contraseña maestra del Administrador. |

Horario de participación inicial: Los Peques de 11:00 a 19:00 y El Nuevo Milenio de 18:00 a 00:00 (hora de `America/Mexico_City`). El Administrador puede habilitar o deshabilitar cada negocio de forma independiente.

## Funcionalidades (v2.2)

### Participación del cliente

- Modal obligatorio de reglas con botón único **"Ok / Entendido"** antes de consultar partidos, pronosticar o activar notificaciones.
- Pronóstico individual por partido (goles enteros de 0 a 15, iniciando en 0-0); se guarda y edita cada partido por separado.
- Cierre exacto **30 minutos antes** del inicio, calculado en el servidor con hora de `America/Mexico_City`; el reloj regresivo del cliente es solo informativo.
- Historial por ronda con limpieza segura (oculta solo pronósticos resueltos sin acierto) y tema claro/oscuro.

### Llave "Liguilla al Momento"

- Cruces oficiales por posición en la tabla general: **1°–8°, 2°–7°, 3°–6°, 4°–5°** en Cuartos; **1°–4°, 2°–3°** (reordenados por mejor posición) en Semifinales; después la **Final** y la columna **CAMPEÓN** con el escudo del ganador.
- Marcador global por serie (Ida y Vuelta) y máximo 4/2/1 series por ronda.
- **Desempate oficial:**
  - Cuartos y Semifinales: con global empatado avanza el club mejor ubicado en la tabla general.
  - Final: tiempo extra y, si persiste el empate, penales. La tabla no desempata la Final.
  - Los pronósticos se evalúan **solo con el marcador de los 90 minutos**; tiempo extra y penales nunca cuentan como goles del pronóstico.

### Recompensas

- Un acierto exacto genera un código de 5 caracteres del alfabeto `A-H J-N P-Z 2-9` (sin `0`, `O`, `1`, `I`), generado con `secrets`.
- Máximo **1 código en la Ida y 1 en la Vuelta de cada ronda** por participante (hasta **6 códigos** por Liguilla), garantizado por una restricción única en PostgreSQL.
- Los códigos nacen **retenidos** y solo pasan a válidos cuando el Administrador confirma el resultado y ejecuta "Enviar códigos". Desde ese momento el resultado queda inmutable y el código tiene **vigencia de 7 días naturales**.
- Un partido marcado como **suspendido** anula sus pronósticos sin generar códigos.

### Panel del Encargado (online / offline)

- La lista de ganadores muestra los códigos **enmascarados (`*****`)**; el encargado escribe el código que le muestra el cliente (se normaliza a mayúsculas y sin espacios) para validarlo y canjearlo.
- Canje atómico en el servidor (bloqueo de fila) que impide el doble canje en línea.
- **Operación sin conexión:** caché local en IndexedDB de los códigos del negocio, indicador `En línea` / `Sin conexión` y cola de canjes offline que se sincroniza por lotes de forma idempotente al recuperar la red.
- La caché local se asocia a la Liguilla activa y se vacía sola al cambiar de torneo.

### Panel del Administrador

- **Integración con API-Football** (`https://v3.football.api-sports.io`, cabecera `x-apisports-key`, `league=262` = Liga MX): sincronización periódica con APScheduler, tolerante a fallos (si el proveedor no responde, la aplicación sigue operando y el panel muestra el estado).
- **Gestión manual de respaldo:** alta y edición de partidos, captura de resultados, tiempo extra y penales en la Final, marcado de suspendidos y liberación de códigos.
- **Modo controlado aislado** para ensayos: genera una Liguilla simulada y avanza `Cuartos → Semifinales → Final` sin mezclarse con los partidos manuales o de la API.
- **Borrado de la Liguilla activa** y purga de datos de prueba; limpieza de caché local del navegador.
- Interruptores de disponibilidad por negocio y cambio de PINs y contraseña maestra.

### Notificaciones y actualizaciones

- **Web Push con VAPID**, persistente por participante y negocio: un mismo navegador puede recibir avisos de ambos establecimientos y la suscripción sirve para todas las rondas y futuras Liguillas.
- **Auto-actualización del Service Worker:** Nginx sirve `index.html`, `sw.js`, `registerSW.js` y el manifiesto con `Cache-Control: no-cache`, y los recursos con hash como inmutables, de modo que cada despliegue se detecta en la siguiente visita sin pedir recargas forzadas.

## Arquitectura

```text
Navegador (PWA React + Service Worker + IndexedDB)
   │  HTTPS :443 (HTTP :80 redirige)
   ▼
Caddy 2  ── certificados TLS automáticos para APP_DOMAIN
   ├── /api/*  ─────► FastAPI / Uvicorn :8000 ─────► PostgreSQL 16 :5432
   │                     │  APScheduler (sincronización y vencimiento)
   │                     ├──► API-Football (salida a Internet)
   │                     └──► Servicios Web Push de los navegadores
   └── resto   ─────► Nginx :80 (SPA compilada)
```

- **Presentación:** SPA React compilada por Vite y servida por Nginx; funciona como PWA instalable.
- **Aplicación:** API REST JSON bajo el prefijo `/api/v1` (rutas `publico`, `personal` y `admin`). Toda regla de negocio, hora y validación se aplica en el servidor.
- **Persistencia:** PostgreSQL 16 con SQLAlchemy 2 y migraciones Alembic (versión actual: `0006_leg_rewards_final_tiebreak`).
- **Red Docker:**
  - `app_internal` (interna, sin salida a Internet) conecta Caddy, frontend, backend y base de datos.
  - `edge` da salida a Internet a Caddy y al backend.
  - Solo Caddy publica puertos (80/443). PostgreSQL, backend y frontend no son accesibles desde fuera.
- La documentación interactiva de FastAPI (`/docs`, `/openapi.json`) y `/health` no se exponen públicamente, porque Caddy solo enruta `/api/*` al backend.
- `/health` ejecuta `SELECT 1` contra PostgreSQL y responde 503 si la base no está disponible; el healthcheck de Docker lo usa.
- **Arranque del backend:** `alembic upgrade head` → `python -m app.seed` → Uvicorn.
  - El seed es **create-only**: crea los dos negocios y las tres cuentas iniciales solo si no existen.
  - Nunca sobrescribe credenciales ya existentes, así que los cambios hechos desde el panel sobreviven a reinicios.

### Seguridad

- **Caddy:**
  - Cabeceras `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` y `Permissions-Policy`.
  - `Content-Security-Policy` en modo `Report-Only`.
  - HSTS cuando `APP_DOMAIN` no es `localhost`.
  - Sin cabeceras `Server`/`Via`.
  - Límite de 1 MB por petición.
- **Login del personal:**
  - Limitador en memoria por dispositivo y cuenta, con backoff progresivo de 60 s a 15 min tras 5 fallos.
  - Límite por origen ante intentos contra varias cuentas.
  - Bloqueo global de la cuenta solo ante ataques distribuidos (30 fallos).
  - Un atacante no puede dejar fuera al encargado real.
  - La IP solo se usa como clave temporal en memoria y nunca se guarda ni aparece en los logs.
  - El backend usa un único worker de Uvicorn; el limitador es por proceso.
- **IP real del cliente:**
  - Uvicorn usa `--proxy-headers` y solo confía en `X-Forwarded-For` si la conexión llega desde la red `edge` (`172.30.20.0/24`).
  - Caddy alcanza al backend por el alias `backend-edge`, que solo existe en esa red.
- **Web Push:** solo se aceptan suscripciones `https` de los servicios push de los navegadores (Google, Mozilla, Apple, Windows). Cada envío tiene un tiempo máximo de 5 s.
- **Configuración:** si `APP_DOMAIN` no es `localhost`, el backend no arranca con valores de ejemplo de `.env.example`.
- **Contenedores:**
  - El backend corre como usuario sin privilegios (uid 10001).
  - Todos los servicios usan `no-new-privileges`, límite de memoria y `restart: unless-stopped`.
- **Canjes offline:** la cola nunca se borra al cambiar de negocio ni al limpiar la caché. Cerrar sesión con canjes pendientes pide confirmación explícita.

## Tecnologías

| Capa | Tecnologías |
| --- | --- |
| Entrada / TLS | Caddy 2.11 (Alpine) |
| Frontend | React 18, TypeScript, Vite 5, Tailwind CSS (`darkMode: 'class'`), React Router 6, TanStack Query 5 |
| PWA y offline | `vite-plugin-pwa` / Workbox, Service Worker, `idb` (IndexedDB) |
| Servidor de estáticos | Nginx 1.30 (Alpine); compilación con Node 22 |
| Backend | Python 3.12, FastAPI, Uvicorn, Pydantic v2 |
| Datos | PostgreSQL 16, SQLAlchemy 2, Alembic, Psycopg 3 |
| Seguridad | JWT (`PyJWT`, HS256), `passlib` + bcrypt |
| Tareas e integraciones | APScheduler, `httpx` (API-Football), `pywebpush` (Web Push VAPID) |
| Pruebas | Pytest; Vitest, Testing Library, jsdom y `fake-indexeddb` |
| Orquestación | Docker Engine + Docker Compose |

## Estructura de `desarrollo/`

Se omiten imágenes y fuentes.

```text
desarrollo/
├── backend/
│   ├── alembic/versions/        0001_initial_schema … 0006_leg_rewards_final_tiebreak
│   ├── app/
│   │   ├── api/v1/              admin.py · personal.py · publico.py · router.py
│   │   ├── core/                config.py · database.py · security.py · timezone.py
│   │   ├── models/              8 tablas: negocios, usuarios_personal, participantes_anonimos,
│   │   │                        fases_torneo, partidos, pronosticos, codigos_recompensa,
│   │   │                        suscripciones_push
│   │   ├── schemas/             contratos Pydantic (admin, codigos, personal, publico)
│   │   ├── services/            api_deportiva_srv · codigos_srv · evaluacion_srv ·
│   │   │                        modo_controlado_srv · participacion_srv · partidos_srv ·
│   │   │                        personal_srv · push_srv · scheduler_srv
│   │   ├── main.py
│   │   └── seed.py
│   ├── tests/                   integration/ · unit/ · pruebas de seguridad, modelos y seed
│   ├── Dockerfile · alembic.ini · pytest.ini · requirements.txt
├── frontend/
│   ├── public/                  push-notifications.js · fonts/ · logos/ (clubes, negocios, notificaciones)
│   ├── src/
│   │   ├── api/                 client.ts · types.ts
│   │   ├── assets/              logos_clubes/ · logos_negocios/
│   │   ├── components/          AppHeader · BracketLiguilla · BuscadorCodigo · ClubLogo · GoalPicker · Modal
│   │   ├── hooks/               useBrowserToken · useCountdown · useOnlineStatus · useTheme
│   │   ├── pages/               ParticipacionPage.tsx · PersonalPage.tsx
│   │   ├── services/            offlineStorage.ts · localCache.ts
│   │   ├── styles/ · utils/
│   │   ├── App.tsx · main.tsx · index.css
│   ├── Dockerfile · nginx.conf · package.json · package-lock.json · vite.config.ts · tailwind.config.js
└── infraestructura/
    ├── Caddyfile
    └── docker-compose.yml
```

## Configuración local

Requisitos: Docker Engine y el plugin Docker Compose. No hace falta instalar Python, Node.js ni PostgreSQL en el equipo.

1. **Crear el archivo de entorno** en la raíz del repositorio:

   ```sh
   cp .env.example .env
   ```

   Edita `.env`:

   | Variable | Cómo obtenerla |
   | --- | --- |
   | `JWT_SECRET_KEY` | `openssl rand -hex 32` (mínimo 32 caracteres) |
   | `POSTGRES_PASSWORD` | `openssl rand -hex 24`; repítela dentro de `DATABASE_URL` |
   | `INITIAL_ADMIN_PASSWORD` | Mínimo 8 caracteres con al menos una letra y un número (caracteres permitidos: letras, dígitos y `@$!%*#?&`) |
   | `INITIAL_PIN_LOS_PEQUES`, `INITIAL_PIN_NUEVO_MILENIO` | 4 dígitos cada uno |
   | `SPORTS_API_KEY` | Clave de [API-Football](https://www.api-football.com/). Vacía: la sincronización queda desactivada y se usa la gestión manual |
   | `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` | Comando del paso 3. Vacías: Web Push desactivado |
   | `APP_DOMAIN` | `localhost` en local; tu dominio en producción |

2. **Levantar los servicios:**

   ```sh
   docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml config --quiet
   docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml up -d --build
   docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml ps
   ```

   Abre `https://localhost/p/los-peques`, `https://localhost/p/el-nuevo-milenio` y `https://localhost/personal`. En local, Caddy usa una autoridad certificadora propia. Para que el navegador confíe en ella, ejecuta:

   ```sh
   docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml exec caddy caddy trust
   ```

3. **(Opcional) Generar un par VAPID** con el backend ya levantado:

   ```sh
   docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml exec -T backend python -c "from py_vapid import Vapid01 as V; import base64; from cryptography.hazmat.primitives import serialization as s; v=V(); v.generate_keys(); b=lambda x: base64.urlsafe_b64encode(x).rstrip(b'=').decode(); print('VAPID_PUBLIC_KEY='+b(v.public_key.public_bytes(s.Encoding.X962, s.PublicFormat.UncompressedPoint))); print('VAPID_PRIVATE_KEY='+b(v.private_key.private_numbers().private_value.to_bytes(32, 'big')))"
   ```

   Copia ambas líneas al `.env`. Después reconstruye, porque la clave pública se incrusta en el build del frontend:

   ```sh
   docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml up -d --build frontend backend
   ```

4. **Credenciales:** las variables `INITIAL_*` solo se usan para crear las cuentas la primera vez. Después, cambia PINs y contraseña desde **`/personal` → Administrador → Configuración**. Editar `.env` no modifica cuentas existentes.

Comandos habituales:

```sh
# Logs del backend
docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml logs -f backend
# Detener (los volúmenes con datos se conservan)
docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml down
```

## Pruebas

**Backend** (Pytest). El `Dockerfile` del backend tiene una etapa `test` con pytest. La imagen de producción (`runtime`) no incluye pruebas ni herramientas de prueba. `tests/` está excluido del contexto de build y se monta en solo lectura al ejecutar, así que funciona con o sin BuildKit:

```sh
docker build --target test -t predicciones-backend:test desarrollo/backend
# SQLite en memoria (por defecto), sin tocar la base de datos de la aplicación
docker run --rm -v ./desarrollo/backend/tests:/app/tests:ro predicciones-backend:test
```

Para probar contra PostgreSQL 16, levanta una base temporal. Cada ejecución crea y borra su propio esquema:

```sh
docker network create pruebas-pg
docker run -d --rm --name pruebas-db --network pruebas-pg -e POSTGRES_USER=t -e POSTGRES_PASSWORD=t -e POSTGRES_DB=t postgres:16-alpine
docker run --rm --network pruebas-pg -v ./desarrollo/backend/tests:/app/tests:ro \
  -e DATABASE_URL=postgresql+psycopg://t:t@pruebas-db:5432/t predicciones-backend:test
docker stop pruebas-db && docker network rm pruebas-pg
```

**Frontend** (Vitest, verificación de tipos y build de producción con Node 22):

```sh
docker run --rm -v ./desarrollo/frontend:/app -w /app node:22-alpine \
  sh -c "npm ci && npm test && npm run build"
```

`npm run build` ejecuta `tsc -b` y `vite build`.

## Despliegue en DigitalOcean

El despliegue usa **Docker Compose directamente en el servidor**:
- Las imágenes del backend y del frontend se construyen en el propio Droplet a partir de los `Dockerfile` del repositorio.
- No se necesita cuenta en Docker Hub ni publicar imágenes en ningún registro. Solo se descargan las imágenes base públicas (`python`, `node`, `nginx`, `postgres`, `caddy`).
- No se usa ningún servicio propietario de la nube, así que el mismo procedimiento sirve para cualquier VPS.

### 1. Droplet y DNS

- Ubuntu **24.04 LTS** (x64). Basta con 1 vCPU / 1–2 GB de RAM para dos negocios.
- Autenticación por **llave SSH** (sin contraseña).
- Crea un registro DNS `A` (y `AAAA` si usas IPv6) de tu dominio, por ejemplo `predicciones.tudominio.com`, apuntando a la IP del Droplet.

### 2. Usuario, firewall y swap

```bash
# Como root, la primera vez
adduser deploy && usermod -aG sudo deploy
rsync --archive --chown=deploy:deploy ~/.ssh /home/deploy

# Firewall: solo SSH, HTTP y HTTPS (443/udp para HTTP/3)
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 443/udp
ufw enable

# Swap de 2 GB (evita que la compilación del frontend se quede sin memoria)
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
```

- Docker publica puertos por encima de `ufw`, pero aquí solo Caddy publica 80/443, así que no se abre nada más.
- La red interna `edge` usa la subred fija `172.30.20.0/24`. Si choca con otra red del servidor, cámbiala en `docker-compose.yml`, tanto en `networks.edge.ipam` como en `FORWARDED_ALLOW_IPS`.
- Como defensa adicional, puedes replicar estas reglas en un *Cloud Firewall* del panel de DigitalOcean.
- En `/etc/ssh/sshd_config`, deshabilita el acceso por contraseña (`PasswordAuthentication no`) y el login de root (`PermitRootLogin no`).

### 3. Docker Engine

```bash
sudo apt update && sudo apt -y upgrade
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker deploy   # cerrar sesión y volver a entrar
docker compose version
```

### 4. Clonado con Deploy Key (solo lectura)

```bash
ssh-keygen -t ed25519 -C "deploy-predicciones" -f ~/.ssh/predicciones_deploy -N ""
cat ~/.ssh/predicciones_deploy.pub
```

1. Agrega la llave pública en GitHub: **Repositorio → Settings → Deploy keys → Add deploy key**, sin permiso de escritura.
2. Configura un alias SSH y clona:

```bash
cat >> ~/.ssh/config <<'CFG'
Host github-predicciones
  HostName github.com
  User git
  IdentityFile ~/.ssh/predicciones_deploy
  IdentitiesOnly yes
CFG

git clone git@github-predicciones:USUARIO/REPOSITORIO.git ~/predicciones
cd ~/predicciones
```

### 5. Secretos de producción

```bash
cp .env.example .env && chmod 600 .env
openssl rand -hex 32   # → JWT_SECRET_KEY
openssl rand -hex 24   # → POSTGRES_PASSWORD (y dentro de DATABASE_URL)
nano .env
```

Reglas para el `.env` de producción:

- **Nunca** uses en producción los valores de ejemplo de `.env.example`.
- Define `INITIAL_ADMIN_PASSWORD` y los dos PINs con valores nuevos.
- `VAPID_CLAIM_EMAIL` debe ser un `mailto:` de contacto operativo.
- `APP_DOMAIN` debe ser exactamente el dominio del paso 1.
- **Rotación posterior:**
  - `JWT_SECRET_KEY`: cambiarla cierra todas las sesiones del personal.
  - Par VAPID: cambiarlo invalida las suscripciones push existentes, y los clientes deben reactivar los avisos.
  - `POSTGRES_PASSWORD`: solo se aplica al crear el volumen. Para cambiarla después, ejecuta `\password` dentro de `psql` y actualiza `DATABASE_URL`.
  - PINs y contraseña maestra: se cambian desde el panel del Administrador.

### 6. Arranque y HTTPS automático

```bash
docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml up -d --build
docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml ps
docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml logs -f caddy
```

- Con el DNS apuntando al servidor y los puertos 80/443 abiertos, Caddy obtiene y renueva solo el certificado TLS de `APP_DOMAIN` y redirige HTTP a HTTPS.
- Los contenedores usan `restart: unless-stopped` y vuelven a levantarse tras un reinicio del Droplet.
- Entra en `https://TU_DOMINIO/personal` como Administrador y revisa horarios, disponibilidad y credenciales.
- **CSP:** abre la consola del navegador en `/p/los-peques`, `/p/el-nuevo-milenio` y `/personal`.
  - Si no aparecen avisos de `Content-Security-Policy-Report-Only`, cambia ese nombre por `Content-Security-Policy` en `desarrollo/infraestructura/Caddyfile` y ejecuta `docker compose … restart caddy`.
  - El hash `sha256-…` corresponde al script inline del tema en `desarrollo/frontend/index.html`. Si ese script cambia, recalcula el hash.

### 7. Respaldos diarios con `pg_dump`

Guarda el siguiente script como `~/respaldo-predicciones.sh`; conserva 14 días de respaldos:

```bash
#!/usr/bin/env bash
set -euo pipefail
cd ~/predicciones
mkdir -p ~/respaldos
docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml exec -T db \
  sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom' \
  > ~/respaldos/predicciones-$(date +%F).dump
find ~/respaldos -name 'predicciones-*.dump' -mtime +14 -delete
```

```bash
chmod +x ~/respaldo-predicciones.sh
( crontab -l 2>/dev/null; echo '30 4 * * * $HOME/respaldo-predicciones.sh >> $HOME/respaldos/cron.log 2>&1' ) | crontab -
```

- Copia periódicamente `~/respaldos` fuera del Droplet (por ejemplo con `rsync` o `scp` a otro equipo) y prueba la restauración de vez en cuando.
- Restauración:

```bash
docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml exec -T db \
  sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' < ~/respaldos/predicciones-AAAA-MM-DD.dump
```

### 8. Códigos QR de los establecimientos

Genera los 2 QR finales, uno por negocio, y colócalos en cada local:

```bash
sudo apt install -y qrencode
qrencode -s 12 -m 2 -o qr-los-peques.png        "https://TU_DOMINIO/p/los-peques"
qrencode -s 12 -m 2 -o qr-el-nuevo-milenio.png  "https://TU_DOMINIO/p/el-nuevo-milenio"
```

Escanéalos con un teléfono antes de imprimirlos. La ruta `/personal` no lleva QR público.

## Operación y mantenimiento

- **Actualizar a una nueva versión:**

  ```bash
  cd ~/predicciones && git pull
  docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml up -d --build
  ```

  - Las migraciones Alembic se aplican solas al arrancar el backend.
  - El Service Worker detecta la nueva versión en la siguiente visita.
  - Si una actualización cambia dependencias o la imagen base, usa `build --no-cache` antes de `up -d`.
- **Estado de la API deportiva:** el panel del Administrador muestra la última sincronización. Si el proveedor falla, la operación continúa con la gestión manual.
- **Pruebas en producción:** usa el modo controlado y bórralo al terminar ("Borrar Liguilla activa" / purga de pruebas). No mezcla datos con la Liguilla real.
- **Privacidad:** el sistema no solicita ni almacena nombre, correo, teléfono ni IP de los clientes. No agregues registros de acceso que guarden IPs sin una política de privacidad.

## Créditos y activos gráficos

- **Escudos de clubes:** obtenidos de **[FootyLogos](https://footylogos.com)** (paquete "Liga MX Apertura 2026"). Agradecemos a FootyLogos.com por su trabajo. Las marcas y escudos de los clubes, de la competencia y de la federación pertenecen a sus respectivos propietarios y se usan solo con fines de identificación de los equipos. El proyecto no está afiliado ni respaldado por la Liga MX ni por los clubes.
- **Logotipo de la Liga MX:** marca registrada de su titular; se usa solo como referencia visual de la competencia.
- **Logos de Los Peques y El Nuevo Milenio:** propiedad de cada establecimiento; no pueden reutilizarse fuera de este proyecto sin su autorización.
- **Tipografías:** Montserrat y Poppins, distribuidas bajo la SIL Open Font License 1.1.
- No se utilizan fotografías de jugadores.
