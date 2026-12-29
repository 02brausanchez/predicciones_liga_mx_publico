# Predicciones Liguilla Liga MX

Aplicación web progresiva (PWA) para que los clientes de los establecimientos **Los Peques** y **El Nuevo Milenio** pronostiquen el marcador exacto de los partidos de la Liguilla de la Liga MX y obtengan un premio canjeable en tienda.

- **Sin registro ni datos personales:** cada participante se identifica mediante un UUID v4 anónimo generado en su navegador.
- **Aislamiento por establecimiento:** los pronósticos, códigos de recompensa y cuentas de encargado de un negocio permanecen separados de los del otro.
- **Alcance:** fase de eliminación directa (Cuartos de Final, Semifinales y Final).

## Contenido

- [Rutas de la aplicación](#rutas-de-la-aplicación)
- [Funcionalidades](#funcionalidades)
- [Arquitectura](#arquitectura)
- [Tecnologías](#tecnologías)
- [Estructura de `desarrollo/`](#estructura-de-desarrollo)
- [Configuración local](#configuración-local)
- [Pruebas](#pruebas)
- [Despliegue en VPS (DigitalOcean)](#despliegue-en-vps-digitalocean)
- [Operación y mantenimiento](#operación-y-mantenimiento)
- [Créditos y activos gráficos](#créditos-y-activos-gráficos)

## Rutas de la aplicación

La aplicación sirve tres rutas independientes desde una misma instancia; los dos establecimientos se difunden mediante códigos QR distintos.

| Ruta | Perfil | Función |
| --- | --- | --- |
| `/p/los-peques` | Clientes de Los Peques | Reglas, pronósticos, historial, llave de Liguilla y recompensas. |
| `/p/el-nuevo-milenio` | Clientes de El Nuevo Milenio | Misma experiencia con datos, horario y premio propios del establecimiento. |
| `/personal` | Encargados y Administrador | Acceso con selector de rol: PIN de 4 dígitos (encargado) o contraseña maestra (administrador). |

Horarios iniciales de participación (`America/Mexico_City`): Los Peques de 11:00 a 19:00 y El Nuevo Milenio de 18:00 a 00:00. Cada establecimiento puede habilitarse o deshabilitarse de forma independiente desde el panel administrativo.

## Funcionalidades

### Participación del cliente

- Modal inicial de reglas con botón único **"Ok / Entendido"**, obligatorio antes de consultar partidos, enviar pronósticos o activar notificaciones.
- Pronóstico individual por partido (goles enteros de 0 a 15, iniciando en 0-0), guardado y editable de forma independiente mientras la ventana siga abierta.
- Cierre exacto 30 minutos antes del inicio, validado en el servidor con hora de `America/Mexico_City`; el reloj regresivo del cliente es informativo.
- Historial por ronda con limpieza selectiva (oculta únicamente pronósticos resueltos sin acierto) y selector de tema claro/oscuro.

### Llave "Liguilla al Momento"

- Cruces oficiales según posición en la tabla general: **1°–8°, 2°–7°, 3°–6°, 4°–5°** en Cuartos de Final; **1°–4°, 2°–3°** (reordenados por mejor posición) en Semifinales; Final y columna **CAMPEÓN** con el escudo del ganador.
- Marcador global por serie (Ida y Vuelta), con un máximo de 4, 2 y 1 series por ronda respectivamente.
- **Criterios de desempate:**
  - Cuartos de Final y Semifinales: ante empate global avanza el club mejor ubicado en la tabla general.
  - Final: tiempo extra y, de persistir el empate, tanda de penales. La posición en la tabla no desempata la Final.
  - La evaluación de pronósticos considera únicamente el marcador de los 90 minutos reglamentarios; tiempo extra y penales no cuentan como goles del pronóstico.

### Recompensas

- Cada acierto exacto genera un código de 5 caracteres del alfabeto `A-H J-N P-Z 2-9` (sin `0`, `O`, `1` ni `I`), producido mediante `secrets`.
- Límite de **1 código en Ida y 1 en Vuelta por ronda** por participante (hasta **6 códigos** por Liguilla), garantizado mediante restricción única en PostgreSQL.
- Los códigos nacen en estado **retenido** y pasan a **vigentes** cuando el administrador confirma el marcador y ejecuta la liberación ("Enviar códigos"). A partir de ese momento el resultado queda inmutable y el código tiene vigencia de **7 días naturales**.
- Los partidos marcados como **suspendidos** anulan sus pronósticos sin generar códigos.

### Panel del Encargado (online y offline)

- La lista de ganadores muestra los códigos enmascarados (`*****`). El encargado captura el código presentado por el cliente (normalizado a mayúsculas y sin espacios) para validarlo y canjearlo.
- Canje atómico en servidor mediante bloqueo de fila para impedir dobles canjes en línea.
- **Operación sin conexión:** caché local en IndexedDB con los códigos del establecimiento, indicador `En línea` / `Sin conexión` y cola de canjes offline que se sincroniza por lotes de forma idempotente al recuperar la red.
- La caché local se vincula a la Liguilla activa y se renueva al cambiar de torneo.

### Panel del Administrador

- Integración con **API-Football** (`[https://v3.football.api-sports.io](https://v3.football.api-sports.io)`, cabecera `x-apisports-key`, `league=262` correspondiente a Liga MX) mediante sincronización programada con APScheduler y tolerancia a fallos: si el proveedor no responde, el panel informa el estado y la operación continúa de forma manual.
- Gestión manual de respaldo: alta y edición de partidos, captura de resultados, tiempo extra y penales en la Final, marcado de partidos suspendidos y liberación de códigos.
- Modo controlado aislado para ensayos, capaz de generar una Liguilla simulada y avanzar `Cuartos → Semifinales → Final` sin mezclarse con partidos reales o manuales.
- Eliminación de la Liguilla activa, purga de datos de prueba, limpieza de caché local del navegador, interruptores de disponibilidad por establecimiento y gestión de PINs y contraseña maestra.

### Notificaciones y actualizaciones

- **Web Push con VAPID**, persistente por participante y establecimiento: un mismo navegador puede suscribirse a ambos negocios y conservar la suscripción entre rondas y futuras Liguillas.
- Actualización automática del Service Worker: Nginx entrega `index.html`, `sw.js`, `registerSW.js` y el manifiesto con `Cache-Control: no-cache`, mientras que los activos con hash se cachean de forma inmutable.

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

- **Presentación:** SPA en React compilada con Vite y servida por Nginx como PWA instalable.
- **Aplicación:** API REST JSON bajo `/api/v1` (módulos `publico`, `personal` y `admin`). Toda regla de negocio, control horario y validación se ejecuta en el servidor.
- **Persistencia:** PostgreSQL 16 con SQLAlchemy 2 y migraciones Alembic (revisión actual: `0006_leg_rewards_final_tiebreak`).
- **Redes Docker:**
  - `app_internal` (interna, sin salida a Internet) conecta Caddy, frontend, backend y PostgreSQL.
  - `edge` proporciona salida externa a Caddy y al backend.
  - Únicamente Caddy publica los puertos `80` y `443`; PostgreSQL, backend y frontend permanecen inaccesibles desde el exterior.
- **Rutas internas:** `/docs`, `/openapi.json` y `/health` quedan fuera del enrutamiento público porque Caddy solo reenvía `/api/*` al backend. `/health` ejecuta `SELECT 1` contra PostgreSQL y responde `503` ante fallos de conexión; el healthcheck de Docker utiliza este endpoint.
- **Secuencia de arranque del backend:** `alembic upgrade head` → `python -m app.seed` → Uvicorn. El script `seed.py` es *create-only*: crea los dos establecimientos y las tres cuentas iniciales únicamente si no existen en la base de datos, preservando los cambios de credenciales realizados posteriormente desde el panel.

### Seguridad

- **Proxy inverso (Caddy):** cabeceras `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Content-Security-Policy-Report-Only`, HSTS cuando `APP_DOMAIN` difiere de `localhost`, supresión de cabeceras `Server`/`Via` y límite de `1 MB` por petición.
- **Autenticación del personal:** limitador en memoria por combinación `(IP, cuenta)` con backoff progresivo de 60 s a 15 min tras 5 fallos, límite por origen ante intentos contra múltiples cuentas y bloqueo global de cuenta únicamente ante ataques distribuidos (30 intentos fallidos). La dirección IP se emplea solo como clave temporal en memoria y no se persiste ni se escribe en logs. El backend opera con un único worker de Uvicorn (limitador por proceso).
- **IP real del cliente:** Uvicorn utiliza `--proxy-headers` y confía en `X-Forwarded-For` exclusivamente si la conexión proviene de la subred `edge` (`172.30.20.0/24`). Caddy alcanza al backend mediante el alias `backend-edge`, definido únicamente en dicha red.
- **Web Push:** solo se aceptan suscripciones `https` pertenecientes a la lista blanca de servicios push estándar (Google, Mozilla, Apple y Microsoft), con tiempo máximo de `5 s` por envío.
- **Validación de entorno:** con `APP_DOMAIN` distinto de `localhost`/`127.0.0.1`, el backend aborta el arranque si detecta valores de ejemplo procedentes de `.env.example`.
- **Contenedores:** ejecución del backend con usuario sin privilegios (`uid 10001`), opción `no-new-privileges`, límites de memoria y política `restart: unless-stopped` en los cuatro servicios.
- **Integridad de canjes offline:** la cola no se borra al cambiar de establecimiento ni al limpiar la caché del panel; cerrar sesión con canjes pendientes requiere confirmación explícita.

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
| Orquestación | Docker Engine y Docker Compose |

## Estructura de `desarrollo/`

Se omiten imágenes y tipografías.

```text
desarrollo/
├── backend/
│   ├── alembic/versions/        0001_initial_schema … 0006_leg_rewards_final_tiebreak
│   ├── app/
│   │   ├── api/v1/              admin.py · personal.py · publico.py · router.py
│   │   ├── core/                config.py · database.py · rate_limit.py · security.py · timezone.py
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
│   └── Dockerfile · alembic.ini · pytest.ini · requirements.txt · requirements-dev.txt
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
│   │   └── App.tsx · main.tsx · index.css
│   └── Dockerfile · nginx.conf · package.json · package-lock.json · vite.config.ts · tailwind.config.js
└── infraestructura/
    ├── Caddyfile
    └── docker-compose.yml
```

## Configuración local

Requisitos: Docker Engine y el plugin Docker Compose. No se requiere instalar Python, Node.js ni PostgreSQL en el equipo anfitrión.

1. **Crear el archivo de entorno** en la raíz del repositorio:

   ```sh
   cp .env.example .env
   ```

   | Variable | Descripción |
   | --- | --- |
   | `JWT_SECRET_KEY` | Secreto aleatorio de al menos 32 caracteres (`openssl rand -hex 32`) |
   | `POSTGRES_PASSWORD` | Contraseña de PostgreSQL (`openssl rand -hex 24`), repetida en `DATABASE_URL` |
   | `INITIAL_ADMIN_PASSWORD` | Mínimo 8 caracteres con al menos una letra y un número (permitidos: alfanuméricos y `@$!%*#?&`) |
   | `INITIAL_PIN_LOS_PEQUES`, `INITIAL_PIN_NUEVO_MILENIO` | PIN numérico de 4 dígitos por establecimiento |
   | `SPORTS_API_KEY` | Clave de [API-Football](https://www.api-football.com/). Vacía: sincronización desactivada y operación manual |
   | `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` | Par de llaves VAPID (paso 3). Vacías: Web Push desactivado |
   | `VAPID_CLAIM_EMAIL` | Dirección de contacto operativo con esquema `mailto:` |
   | `APP_DOMAIN` | `localhost` en entorno local; dominio público en producción |

2. **Construir y levantar los servicios:**

   ```sh
   docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml config --quiet
   docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml up -d --build
   docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml ps
   ```

   Rutas locales: `https://localhost/p/los-peques`, `https://localhost/p/el-nuevo-milenio` y `https://localhost/personal`. En local, Caddy utiliza una autoridad certificadora propia; para que el navegador confíe en ella (requisito de algunos navegadores para habilitar el Service Worker), puede extraerse el certificado raíz e importarse en el sistema o navegador:

   ```sh
   docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-local-root.crt
   ```

3. **Generar un par VAPID (opcional)** con el backend en ejecución:

   ```sh
   docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml exec -T backend python -c "from py_vapid import Vapid01 as V; import base64; from cryptography.hazmat.primitives import serialization as s; v=V(); v.generate_keys(); b=lambda x: base64.urlsafe_b64encode(x).rstrip(b'=').decode(); print('VAPID_PUBLIC_KEY='+b(v.public_key.public_bytes(s.Encoding.X962, s.PublicFormat.UncompressedPoint))); print('VAPID_PRIVATE_KEY='+b(v.private_key.private_numbers().private_value.to_bytes(32, 'big')))"
   ```

   Tras añadir ambas líneas al `.env`, es necesario reconstruir para incrustar la clave pública en el bundle del frontend:

   ```sh
   docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml up -d --build frontend backend
   ```

4. **Credenciales:** las variables `INITIAL_*` se utilizan únicamente al crear las cuentas en una base de datos vacía. Los cambios posteriores de PINs y contraseña se gestionan desde `/personal` (Administrador → Configuración); editar `.env` no modifica cuentas existentes.

Comandos habituales:

```sh
# Logs del backend
docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml logs -f backend
# Detener contenedores (conservando los volúmenes de datos)
docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml down
```

## Pruebas

**Backend (Pytest):** el `Dockerfile` separa la etapa `test` (con pytest) de la imagen de producción (`runtime`), que excluye pruebas y herramientas de desarrollo. El directorio `tests/` queda fuera del contexto de build y se monta en solo lectura al ejecutar:

```sh
docker build --target test -t predicciones-backend:test desarrollo/backend
# SQLite en memoria (por defecto), sin afectar la base de datos de la aplicación
docker run --rm -v ./desarrollo/backend/tests:/app/tests:ro predicciones-backend:test
```

Ejecución contra PostgreSQL 16 (cada corrida crea y elimina su propio esquema):

```sh
docker network create pruebas-pg
docker run -d --rm --name pruebas-db --network pruebas-pg -e POSTGRES_USER=t -e POSTGRES_PASSWORD=t -e POSTGRES_DB=t postgres:16-alpine
docker run --rm --network pruebas-pg -v ./desarrollo/backend/tests:/app/tests:ro \
  -e DATABASE_URL=postgresql+psycopg://t:t@pruebas-db:5432/t predicciones-backend:test
docker stop pruebas-db && docker network rm pruebas-pg
```

**Frontend (Vitest, verificación de tipos con `tsc -b` y build de producción con Node 22):**

```sh
docker run --rm -v ./desarrollo/frontend:/app -w /app node:22-alpine \
  sh -c "npm ci && npm test && npm run build"
```

## Despliegue en VPS (DigitalOcean)

El despliegue se realiza directamente con **Docker Compose** en el servidor: las imágenes del backend y del frontend se compilan a partir de los `Dockerfile` del repositorio usando imágenes base públicas (`python`, `node`, `nginx`, `postgres` y `caddy`), sin requerir registros externos ni servicios propietarios del proveedor, por lo que el procedimiento aplica a cualquier VPS Linux.

### 1. Droplet y DNS

- Instancia Ubuntu **24.04 LTS** (x64), con 1 vCPU y 1–2 GB de RAM.
- Autenticación SSH mediante llave pública.
- Registro DNS `A` (y `AAAA` si aplica) apuntando el dominio elegido (por ejemplo `predicciones.tudominio.com`) a la IP del servidor.

### 2. Usuario, firewall y swap

```bash
# Como root, en la configuración inicial
adduser deploy && usermod -aG sudo deploy
rsync --archive --chown=deploy:deploy ~/.ssh /home/deploy

# Firewall: únicamente SSH, HTTP y HTTPS (443/udp para HTTP/3)
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 443/udp
ufw enable

# Swap de 2 GB para la compilación del frontend en instancias de poca RAM
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
```

- Solo Caddy publica puertos (`80`/`443`), por lo que el resto de servicios permanece aislado en redes internas.
- Si la subred `172.30.20.0/24` de la red `edge` entra en conflicto con otra interfaz del servidor, debe actualizarse tanto en `networks.edge.ipam` como en `FORWARDED_ALLOW_IPS` dentro de `docker-compose.yml`.
- Como medida adicional, estas reglas pueden replicarse en un *Cloud Firewall* del proveedor y en `/etc/ssh/sshd_config` conviene establecer `PasswordAuthentication no` y `PermitRootLogin no`.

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

1. Registrar la llave pública en GitHub: **Repositorio → Settings → Deploy keys → Add deploy key** (sin permiso de escritura).
2. Configurar un alias SSH y clonar el repositorio:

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

- Todos los marcadores de `.env.example` deben sustituirse antes del primer arranque (`JWT_SECRET_KEY`, `POSTGRES_PASSWORD`, `DATABASE_URL`, `INITIAL_ADMIN_PASSWORD`, PINs, `VAPID_*` y `APP_DOMAIN`).
- `VAPID_CLAIM_EMAIL` requiere una dirección con esquema `mailto:`.
- `APP_DOMAIN` debe coincidir exactamente con el dominio configurado en el paso 1.
- **Efecto de la rotación posterior:**
  - `JWT_SECRET_KEY`: cierra todas las sesiones activas del personal.
  - Par VAPID: invalida las suscripciones push existentes; los clientes deben reactivar las notificaciones.
  - `POSTGRES_PASSWORD`: solo se aplica al inicializar un volumen vacío. En un volumen existente se actualiza mediante `\password` en `psql` y en `DATABASE_URL`.
  - PINs y contraseña maestra: se actualizan desde el panel del Administrador.

### 6. Arranque y HTTPS automático

```bash
docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml up -d --build
docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml ps
docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml logs -f caddy
```

- Con el DNS propagado y los puertos `80`/`443` abiertos, Caddy obtiene y renueva automáticamente el certificado TLS de `APP_DOMAIN` y redirige HTTP a HTTPS.
- Los cuatro servicios utilizan `restart: unless-stopped` y se inician automáticamente tras un reinicio del servidor.
- **CSP:** tras verificar en la consola del navegador que `/p/los-peques`, `/p/el-nuevo-milenio` y `/personal` no registran violaciones de política bajo `Content-Security-Policy-Report-Only`, la cabecera puede cambiarse a `Content-Security-Policy` en `desarrollo/infraestructura/Caddyfile` y recargar el servicio Caddy. El hash `sha256-…` corresponde al script inline del tema en `desarrollo/frontend/index.html` y debe recalcularse si dicho script cambia.

### 7. Respaldos diarios con `pg_dump`

Script sugerido en `~/respaldo-predicciones.sh` con retención de 14 días:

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

Restauración desde un respaldo:

```bash
docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml exec -T db \
  sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' < ~/respaldos/predicciones-AAAA-MM-DD.dump
```

Se recomienda replicar los archivos de `~/respaldos` fuera del servidor (por ejemplo mediante `rsync` o `scp`) y comprobar la restauración de forma periódica.

### 8. Códigos QR de los establecimientos

```bash
sudo apt install -y qrencode
qrencode -s 12 -m 2 -o qr-los-peques.png        "https://TU_DOMINIO/p/los-peques"
qrencode -s 12 -m 2 -o qr-el-nuevo-milenio.png  "https://TU_DOMINIO/p/el-nuevo-milenio"
```

La ruta `/personal` no se expone mediante código QR público.

## Operación y mantenimiento

- **Actualización de versión:**

  ```bash
  cd ~/predicciones && git pull
  docker compose --env-file .env -f desarrollo/infraestructura/docker-compose.yml up -d --build
  ```

  Las migraciones de Alembic se aplican automáticamente al arrancar el backend y el Service Worker detecta la nueva compilación en la siguiente visita. Ante cambios en dependencias o imágenes base, se ejecuta `build --no-cache` antes de `up -d`.
- **Integración deportiva:** el panel administrativo muestra el estado de la última sincronización con API-Football; ante interrupciones del proveedor, la operación continúa mediante gestión manual.
- **Ensayos en producción:** el modo controlado permite validar el flujo completo sin interferir con la Liguilla real y puede eliminarse desde el panel al finalizar ("Borrar Liguilla activa" / purga de pruebas).
- **Privacidad:** el sistema no solicita ni almacena nombres, correos electrónicos, teléfonos ni direcciones IP de los clientes.

## Créditos y activos gráficos

- **Escudos de clubes:** obtenidos de **[FootyLogos](https://footylogos.com)** (paquete "Liga MX Apertura 2026"). Las marcas y escudos de los clubes, de la competencia y de la federación pertenecen a sus respectivos propietarios y se emplean únicamente para la identificación de los equipos; este proyecto no está afiliado ni respaldado por la Liga MX ni por los clubes.
- **Logotipo de la Liga MX:** marca registrada de su titular; se utiliza exclusivamente como referencia visual de la competencia.
- **Logotipos de Los Peques y El Nuevo Milenio:** propiedad de cada establecimiento; su reutilización fuera de este proyecto requiere autorización.
- **Tipografías:** Montserrat y Poppins, distribuidas bajo la SIL Open Font License 1.1.
