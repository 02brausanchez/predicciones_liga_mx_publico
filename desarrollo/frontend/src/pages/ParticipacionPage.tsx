import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type {
  HistoryItem,
  LiguillaTipoFase,
  Match,
  RewardRound,
  Rewards,
} from "../api/types";
import BracketLiguilla from "../components/BracketLiguilla";
import ClubLogo from "../components/ClubLogo";
import GoalPicker from "../components/GoalPicker";
import Modal from "../components/Modal";
import { getOrCreateBrowserToken } from "../hooks/useBrowserToken";
import { useCountdown } from "../hooks/useCountdown";
import { useTheme } from "../hooks/useTheme";
import {
  applyEstablecimiento,
  logoLigaMx,
  negocios,
  type Establecimiento,
} from "../utils/brandAssets";
import { getClubName } from "../utils/clubLogos";
import { formatMatchDate, formatMoney } from "../utils/format";

type View = "matches" | "history" | "rewards";
type HistorySeries = "TODOS" | "IDA" | "VUELTA";
const REWARD_RULE =
  "Acierta al menos una vez en la Ida y/o en la Vuelta de cada ronda y gana hasta 2 códigos por ronda (1 en Ida y 1 en Vuelta).";

type RewardContext = {
  ronda: LiguillaTipoFase;
  juego_serie: "IDA" | "VUELTA";
  partido_id: string;
};

const views: { id: View; label: string }[] = [
  { id: "matches", label: "Próximos partidos" },
  { id: "history", label: "Historial de predicciones" },
  { id: "rewards", label: "Mis recompensas" },
];

const resolvedStates = new Set([
  "FINALIZADO_RETENIDO",
  "CERRADO_ENVIADO",
  "SUSPENDIDO",
]);

const historyRounds: { key: LiguillaTipoFase; label: string }[] = [
  { key: "CUARTOS_FINAL", label: "Cuartos de Final" },
  { key: "SEMIFINAL", label: "Semifinal" },
  { key: "FINAL", label: "Final" },
];

function roundName(type: LiguillaTipoFase | null, fallback: string) {
  if (type === "CUARTOS_FINAL") return "Cuartos de Final";
  if (type === "SEMIFINAL") return "Semifinal";
  if (type === "FINAL") return "Final";
  return fallback;
}

function roundType(type: LiguillaTipoFase | null, phaseName: string) {
  if (type) return type;
  return historyRounds.find((round) => round.label.toLocaleLowerCase("es-MX") === phaseName.trim().toLocaleLowerCase("es-MX"))?.key ?? null;
}

interface Score {
  goles_local: number;
  goles_visitante: number;
}

interface PendingSave {
  match: Match;
  score: Score;
}

function vapidKeyBytes(key: string): Uint8Array {
  const padding = "=".repeat((4 - (key.length % 4)) % 4);
  const base64 = (key + padding).replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(window.atob(base64), (character) =>
    character.charCodeAt(0),
  );
}

function getErrorMessage(error: unknown): string {
  return error instanceof ApiError
    ? error.message
    : "Ocurrió un error de conexión. Intenta de nuevo.";
}

type PushStep = "inicio" | "clave" | "permiso" | "service-worker" | "suscripcion" | "api";

function getPushErrorMessage(error: unknown, step: PushStep): string {
  if (error instanceof ApiError) {
    return `El navegador creó la suscripción, pero el servidor no pudo guardarla: ${error.message}`;
  }
  if (step === "api" && error instanceof TypeError) {
    return "No se pudo conectar con el servidor para registrar la suscripción. Revisa tu conexión e intenta de nuevo.";
  }

  const name = error instanceof Error ? error.name : "";
  if (name === "NotAllowedError") {
    return "El navegador bloqueó el servicio Push. Revisa el permiso de notificaciones y, en local, usa localhost o un certificado HTTPS reconocido; los certificados autofirmados pueden ser rechazados.";
  }
  if (name === "NotSupportedError") {
    return "Este navegador o su servicio Push no admite notificaciones en segundo plano.";
  }
  if (name === "AbortError") {
    return "El servicio Push del navegador no respondió. En pruebas locales, comprueba que el sitio use localhost o HTTPS con un certificado reconocido.";
  }
  if (name === "InvalidStateError") {
    return "El trabajador del sitio todavía no está listo. Recarga la página e intenta activar las notificaciones otra vez.";
  }
  if (name === "SecurityError" || !window.isSecureContext) {
    return "Web Push requiere un contexto seguro: usa localhost o HTTPS con un certificado reconocido. Un certificado autofirmado puede impedir la suscripción.";
  }
  if (step === "clave") {
    return "La clave VAPID pública no es válida. Revisa VAPID_PUBLIC_KEY y vuelve a construir el frontend.";
  }
  if (step === "service-worker") {
    return "No se pudo iniciar el trabajador de notificaciones del sitio. Comprueba que el frontend esté servido por HTTPS o localhost y recarga.";
  }
  if (step === "suscripcion" && name === "TypeError") {
    return "El navegador rechazó la suscripción Push. Comprueba la clave VAPID y el servicio Push del navegador; un certificado local autofirmado puede estar restringido.";
  }
  return error instanceof Error
    ? `No se pudieron activar las notificaciones: ${error.message}`
    : "No se pudieron activar las notificaciones. Revisa el navegador y vuelve a intentarlo.";
}

function getBusinessFallback(slug: string): string {
  return slug === "los-peques"
    ? "Los Peques"
    : slug === "el-nuevo-milenio"
      ? "El Nuevo Milenio"
      : "Negocio";
}

function isBusinessSlug(
  slug: string,
): slug is "los-peques" | "el-nuevo-milenio" {
  return slug === "los-peques" || slug === "el-nuevo-milenio";
}

export default function ParticipacionPage() {
  const { negocioSlug = "" } = useParams();
  const browserToken = useMemo(
    () => (negocioSlug ? getOrCreateBrowserToken(negocioSlug) : ""),
    [negocioSlug],
  );
  const queryClient = useQueryClient();
  const [view, setView] = useState<View>(() =>
    new URLSearchParams(window.location.search).get("view") === "history"
      ? "history"
      : "matches",
  );
  const [pendingSave, setPendingSave] = useState<PendingSave | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const [revealedRewardId, setRevealedRewardId] = useState<string | null>(null);
  const [rewardContext, setRewardContext] = useState<RewardContext | null>(null);
  const [historyRound, setHistoryRound] = useState<LiguillaTipoFase | null>(null);
  const [historySeries, setHistorySeries] = useState<HistorySeries>("TODOS");
  const [pushPending, setPushPending] = useState(false);
  const [pushMessage, setPushMessage] = useState("");
  const [pushActive, setPushActive] = useState(false);
  const syncedPushEndpoint = useRef<string | null>(null);

  useEffect(() => {
    const establecimiento: Establecimiento = isBusinessSlug(negocioSlug)
      ? negocioSlug
      : "personal";
    applyEstablecimiento(establecimiento);
  }, [negocioSlug]);

  const stateQuery = useQuery({
    queryKey: ["business-state", negocioSlug, browserToken],
    queryFn: () => api.getBusinessState(negocioSlug, browserToken),
    enabled: Boolean(negocioSlug && browserToken),
  });
  const business = stateQuery.data;
  const accepted = business?.acepto_reglas === true;

  const matchesQuery = useQuery({
    queryKey: ["matches", negocioSlug, browserToken],
    queryFn: () => api.getMatches(negocioSlug, browserToken),
    enabled: accepted,
  });
  const historyQuery = useQuery({
    queryKey: ["history", negocioSlug, browserToken],
    queryFn: () => api.getHistory(negocioSlug, browserToken),
    enabled: accepted && view === "history",
  });
  const rewardsQuery = useQuery({
    queryKey: ["rewards", negocioSlug, browserToken],
    queryFn: () => api.getRewards(negocioSlug, browserToken),
    enabled: accepted && view === "rewards",
  });

  const acceptRules = useMutation({
    mutationFn: () => api.acceptRules(negocioSlug, browserToken),
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: ["business-state", negocioSlug, browserToken],
      }),
  });
  const savePrediction = useMutation({
    mutationFn: ({ match, score }: PendingSave) =>
      api.savePrediction(negocioSlug, browserToken, match.partido_id, score),
    onSuccess: async () => {
      setPendingSave(null);
      await queryClient.invalidateQueries({
        queryKey: ["matches", negocioSlug, browserToken],
      });
    },
  });
  const clearHistory = useMutation({
    mutationFn: () => api.clearResolvedHistory(negocioSlug, browserToken),
    onSuccess: async () => {
      setConfirmClear(false);
      await queryClient.invalidateQueries({
        queryKey: ["history", negocioSlug, browserToken],
      });
    },
  });

  useEffect(() => {
    setRevealedRewardId(null);
  }, [view]);

  const displayName = business?.nombre ?? getBusinessFallback(negocioSlug);
  const businessIsOpen = business?.abierto === true;
  const needsRules = business !== undefined && !business.acepto_reglas;
  const history = historyQuery.data?.pronosticos ?? [];
  const hasResolvedHistory = history.some((item) =>
    resolvedStates.has(item.estado_partido),
  );

  // RN-18: aceptar una sola vez cubre todas las rondas. Si el navegador ya
  // concedió el permiso, se re-sincroniza la suscripción en silencio (por
  // ejemplo, si el Service Worker se reinstaló o el endpoint rotó) y no se
  // vuelve a mostrar el aviso de activación.
  const syncExistingPushSubscription = useCallback(async () => {
    if (
      !accepted ||
      !("serviceWorker" in navigator) ||
      !("PushManager" in window) ||
      !("Notification" in window)
    ) {
      return;
    }
    if (Notification.permission !== "granted") {
      setPushActive(false);
      return;
    }
    const registration = await navigator.serviceWorker.getRegistration();
    if (!registration) return;
    let subscription = await registration.pushManager.getSubscription();
    if (!subscription) {
      const publicKey = import.meta.env.VITE_VAPID_PUBLIC_KEY;
      if (!publicKey) return;
      subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: vapidKeyBytes(publicKey),
      });
    }
    const serialized = subscription.toJSON();
    if (!serialized.endpoint || !serialized.keys?.p256dh || !serialized.keys.auth) {
      return;
    }
    if (syncedPushEndpoint.current !== serialized.endpoint) {
      await api.subscribePush(negocioSlug, browserToken, {
        endpoint: serialized.endpoint,
        keys: { p256dh: serialized.keys.p256dh, auth: serialized.keys.auth },
      });
      syncedPushEndpoint.current = serialized.endpoint;
    }
    setPushActive(true);
  }, [accepted, browserToken, negocioSlug]);

  useEffect(() => {
    syncExistingPushSubscription().catch(() => {
      // Silencioso: si falla, el botón de activación sigue disponible.
    });
  }, [syncExistingPushSubscription, historyRound]);

  async function enablePushNotifications() {
    setPushPending(true);
    setPushMessage("");
    let step: PushStep = "inicio";
    try {
      if (!window.isSecureContext) {
        throw new Error("El sitio no está en un contexto seguro.");
      }
      if (!("serviceWorker" in navigator) || !("PushManager" in window)) {
        throw new Error("El navegador no admite service workers o Push.");
      }
      if (!("Notification" in window)) {
        throw new Error("Este navegador no ofrece permisos de notificación.");
      }
      step = "clave";
      const publicKey = import.meta.env.VITE_VAPID_PUBLIC_KEY;
      if (!publicKey) {
        setPushMessage("Falta VITE_VAPID_PUBLIC_KEY. Configura VAPID_PUBLIC_KEY en .env y vuelve a construir el frontend.");
        return;
      }
      const applicationServerKey = vapidKeyBytes(publicKey);
      if (applicationServerKey.length !== 65 || applicationServerKey[0] !== 4) {
        throw new Error("La clave VAPID debe ser una clave pública válida.");
      }
      step = "permiso";
      if (Notification.permission === "denied") {
        setPushMessage("El permiso de notificaciones está denegado. Cámbialo en la configuración del sitio del navegador y vuelve a intentarlo.");
        return;
      }
      const permission =
        Notification.permission === "granted"
          ? "granted"
          : await Notification.requestPermission();
      if (permission !== "granted") {
        setPushMessage("No se concedió el permiso para enviar notificaciones. Puedes permitirlo desde el aviso del navegador.");
        return;
      }
      step = "service-worker";
      await navigator.serviceWorker.register("/sw.js");
      const registration = await navigator.serviceWorker.ready;
      step = "suscripcion";
      const subscription =
        (await registration.pushManager.getSubscription()) ??
        (await registration.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey,
        }));
      const serialized = subscription.toJSON();
      if (!serialized.endpoint || !serialized.keys?.p256dh || !serialized.keys.auth) {
        throw new Error("El navegador devolvió una suscripción incompleta.");
      }
      step = "api";
      await api.subscribePush(negocioSlug, browserToken, {
        endpoint: serialized.endpoint,
        keys: {
          p256dh: serialized.keys.p256dh,
          auth: serialized.keys.auth,
        },
      });
      syncedPushEndpoint.current = serialized.endpoint;
      setPushActive(true);
      setPushMessage("Notificaciones activadas para este navegador.");
    } catch (error) {
      setPushMessage(getPushErrorMessage(error, step));
    } finally {
      setPushPending(false);
    }
  }

  if (stateQuery.isPending) {
    return (
      <PageFrame businessName={displayName} businessSlug={negocioSlug}>
        <LoadingPanel label="Cargando el estado del establecimiento…" />
      </PageFrame>
    );
  }

  if (stateQuery.isError || !business) {
    return (
      <PageFrame businessName={displayName} businessSlug={negocioSlug}>
        <ErrorPanel
          message={getErrorMessage(stateQuery.error)}
          onRetry={() => void stateQuery.refetch()}
        />
      </PageFrame>
    );
  }

  return (
    <PageFrame
      businessName={business.nombre}
      businessSlug={negocioSlug}
      onEnablePush={accepted ? () => void enablePushNotifications() : undefined}
      pushActive={pushActive}
      pushMessage={pushMessage}
      pushPending={pushPending}
    >
      <main className="mx-auto max-w-7xl px-3 py-5 sm:px-6 sm:py-8">
        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1.65fr)_minmax(19rem,0.9fr)] lg:gap-8">
          <section aria-label="Pronósticos de partidos" className="min-w-0">
            <div className="mb-5">
              <h1 className="text-2xl font-black tracking-tight text-ink dark:text-white sm:text-3xl">
                Bienvenido al sistema de predicciones Liga MX
              </h1>
              <p className="mt-2 text-sm italic text-slate-600 dark:text-slate-300 sm:text-base">
                “{REWARD_RULE}”
              </p>
            </div>

            {!business.habilitado_manual ? (
              <StatusNotice tone="warning">
                La participación está deshabilitada por el administrador para
                este establecimiento.
              </StatusNotice>
            ) : !businessIsOpen ? (
              <StatusNotice tone="warning">
                La participación está fuera del horario permitido. Puedes
                consultar tu historial y tus recompensas.
              </StatusNotice>
            ) : null}

            {accepted && (
              <MatchesView
                businessIsOpen={businessIsOpen}
                error={matchesQuery.error}
                isLoading={matchesQuery.isPending}
                matches={matchesQuery.data ?? []}
                onRetry={() => void matchesQuery.refetch()}
                onSave={(match, score) => setPendingSave({ match, score })}
              />
            )}
          </section>

          {accepted && (
            <aside className="min-w-0">
              <h2 className="mb-4 text-xl font-black italic text-ink dark:text-white sm:text-2xl">
                Otras secciones importantes
              </h2>
              <nav
                aria-label="Secciones de participación"
                className="mb-4 grid gap-2"
                role="tablist"
              >
                {views.map((item) => (
                  <button
                    aria-controls={`participant-panel-${item.id}`}
                    aria-selected={view === item.id}
                    className={`min-h-11 rounded-xl border px-4 py-2.5 text-left text-sm font-bold transition sm:text-base ${
                      view === item.id
                        ? "border-accent bg-accent text-on-accent shadow-sm"
                        : "border-slate-200 bg-white text-slate-700 hover:border-accent dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200"
                    }`}
                    id={`participant-tab-${item.id}`}
                    key={item.id}
                    onClick={() => {
                      if (item.id === "rewards") setRewardContext(null);
                      setView(item.id);
                    }}
                    role="tab"
                    type="button"
                  >
                    {item.label}
                  </button>
                ))}
              </nav>

              <div
                aria-labelledby={`participant-tab-${view}`}
                className="surface-card min-w-0 p-4 sm:p-5"
                id={`participant-panel-${view}`}
                role="tabpanel"
              >
                {view === "matches" && (
                  <UpcomingMatches
                    error={matchesQuery.error}
                    isLoading={matchesQuery.isPending}
                    matches={matchesQuery.data ?? []}
                    onRetry={() => void matchesQuery.refetch()}
                  />
                )}
                {view === "history" && (
                  <HistoryView
                    error={historyQuery.error}
                    history={history}
                    isLoading={historyQuery.isPending}
                    hasResolvedHistory={hasResolvedHistory}
                    onClear={() => setConfirmClear(true)}
                    onRetry={() => void historyQuery.refetch()}
                    onViewRewards={(context) => {
                      setRewardContext(context);
                      setView("rewards");
                    }}
                    round={historyRound}
                    onSelectRound={(round) => { setHistoryRound(round); setHistorySeries("TODOS"); }}
                    series={historySeries}
                    onSelectSeries={setHistorySeries}
                    onBack={() => { setHistoryRound(null); setHistorySeries("TODOS"); }}
                  />
                )}
                {view === "rewards" && (
                  <RewardsView
                    businessSlug={negocioSlug}
                    error={rewardsQuery.error}
                    isLoading={rewardsQuery.isPending}
                    rewards={rewardsQuery.data}
                    revealedRewardId={revealedRewardId}
                    rewardContext={rewardContext}
                    onReveal={setRevealedRewardId}
                    onRetry={() => void rewardsQuery.refetch()}
                  />
                )}
              </div>
            </aside>
          )}
        </div>
        {accepted && (
          <BracketLiguilla
            businessSlug={negocioSlug}
            browserToken={browserToken}
          />
        )}
      </main>

      {needsRules && (
        <Modal
          labelledBy="participation-rules-title"
          title="Reglas de uso y participación"
          actions={
            <button
              className="w-full rounded-xl bg-accent px-5 py-3 font-extrabold text-on-accent shadow-sm transition disabled:cursor-wait disabled:opacity-70 sm:w-auto"
              disabled={acceptRules.isPending}
              onClick={() => acceptRules.mutate()}
              type="button"
            >
              {acceptRules.isPending ? "Guardando…" : "Ok / Entendido"}
            </button>
          }
        >
          <ul className="space-y-3 text-sm leading-6 sm:text-base">
            <li>
              <strong className="text-ink dark:text-white">
                Participación anónima:
              </strong>{" "}
              no solicitamos datos personales. Tu participación se asocia a este
              navegador y a este establecimiento.
            </li>
            <li>
              <strong className="text-ink dark:text-white">
                Hasta 2 premios por ronda:
              </strong>{" "}
              acierta el marcador exacto al menos una vez en la Ida y/o en la
              Vuelta de cada ronda y gana 1 código en la Ida y 1 en la Vuelta
              (hasta 6 en toda la Liguilla). Los pronósticos cierran 30
              minutos antes del inicio y cada código vence a los 7 días.
            </li>
            <li>
              <strong className="text-ink dark:text-white">
                Condición de canje:
              </strong>{" "}
              compra mínima de {formatMoney(business.compra_minima)} en{" "}
              {business.nombre} para recibir {business.descripcion_premio}.
            </li>
          </ul>
          {acceptRules.isError && (
            <p className="mt-4 text-sm font-semibold text-rose-600" role="alert">
              {getErrorMessage(acceptRules.error)}
            </p>
          )}
        </Modal>
      )}

      {pendingSave && (
        <Modal
          labelledBy="save-prediction-title"
          onClose={() => setPendingSave(null)}
          title="¿Guardar este pronóstico?"
          actions={
            <>
              <button
                className="rounded-xl border border-slate-300 px-5 py-3 font-bold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
                onClick={() => setPendingSave(null)}
                type="button"
              >
                No
              </button>
              <button
                className="rounded-xl bg-accent px-5 py-3 font-extrabold text-on-accent disabled:opacity-60"
                disabled={savePrediction.isPending}
                onClick={() => savePrediction.mutate(pendingSave)}
                type="button"
              >
                {savePrediction.isPending ? "Guardando…" : "Sí"}
              </button>
            </>
          }
        >
          <p>
            {getClubName(pendingSave.match.equipo_local_slug) ??
              pendingSave.match.equipo_local_slug}{" "}
            <strong className="text-ink dark:text-white">
              {pendingSave.score.goles_local} -{" "}
              {pendingSave.score.goles_visitante}
            </strong>{" "}
            {getClubName(pendingSave.match.equipo_visitante_slug) ??
              pendingSave.match.equipo_visitante_slug}
          </p>
          {savePrediction.isError && (
            <p className="mt-3 text-sm font-semibold text-rose-600" role="alert">
              {getErrorMessage(savePrediction.error)}
            </p>
          )}
        </Modal>
      )}

      {confirmClear && (
        <Modal
          labelledBy="clear-history-title"
          onClose={() => setConfirmClear(false)}
          title="¿Limpiar pronósticos resueltos?"
          actions={
            <>
              <button
                className="rounded-xl border border-slate-300 px-5 py-3 font-bold dark:border-slate-700"
                onClick={() => setConfirmClear(false)}
                type="button"
              >
                No
              </button>
              <button
                className="rounded-xl bg-rose-600 px-5 py-3 font-extrabold text-white hover:bg-rose-700 disabled:opacity-60"
                disabled={clearHistory.isPending}
                onClick={() => clearHistory.mutate()}
                type="button"
              >
                {clearHistory.isPending ? "Limpiando…" : "Sí, limpiar"}
              </button>
            </>
          }
        >
          <p>
            Solo se ocultarán los registros de partidos resueltos. Los
            pronósticos pendientes y tus recompensas se conservarán.
          </p>
        </Modal>
      )}
    </PageFrame>
  );
}

function PageFrame({
  businessName,
  businessSlug,
  onEnablePush,
  pushActive = false,
  pushPending = false,
  pushMessage = "",
  children,
}: {
  businessName: string;
  businessSlug: string;
  onEnablePush?: () => void;
  pushActive?: boolean;
  pushPending?: boolean;
  pushMessage?: string;
  children: ReactNode;
}) {
  const { theme, toggleTheme } = useTheme();
  const branding = isBusinessSlug(businessSlug)
    ? negocios[businessSlug]
    : undefined;
  const [bannerIndex, setBannerIndex] = useState(0);
  useEffect(() => {
    if (!branding) return;
    const interval = window.setInterval(
      () => setBannerIndex((current) => (current + 1) % branding.banners.length),
      6500,
    );
    return () => window.clearInterval(interval);
  }, [branding]);

  return (
    <div className="min-h-screen bg-canvas text-ink dark:text-slate-100">
      <header className="border-b border-slate-200 bg-white/90 dark:border-slate-800 dark:bg-slate-950/90">
        <div className="mx-auto flex max-w-7xl flex-col gap-4 px-3 py-3 sm:px-6 lg:flex-row lg:items-center lg:gap-6">
          <div className="flex min-w-0 flex-1 items-center gap-3">
            <img
              alt="Liga MX"
              className="h-12 w-12 shrink-0 object-contain sm:h-14 sm:w-14"
              src={logoLigaMx}
            />
            <div className="min-w-0">
              <p className="text-sm font-bold text-slate-500 dark:text-slate-400 sm:text-base">
                Predicciones Liguilla
              </p>
              <p className="truncate text-lg font-black text-ink dark:text-white sm:text-xl">
                {businessName}
              </p>
            </div>
          </div>

          <div className="flex shrink-0 items-center justify-between gap-3 lg:justify-end">
            {branding && (
              <img
                alt={`Logo ${businessName}`}
                className="h-12 w-12 rounded-xl bg-white object-contain p-1 sm:h-14 sm:w-14"
                src={branding.logo}
              />
            )}
            <div className="flex flex-wrap items-center justify-end gap-2">
              <button
                aria-label={
                  theme === "dark" ? "Activar tema claro" : "Activar tema oscuro"
                }
                aria-pressed={theme === "dark"}
                className="grid h-11 w-11 place-items-center rounded-full border border-slate-300 bg-white text-xl font-bold text-slate-700 hover:border-accent dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                onClick={toggleTheme}
                type="button"
              >
                <span aria-hidden="true">{theme === "dark" ? "☀" : "◐"}</span>
              </button>
              {onEnablePush && pushActive && (
                <p
                  className="flex min-h-11 items-center rounded-xl bg-emerald-50 px-3 py-2 text-xs font-bold text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200 sm:text-sm"
                  role="status"
                >
                  🔔 Notificaciones activas
                </p>
              )}
              {onEnablePush && !pushActive && (
                <div className="flex max-w-52 flex-col items-end">
                  <button
                    className="min-h-11 rounded-xl border border-accent px-3 py-2 text-xs font-bold text-accent hover:bg-slate-100 disabled:cursor-wait disabled:opacity-60 dark:hover:bg-slate-800 sm:text-sm"
                    disabled={pushPending}
                    onClick={onEnablePush}
                    type="button"
                  >
                    {pushPending ? "Activando…" : "Activar notificaciones"}
                  </button>
                  {pushMessage && (
                    <p
                      className="mt-1 text-right text-xs text-slate-600 dark:text-slate-300"
                      role="status"
                    >
                      {pushMessage}
                    </p>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      </header>
      {branding && (
        <div className="mx-auto w-full max-w-7xl px-3 pt-4 sm:px-6 sm:pt-6">
          <div
            aria-label={`Banner Liga MX de ${businessName}, imagen ${bannerIndex + 1} de ${branding.banners.length}`}
            className="relative aspect-[16/7] w-full overflow-hidden rounded-2xl bg-slate-900 shadow-card sm:aspect-[21/6] sm:max-h-[220px]"
          >
            <img
              alt={`${businessName}: imagen panorámica Liga MX ${bannerIndex + 1}`}
              className="absolute inset-0 h-full w-full object-cover object-center transition-opacity duration-700"
              src={branding.banners[bannerIndex]}
            />
            <div className="absolute bottom-3 right-3 flex gap-2" aria-label="Seleccionar banner">
              {branding.banners.map((banner, index) => (
                <button
                  key={banner}
                  aria-label={`Mostrar banner ${index + 1}`}
                  aria-pressed={index === bannerIndex}
                  className={`h-2.5 w-7 rounded-full border border-white/80 shadow ${index === bannerIndex ? "bg-white" : "bg-black/40"}`}
                  onClick={() => setBannerIndex(index)}
                  type="button"
                />
              ))}
            </div>
          </div>
        </div>
      )}
      {children}
    </div>
  );
}

function MatchesView({
  matches,
  isLoading,
  error,
  businessIsOpen,
  onSave,
  onRetry,
}: {
  matches: Match[];
  isLoading: boolean;
  error: unknown;
  businessIsOpen: boolean;
  onSave: (match: Match, score: Score) => void;
  onRetry: () => void;
}) {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  if (isLoading) {
    return <LoadingPanel label="Cargando partidos de la fase activa…" />;
  }
  if (error) {
    return <ErrorPanel message={getErrorMessage(error)} onRetry={onRetry} />;
  }
  const openMatches = matches.filter(
    (match) =>
      match.habilitado_promocion &&
      match.estado === "PROGRAMADO" &&
      new Date(match.fecha_cierre_pronosticos).getTime() > now,
  );
  if (openMatches.length === 0) {
    return (
      <EmptyPanel>
        No hay ningún partido próximo, consulta las demás secciones.
      </EmptyPanel>
    );
  }

  return (
    <section aria-label="Próximos partidos" className="grid gap-5">
      {openMatches.map((match) => (
        <MatchCard
          businessIsOpen={businessIsOpen}
          key={match.partido_id}
          match={match}
          onSave={onSave}
        />
      ))}
    </section>
  );
}

function UpcomingMatches({
  matches,
  isLoading,
  error,
  onRetry,
}: {
  matches: Match[];
  isLoading: boolean;
  error: unknown;
  onRetry: () => void;
}) {
  if (isLoading) {
    return <LoadingPanel label="Cargando próximos partidos…" />;
  }
  if (error) {
    return <ErrorPanel message={getErrorMessage(error)} onRetry={onRetry} />;
  }
  if (matches.length === 0) {
    return (
      <EmptyPanel>
        No hay ningún partido próximo, consulta las demás secciones.
      </EmptyPanel>
    );
  }

  const upcomingMatches = matches.filter(
    (match) =>
      !match.habilitado_promocion &&
      match.estado === "PROGRAMADO" &&
      new Date(match.fecha_hora_inicio).getTime() > Date.now(),
  );
  if (upcomingMatches.length === 0) {
    return (
      <EmptyPanel>
        No hay ningún partido próximo, consulta las demás secciones.
      </EmptyPanel>
    );
  }

  return (
    <ul className="grid gap-3">
      {upcomingMatches.map((match) => (
        <li
          className="rounded-2xl border border-slate-200 p-3 dark:border-slate-800"
          key={match.partido_id}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="rounded-full bg-blue-50 px-3 py-1.5 text-xs font-extrabold text-blue-800 dark:bg-blue-950 dark:text-blue-100">
              {roundName(match.tipo_fase, match.fase_nombre)} · {match.juego_serie === "IDA" ? "Ida" : "Vuelta"}
            </span>
            <time
              className="text-sm font-semibold text-slate-600 dark:text-slate-300"
              dateTime={match.fecha_hora_inicio}
            >
              {new Intl.DateTimeFormat("es-MX", {
                weekday: "long",
                day: "numeric",
                month: "long",
                year: "numeric",
                hour: "2-digit",
                minute: "2-digit",
                timeZone: "America/Mexico_City",
              }).format(new Date(match.fecha_hora_inicio))}
            </time>
          </div>
          <div className="mt-3 grid grid-cols-2 gap-2">
            <div className="min-w-0">
              <ClubLogo
                position={match.posicion_local}
                slug={match.equipo_local_slug}
              />
              <p className="mt-2 break-words text-center text-xs font-bold text-ink dark:text-white">
                {getClubName(match.equipo_local_slug)}
              </p>
            </div>
            <div className="min-w-0">
              <ClubLogo
                position={match.posicion_visitante}
                slug={match.equipo_visitante_slug}
              />
              <p className="mt-2 break-words text-center text-xs font-bold text-ink dark:text-white">
                {getClubName(match.equipo_visitante_slug)}
              </p>
            </div>
          </div>
        </li>
      ))}
    </ul>
  );
}

function MatchCard({
  match,
  businessIsOpen,
  onSave,
}: {
  match: Match;
  businessIsOpen: boolean;
  onSave: (match: Match, score: Score) => void;
}) {
  const [score, setScore] = useState<Score>(() => ({
    goles_local: match.pronostico_actual?.goles_local ?? 0,
    goles_visitante: match.pronostico_actual?.goles_visitante ?? 0,
  }));
  const countdown = useCountdown(match.fecha_cierre_pronosticos);
  const isMatchOpen = match.estado === "PROGRAMADO" && !countdown.closed;
  const canEdit = businessIsOpen && isMatchOpen;

  useEffect(() => {
    setScore({
      goles_local: match.pronostico_actual?.goles_local ?? 0,
      goles_visitante: match.pronostico_actual?.goles_visitante ?? 0,
    });
  }, [match.pronostico_actual?.goles_local, match.pronostico_actual?.goles_visitante]);

  const homeName =
    getClubName(match.equipo_local_slug) ?? match.equipo_local_slug;
  const awayName =
    getClubName(match.equipo_visitante_slug) ?? match.equipo_visitante_slug;

  return (
    <article className="rounded-3xl border border-slate-200 bg-white p-3 shadow-card dark:border-slate-800 dark:bg-slate-900 sm:p-6">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <span className="rounded-full bg-accent px-3 py-1 text-xs font-extrabold uppercase tracking-wide text-on-accent">
          {formatMatchDate(match.fecha_hora_inicio)}
        </span>
        <span className="rounded-full bg-blue-50 px-3 py-1.5 text-xs font-extrabold text-blue-800 dark:bg-blue-950 dark:text-blue-100">
          {roundName(match.tipo_fase, match.fase_nombre)} · {match.juego_serie === "IDA" ? "Ida" : "Vuelta"}
        </span>
        <span className="rounded-full bg-amber-50 px-3 py-1.5 text-xs font-bold text-amber-800 dark:bg-amber-950/60 dark:text-amber-200">
          Cierre {formatMatchDate(match.fecha_cierre_pronosticos)} · faltan {countdown.formatted}
        </span>
      </div>

      <div className="grid grid-cols-2 items-center gap-x-2 gap-y-4 lg:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] lg:gap-6">
        <ClubLogo
          position={match.posicion_local}
          slug={match.equipo_local_slug}
        />
        <div className="col-span-2 order-3 flex min-w-0 flex-col items-center gap-2 lg:col-span-1 lg:order-none lg:gap-4">
          <span className="text-xs font-black uppercase tracking-[0.18em] text-slate-400">
            Marcador
          </span>
          <div className="flex max-w-full items-center gap-1 sm:gap-3">
            <GoalPicker
              disabled={!canEdit}
              label={`local ${homeName}`}
              onChange={(value) =>
                setScore((current) => ({ ...current, goles_local: value }))
              }
              value={score.goles_local}
            />
            <span className="font-black text-slate-300">:</span>
            <GoalPicker
              disabled={!canEdit}
              label={`visitante ${awayName}`}
              onChange={(value) =>
                setScore((current) => ({ ...current, goles_visitante: value }))
              }
              value={score.goles_visitante}
            />
          </div>
        </div>
        <ClubLogo
          position={match.posicion_visitante}
          slug={match.equipo_visitante_slug}
        />
      </div>

      {!businessIsOpen && (
        <p className="mt-5 text-center text-sm font-semibold text-amber-700 dark:text-amber-300">
          No se pueden guardar pronósticos fuera del horario del establecimiento.
        </p>
      )}

      <div className="mt-6 flex flex-wrap justify-center gap-3">
        <button
          className="min-h-11 rounded-xl border border-slate-300 px-5 py-2.5 text-sm font-bold text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
          disabled={!canEdit}
          onClick={() => setScore({ goles_local: 0, goles_visitante: 0 })}
          type="button"
        >
          Limpiar marcador
        </button>
        <button
          className="min-h-11 rounded-xl bg-accent px-6 py-2.5 text-sm font-extrabold text-on-accent shadow-sm transition disabled:cursor-not-allowed disabled:opacity-45"
          disabled={!canEdit}
          onClick={() => onSave(match, score)}
          type="button"
        >
          Guardar marcador
        </button>
      </div>
    </article>
  );
}

function HistoryView({
  history,
  isLoading,
  error,
  hasResolvedHistory,
  onClear,
  onRetry,
  onViewRewards,
  round,
  onSelectRound,
  series,
  onSelectSeries,
  onBack,
}: {
  history: HistoryItem[];
  isLoading: boolean;
  error: unknown;
  hasResolvedHistory: boolean;
  onClear: () => void;
  onRetry: () => void;
  onViewRewards: (context: RewardContext) => void;
  round: LiguillaTipoFase | null;
  onSelectRound: (round: LiguillaTipoFase) => void;
  series: HistorySeries;
  onSelectSeries: (series: HistorySeries) => void;
  onBack: () => void;
}) {
  if (isLoading) {
    return <LoadingPanel label="Cargando tu historial…" />;
  }
  if (error) {
    return <ErrorPanel message={getErrorMessage(error)} onRetry={onRetry} />;
  }
  if (!round) {
    return (
      <section className="space-y-4">
        <h3 className="text-lg font-black dark:text-white">Historial de predicciones</h3>
        <div className="grid gap-3">
          {historyRounds.map((item) => (
            <button
              className="min-h-14 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-left font-bold hover:border-accent dark:border-slate-700 dark:bg-slate-950"
              key={item.key}
              onClick={() => onSelectRound(item.key)}
              type="button"
            >Ronda: {item.label}</button>
          ))}
        </div>
      </section>
    );
  }
  const selectedRound = historyRounds.find((item) => item.key === round)!;
  const roundHistory = history
    .filter((item) => roundType(item.tipo_fase, item.fase_nombre) === round && (series === "TODOS" || item.juego_serie === series))
    .sort((left, right) => new Date(left.fecha_hora_inicio).getTime() - new Date(right.fecha_hora_inicio).getTime());
  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-lg font-black dark:text-white">
            Ronda: {selectedRound.label}
          </h3>
        </div>
      </div>
      <div aria-label="Filtrar partidos por juego de serie" className="grid grid-cols-3 gap-2" role="group">
        {(["TODOS", "IDA", "VUELTA"] as const).map((filter) => (
          <button
            aria-pressed={series === filter}
            className={`min-h-10 rounded-lg px-3 py-2 text-sm font-bold ${series === filter ? "bg-accent text-on-accent" : "border border-slate-300 dark:border-slate-700"}`}
            key={filter}
            onClick={() => onSelectSeries(filter)}
            type="button"
          >
            {filter === "TODOS" ? "Todos" : filter === "IDA" ? "Ida" : "Vuelta"}
          </button>
        ))}
      </div>
      <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
        {roundHistory.length === 0 ? (
          <p className="font-semibold leading-6 text-slate-600 dark:text-slate-300">
            Aún no tienes partidos pronosticados en esta ronda.
          </p>
        ) : (
          <div className="grid gap-4">
            {roundHistory.map((item) => {
              const homeName =
                getClubName(item.equipo_local_slug) ?? item.equipo_local_slug;
              const awayName =
                getClubName(item.equipo_visitante_slug) ??
                item.equipo_visitante_slug;
              const hasFinalScore =
                item.goles_local_final != null &&
                item.goles_visitante_final != null;

              return (
                <article
                  className="border-b border-slate-200 pb-4 last:border-0 last:pb-0 dark:border-slate-800"
                  key={item.pronostico_id}
                >
                  <p className="text-sm text-slate-500 dark:text-slate-400">
                    {formatMatchDate(item.fecha_hora_inicio)}
                  </p>
                  <p className="mt-1 font-bold text-ink dark:text-white">
                    {homeName} vs {awayName}
                  </p>
                  <p className="mt-1 text-sm font-bold text-accent">
                    {roundName(item.tipo_fase, item.fase_nombre)} · {item.juego_serie === "IDA" ? "Ida" : "Vuelta"}
                  </p>
                  <p className="mt-2 text-sm">
                    Pronóstico previo:{" "}
                    <strong className="tabular-nums">
                      {item.goles_local} - {item.goles_visitante}
                    </strong>
                  </p>
                  <p className="mt-1 text-sm">
                    Resultado final:{" "}
                    <strong className="tabular-nums">
                      {hasFinalScore
                        ? `${item.goles_local_final} - ${item.goles_visitante_final}`
                        : resolvedStates.has(item.estado_partido)
                          ? "No disponible"
                          : "Pendiente"}
                    </strong>
                  </p>
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <span
                      className={`rounded-full px-3 py-1 text-xs font-bold ${
                        item.acertado === true
                          ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200"
                          : item.acertado === false
                            ? "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-200"
                            : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                      }`}
                    >
                      {item.acertado === true
                        ? "Acertado"
                        : item.acertado === false
                          ? "Sin acertar"
                          : "Pendiente"}
                    </span>
                    {item.acertado === true && (
                      <button
                        className="text-left text-sm font-semibold text-accent underline underline-offset-2"
                        onClick={() =>
                          onViewRewards({
                            ronda: round,
                            juego_serie: item.juego_serie,
                            partido_id: item.partido_id,
                          })
                        }
                        type="button"
                      >
                        Felicidades, consulta Mis recompensas
                      </button>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
      <div className="flex flex-col gap-2">
        <button
          className="min-h-11 rounded-xl bg-emerald-600 px-4 py-3 text-sm font-bold text-white transition hover:bg-emerald-700 disabled:cursor-not-allowed disabled:bg-slate-300 disabled:text-slate-600 dark:disabled:bg-slate-700 dark:disabled:text-slate-400"
          disabled={!hasResolvedHistory}
          onClick={onClear}
          type="button"
        >
          Limpiar historial
        </button>
        <p className="text-xs text-slate-500 dark:text-slate-400">
          Se conservan tus pronósticos pendientes y códigos ganados.
        </p>
      </div>
      <button
        className="min-h-11 w-full rounded-xl border border-slate-300 px-5 py-3 font-bold dark:border-slate-700"
        onClick={onBack}
        type="button"
      >Regresar</button>
    </section>
  );
}

function RewardsView({
  businessSlug,
  rewards,
  isLoading,
  error,
  revealedRewardId,
  rewardContext,
  onReveal,
  onRetry,
}: {
  businessSlug: string;
  rewards: Rewards | undefined;
  isLoading: boolean;
  error: unknown;
  revealedRewardId: string | null;
  rewardContext: RewardContext | null;
  onReveal: (rewardId: string | null) => void;
  onRetry: () => void;
}) {
  const focusedCardRef = useRef<HTMLElement | null>(null);
  // Una tarjeta por (ronda, juego de serie): RN-13 permite 1 código en la Ida
  // y 1 en la Vuelta de cada ronda. Orden fijo de Liguilla para que ningún
  // código sustituya ni tape a otro.
  const rounds = [...(rewards?.rondas ?? [])].sort(
    (left, right) =>
      left.orden_fase - right.orden_fase ||
      legOrder(left.juego_serie) - legOrder(right.juego_serie),
  );
  const sameLeg = (round: RewardRound) =>
    rewardContext !== null &&
    roundType(round.tipo_fase, round.ronda) === rewardContext.ronda &&
    round.juego_serie === rewardContext.juego_serie;
  const focusedRound = rewardContext
    ? rounds.find(
        (round) => round.partido_id === rewardContext.partido_id && sameLeg(round),
      ) ?? rounds.find(sameLeg)
    : undefined;
  const focusedId = focusedRound ? rewardCardId(focusedRound) : undefined;

  useEffect(() => {
    focusedCardRef.current?.scrollIntoView?.({
      behavior: "smooth",
      block: "center",
    });
  }, [focusedId]);

  if (isLoading) {
    return <LoadingPanel label="Cargando tus recompensas…" />;
  }
  if (error) {
    return <ErrorPanel message={getErrorMessage(error)} onRetry={onRetry} />;
  }
  if (!rewards) {
    return <LoadingPanel label="Cargando tus recompensas…" />;
  }
  const branding = isBusinessSlug(businessSlug)
    ? negocios[businessSlug]
    : undefined;
  const contextLabel = rewardContext
    ? `${historyRounds.find((round) => round.key === rewardContext.ronda)?.label ?? ""} · ${legLabel(rewardContext.juego_serie)}`
    : undefined;

  return (
    <section className="space-y-4">
      {branding && (
        <img
          alt={`Logo ${branding.nombre}`}
          className="h-14 w-14 rounded-xl bg-white object-contain p-1"
          src={branding.logo}
        />
      )}
      <div>
        <p className="text-sm font-extrabold uppercase tracking-wide text-accent">
          Mis recompensas
        </p>
        <h3 className="mt-1 text-xl font-black text-ink dark:text-white">
          {rewards.descripcion_premio}
        </h3>
        <p className="mt-2 text-sm leading-6 text-slate-600 dark:text-slate-300">
          Válido en tu próxima compra de al menos{" "}
          <strong>{formatMoney(rewards.compra_minima)}</strong>.
        </p>
      </div>
      <p className="text-sm italic text-slate-600 dark:text-slate-300">
        {REWARD_RULE}
      </p>
      {rewardContext && !focusedRound && rounds.length > 0 && (
        <p
          className="rounded-xl bg-amber-50 px-4 py-3 text-sm font-semibold text-amber-900 dark:bg-amber-950/50 dark:text-amber-100"
          role="status"
        >
          Aún no hay un código registrado para la ronda {contextLabel}.
        </p>
      )}
      {rounds.length ? (
        <ul aria-label="Recompensas por ronda" className="grid gap-4">
          {rounds.map((round) => {
            const cardId = rewardCardId(round);
            const focused = cardId === focusedId;
            const revealed = revealedRewardId === cardId;
            const matchName =
              round.equipo_local_slug && round.equipo_visitante_slug
                ? `${getClubName(round.equipo_local_slug)} vs ${getClubName(round.equipo_visitante_slug)}`
                : round.partido;
            const leg = round.juego_serie ? ` · ${legLabel(round.juego_serie)}` : "";
            const current = round.estado_codigo === "VALIDO" && round.codigo;
            return (
              <li
                aria-current={focused ? "true" : undefined}
                aria-label={`Recompensa ${round.ronda}${leg}`}
                className={`rounded-2xl p-4 text-center ${
                  current
                    ? "bg-emerald-600 text-white"
                    : "border border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-200"
                } ${focused ? "ring-4 ring-amber-400 ring-offset-2 dark:ring-offset-slate-900" : ""}`}
                key={cardId}
                ref={focused ? (node) => { focusedCardRef.current = node; } : undefined}
              >
                {focused && (
                  <p className="mb-2 inline-block rounded-full bg-amber-400 px-3 py-0.5 text-xs font-black uppercase tracking-wide text-slate-900">
                    Ronda seleccionada
                  </p>
                )}
                <p className="text-sm font-black uppercase tracking-wide">
                  Ronda: {round.ronda}
                  {leg}
                </p>
                <p className="mt-1 text-xs font-bold">
                  {matchName}
                  {round.fecha ? ` · ${formatMatchDate(round.fecha)}` : ""}
                </p>
                {current ? (
                  <>
                    {round.fecha_vencimiento && (
                      <p className="mt-1 text-xs">
                        Válido hasta {formatMatchDate(round.fecha_vencimiento)}{" "}
                        (7 días naturales)
                      </p>
                    )}
                    {revealed ? (
                      <p
                        className="mt-2 font-mono text-3xl font-black tracking-[0.3em]"
                        data-testid="reward-code"
                      >
                        {round.codigo}
                      </p>
                    ) : (
                      <p className="mt-2 text-xl font-bold tracking-[0.3em]">
                        •••••
                      </p>
                    )}
                    <button
                      className="mt-3 min-h-11 rounded-xl border border-white px-5 py-2 font-extrabold text-white hover:bg-white/10"
                      onClick={() => onReveal(revealed ? null : cardId)}
                      type="button"
                    >
                      {revealed ? "Ocultar código" : "Ver código"}
                    </button>
                  </>
                ) : (
                  <p className="mt-3 text-sm font-semibold">
                    {rewardRoundMessage(round, matchName)}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="rounded-2xl border border-slate-200 p-4 font-semibold text-slate-600 dark:border-slate-800 dark:text-slate-300">
          No has acertado ningún partido aún, sigue intentando.
        </p>
      )}
    </section>
  );
}

function rewardRoundMessage(round: RewardRound, matchName: string): string {
  if (round.estado_codigo === "RETENIDO") {
    return `Has acertado: ${matchName}, pero aún no se han enviado los códigos, consulta un poco más tarde, por favor.`;
  }
  if (round.estado_codigo === "RECLAMADO") {
    return round.fecha_reclamo
      ? sentence(`Código canjeado el ${formatMatchDate(round.fecha_reclamo)}`)
      : "Código canjeado.";
  }
  return round.fecha_vencimiento
    ? sentence(`Código vencido el ${formatMatchDate(round.fecha_vencimiento)}`)
    : "Código vencido.";
}

/** Cierra la frase sin duplicar el punto de abreviaturas como "p.m.". */
function sentence(text: string): string {
  return text.endsWith(".") ? text : `${text}.`;
}

function rewardCardId(round: RewardRound): string {
  return `${round.fase_id}-${round.juego_serie ?? "IDA"}`;
}

function legOrder(leg: RewardRound["juego_serie"]): number {
  return leg === "VUELTA" ? 1 : 0;
}

function legLabel(leg: "IDA" | "VUELTA"): string {
  return leg === "IDA" ? "Ida" : "Vuelta";
}

function StatusNotice({
  tone,
  children,
}: {
  tone: "warning";
  children: ReactNode;
}) {
  return (
    <p
      className={`mb-6 rounded-2xl border px-5 py-4 text-sm font-semibold ${
        tone === "warning"
          ? "border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950/50 dark:text-amber-100"
          : ""
      }`}
      role="status"
    >
      {children}
    </p>
  );
}

function EmptyPanel({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-3xl border border-dashed border-slate-300 bg-white/70 px-6 py-14 text-center text-lg font-bold leading-7 text-slate-600 dark:border-slate-700 dark:bg-slate-900/70 dark:text-slate-300">
      {children}
    </div>
  );
}

function LoadingPanel({ label }: { label: string }) {
  return (
    <div
      aria-live="polite"
      className="rounded-3xl border border-slate-200 bg-white p-8 text-center font-semibold text-slate-500 shadow-sm dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300"
    >
      <span className="mr-3 inline-block h-4 w-4 animate-spin rounded-full border-2 border-brand-600 border-t-transparent align-middle" />
      {label}
    </div>
  );
}

function ErrorPanel({
  message,
  onRetry,
}: {
  message: string;
  onRetry: () => void;
}) {
  return (
    <div
      className="rounded-3xl border border-rose-200 bg-rose-50 p-6 text-rose-900 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-100"
      role="alert"
    >
      <p className="font-bold">{message}</p>
      <button
        className="mt-4 rounded-lg border border-current px-4 py-2 text-sm font-bold"
        onClick={onRetry}
        type="button"
      >
        Reintentar
      </button>
    </div>
  );
}
