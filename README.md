# Predicciones Liguilla Liga MX

Aplicación web progresiva (PWA) para que los clientes de los establecimientos **Los Peques** y **El Nuevo Milenio** pronostiquen el marcador exacto de los partidos de la Liguilla de la Liga MX y obtengan un premio canjeable en tienda.

- **Sin registro ni datos personales:** cada participante se identifica mediante un UUID v4 anónimo generado en su navegador.
- **Aislamiento por establecimiento:** los pronósticos, recompensas y cuentas de encargado de un negocio están completamente separados de los del otro.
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

La aplicación sirve tres rutas independientes desde una misma instancia; los dos negocios se difunden mediante códigos QR distintos.

| Ruta | Perfil | Función |
| --- | --- | --- |
| `/p/los-peques` | Clientes de Los Peques | Reglas, pronósticos, historial, llave de Liguilla y recompensas. |
| `/p/el-nuevo-milenio` | Clientes de El Nuevo Milenio | Misma experiencia con datos, horario y premio propios del negocio. |
| `/personal` | Encargados y Administrador | Acceso por rol con PIN de 4 dígitos (encargado) o contraseña maestra (administrador). |

Horarios iniciales de participación (`America/Mexico_City`): Los Peques de 11:00 a 19:00 y El Nuevo Milenio de 18:00 a 00:00. Cada establecimiento puede habilitarse o deshabilitarse de forma independiente desde el panel administrativo.

## Funcionalidades

### Participación

- Modal inicial de reglas con aceptación obligatoria antes de consultar partidos, enviar pronósticos o activar notificaciones.
- Pronóstico individual por partido (goles enteros de 0 a 15), editable de forma independiente mientras la ventana siga abierta.
- Cierre exacto 30 minutos antes del inicio, validado en el servidor con hora de `America/Mexico_City`; el temporizador del cliente es informativo.
- Historial por ronda con opción de ocultar pronósticos resueltos sin acierto y selector de tema claro/oscuro.

### Llave "Liguilla al Momento"

- Cruces oficiales según tabla general: **1°–8°, 2°–7°, 3°–6°, 4°–5°** en Cuartos; **1°–4°, 2°–3°** (reordenados por mejor posición) en Semifinales; Final y columna **CAMPEÓN** con el escudo del ganador.
- Marcador global por serie (Ida y Vuelta).
- **Criterios de desempate:**
  - Cuartos y Semifinales: en empate global avanza el club mejor ubicado en la tabla general.
  - Final: tiempo extra y, de persistir el empate, tanda de penales (la tabla general no desempata).
  - La evaluación de pronósticos considera únicamente el marcador de los 90 minutos reglamentarios.

### Recompensas

- Cada acierto exacto genera un código de 5 caracteres usando `secrets` sobre el alfabeto `A-H J-N P-Z 2-9` (sin `0`, `O`, `1` ni `I`).
- Tope de **1 código en Ida y 1 en Vuelta por ronda** (hasta 6 códigos por Liguilla por participante), garantizado por restricción única en PostgreSQL.
- Los códigos se emiten retenidos y pasan a vigentes cuando el administrador confirma el marcador y libera los códigos. A partir de ese momento el resultado queda inmutable y el código tiene vigencia de 7 días naturales.
- Los partidos marcados como suspendidos anulan sus pronósticos sin emitir recompensas.

### Panel del Encargado (en línea y offline)

- La lista de ganadores muestra los códigos enmascarados (`*****`). El encargado captura el código presentado por el cliente (normalizado a mayúsculas y sin espacios) para validarlo y canjearlo.
- Validación y canje atómico en servidor mediante bloqueo de fila para evitar dobles canjes en línea.
- Modo sin conexión con caché local en IndexedDB, indicador de conectividad y cola de canjes idempotente que se sincroniza al recuperar la red.
- La caché se vincula a la Liguilla activa y se renueva al cambiar de torneo.

### Panel del Administrador

- Integración con **API-Football** (`https://v3.football.api-sports.io`, cabecera `x-apisports-key`, `league=262`) mediante sincronización programada con APScheduler. Si el proveedor no responde, el panel informa el estado y la operación continúa manualmente.
- Gestión manual de respaldo para alta y edición de partidos, captura de resultados, tiempo extra y penales en la Final, suspensión de partidos y liberación de códigos.
- Modo controlado aislado para ensayos, capaz de generar y avanzar `Cuartos → Semifinales → Final` sin interferir con partidos reales o manuales.
- Eliminación de la Liguilla activa, purga de datos de prueba, limpieza de caché local, control de disponibilidad por negocio y rotación de PINs y contraseña maestra.

### Notificaciones y actualizaciones

- **Web Push con VAPID** persistente por participante y establecimiento: un mismo navegador puede suscribirse a ambos negocios y conservar la suscripción entre rondas y torneos.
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

   desarrollo/
├── backend/
│   ├── alembic/versions/        0001_initial_schema … 0006_leg_rewards_final_tiebreak
│   ├── app/
│   │   ├── api/v1/              admin.py · personal.py · publico.py · router.py
│   │   ├── core/                config.py · database.py · rate_limit.py · security.py · timezone.py
│   │   ├── models/              negocios, usuarios_personal, participantes_anonimos,
│   │   │                        fases_torneo, partidos, pronosticos, codigos_recompensa,
│   │   │                        suscripciones_push
│   │   ├── schemas/             admin, codigos, personal, publico
│   │   ├── services/            api_deportiva_srv · codigos_srv · evaluacion_srv ·
│   │   │                        modo_controlado_srv · participacion_srv · partidos_srv ·
│   │   │                        personal_srv · push_srv · scheduler_srv
│   │   ├── main.py
│   │   └── seed.py
│   ├── tests/                   integration/ · unit/ · seguridad, modelos y seed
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
