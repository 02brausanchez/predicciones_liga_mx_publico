import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import AppHeader from "../components/AppHeader";
import BuscadorCodigo from "../components/BuscadorCodigo";
import ClubLogo from "../components/ClubLogo";
import Modal from "../components/Modal";
import {
  api,
  ApiError,
  STAFF_SESSION_EXPIRED_EVENT,
} from "../api/client";
import type {
  ActiveLiguillaPhase,
  LiguillaTournament,
  AdminBusiness,
  AdminMatch,
  LiguillaTipoFase,
  LoginResponse,
  OfflineRedemptionResult,
  PendingRedemption,
  RewardCodeStatus,
  StaffRewardCode,
  StaffWinner,
  ApiSyncStatus,
  ControlledConflict,
  ControlledModeStatus,
  ControlledStrategy,
  PushTestResult,
} from "../api/types";
import { useOnlineStatus } from "../hooks/useOnlineStatus";
import { clearBrowserCaches } from "../services/localCache";
import { useTheme } from "../hooks/useTheme";
import {
  activateBusinessScope,
  addPendingRedemption,
  clearOfflineStorage,
  countPendingRedemptions,
  findCachedCode,
  getCachedCodes,
  getPendingRedemptions,
  getTournamentScope,
  removePendingRedemption,
  replaceCachedCodes,
  saveLastSync,
  syncTournamentScope,
  type TournamentScope,
  updateCachedCode,
} from "../services/offlineStorage";
import {
  applyEstablecimiento,
  logoLigaMx,
  negocios,
} from "../utils/brandAssets";
import { getClubLogo, getClubName } from "../utils/clubLogos";
import clubCatalog from "../assets/logos_clubes/included-logos.json";

type Role = "ENCARGADO" | "ADMINISTRADOR";
type BusinessSlug = "los-peques" | "el-nuevo-milenio";

const MASKED_CODE = "*****";

interface StaffSession extends LoginResponse {
  negocio_slug?: BusinessSlug;
}

const businessOptions: {
  slug: BusinessSlug;
  label: string;
  logo: string;
}[] = [
  {
    slug: "los-peques",
    label: negocios["los-peques"].nombre,
    logo: negocios["los-peques"].logo,
  },
  {
    slug: "el-nuevo-milenio",
    label: negocios["el-nuevo-milenio"].nombre,
    logo: negocios["el-nuevo-milenio"].logo,
  },
];

const SESSION_KEY = "predicciones-staff-session";
const clubs = clubCatalog as { slug: string; name: string }[];

interface LoginAttempt {
  role: Role;
  businessSlug?: BusinessSlug;
  pin?: string;
  password?: string;
}

interface MatchToggleChange {
  match: AdminMatch;
  enabled: boolean;
}

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  return error instanceof Error
    ? error.message
    : "No se pudo completar la solicitud. Intenta de nuevo.";
}

function isResultMatch(match: AdminMatch) {
  return (
    match.estado === "FINALIZADO_RETENIDO" ||
    match.estado === "CERRADO_ENVIADO" ||
    match.estado === "SUSPENDIDO" ||
    match.goles_local_final !== null ||
    match.goles_visitante_final !== null
  );
}

function pendingSignOutMessage(pending: number): string {
  const canjes = pending === 1 ? "1 canje registrado" : `${pending} canjes registrados`;
  return (
    `Hay ${canjes} sin conexión que aún no se envían al servidor.\n\n` +
    "Lo recomendable es conectarse y esperar a que se sincronicen antes de salir. " +
    "Si cierras sesión, se conservarán en este dispositivo y se enviarán cuando " +
    "el encargado de ese negocio vuelva a iniciar sesión aquí con conexión.\n\n" +
    "¿Cerrar sesión de todos modos?"
  );
}

function restoreSession(): StaffSession | null {
  const raw = sessionStorage.getItem(SESSION_KEY);
  if (!raw) {
    return null;
  }
  try {
    const stored = JSON.parse(raw) as StaffSession;
    return stored.access_token &&
      (stored.rol === "ENCARGADO" || stored.rol === "ADMINISTRADOR")
      ? stored
      : null;
  } catch {
    sessionStorage.removeItem(SESSION_KEY);
    return null;
  }
}

export default function PersonalPage() {
  const [role, setRole] = useState<Role | null>(null);
  const [pins, setPins] = useState<Record<BusinessSlug, string>>({
    "los-peques": "",
    "el-nuevo-milenio": "",
  });
  const [password, setPassword] = useState("");
  const [staffSession, setStaffSession] = useState<StaffSession | null>(
    restoreSession,
  );
  const [cleanupError, setCleanupError] = useState<string | null>(null);
  const [sessionExpired, setSessionExpired] = useState(false);
  useEffect(() => {
    applyEstablecimiento("personal");
  }, []);
  useEffect(() => {
    const handleExpiredSession = () => {
      sessionStorage.removeItem(SESSION_KEY);
      setStaffSession(null);
      setRole(null);
      setPassword("");
      setSessionExpired(true);
    };
    window.addEventListener(STAFF_SESSION_EXPIRED_EVENT, handleExpiredSession);
    return () =>
      window.removeEventListener(
        STAFF_SESSION_EXPIRED_EVENT,
        handleExpiredSession,
      );
  }, []);

  const login = useMutation({
    mutationFn: (attempt: LoginAttempt) =>
      attempt.role === "ENCARGADO"
        ? api.login({
            rol: attempt.role,
            negocio_slug: attempt.businessSlug,
            pin: attempt.pin,
          })
        : api.login({ rol: attempt.role, password: attempt.password }),
    onSuccess: (result, attempt) => {
      const session: StaffSession = {
        ...result,
        negocio_slug:
          attempt.role === "ENCARGADO" ? attempt.businessSlug : undefined,
      };
      sessionStorage.setItem(SESSION_KEY, JSON.stringify(session));
      setStaffSession(session);
      setPins({ "los-peques": "", "el-nuevo-milenio": "" });
      setPassword("");
      setSessionExpired(false);
    },
  });

  async function signOut() {
    try {
      // SEC-04: nunca cerrar sesión en silencio con canjes offline sin enviar.
      const pending = await countPendingRedemptions();
      if (pending > 0 && !window.confirm(pendingSignOutMessage(pending))) {
        return;
      }
      await clearOfflineStorage();
      setCleanupError(null);
    } catch (error) {
      setCleanupError(
        error instanceof Error
          ? error.message
          : "No se pudo limpiar el almacenamiento local.",
      );
      return;
    }
    sessionStorage.removeItem(SESSION_KEY);
    setStaffSession(null);
    setRole(null);
  }

  if (staffSession?.rol === "ADMINISTRADOR") {
    return (
      <AdminDashboard
        accessToken={staffSession.access_token}
        cleanupError={cleanupError}
        onSignOut={() => void signOut()}
      />
    );
  }

  if (staffSession?.rol === "ENCARGADO") {
    const activeBusiness = businessOptions.find(
      (business) => business.slug === staffSession.negocio_slug,
    );
    if (activeBusiness) {
      return (
        <EncargadoDashboard
          accessToken={staffSession.access_token}
          business={activeBusiness}
          cleanupError={cleanupError}
          onSignOut={() => void signOut()}
        />
      );
    }

    return (
      <div className="min-h-screen text-ink dark:text-slate-100">
        <AppHeader businessName="Acceso del personal" showConnectivity />
        <main className="mx-auto max-w-4xl px-4 py-12 sm:px-6">
          <section className="rounded-3xl border border-slate-200 bg-white p-7 shadow-card dark:border-slate-800 dark:bg-slate-900 sm:p-10">
            <h1 className="text-2xl font-black">Sesión de Encargado inválida</h1>
            <p className="mt-3 text-slate-600 dark:text-slate-300" role="alert">
              La sesión no contiene un establecimiento autorizado. Cierra
              sesión e ingresa nuevamente.
            </p>
            {cleanupError && (
              <p className="mt-4 text-sm font-semibold text-rose-700 dark:text-rose-200" role="alert">
                {cleanupError}
              </p>
            )}
            <button
              className="mt-6 min-h-11 rounded-xl border border-slate-300 px-5 py-3 font-bold hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800"
              onClick={() => void signOut()}
              type="button"
            >
              Cerrar sesión
            </button>
          </section>
        </main>
      </div>
    );
  }

  return (
    <div className="min-h-screen text-ink dark:text-slate-100">
      <StaffLoginHeader />
      <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6 sm:py-12">
        <header className="mb-10 text-center">
          <h1 className="text-3xl font-black tracking-tight sm:text-5xl">
            Administración de predicciones Liga MX
          </h1>
          <p className="mt-6 text-lg font-semibold text-slate-600 dark:text-slate-300">
            Elija el rol al que pertenece:
          </p>
        </header>

        {sessionExpired && (
          <p
            className="mb-6 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-center text-sm font-bold text-amber-900 dark:border-amber-900 dark:bg-amber-950/50 dark:text-amber-100"
            role="alert"
          >
            Tu sesión expiró. Inicia sesión nuevamente para continuar.
          </p>
        )}

        {!role ? (
          <section
            aria-label="Seleccionar rol"
            className="grid gap-5 sm:grid-cols-2 sm:gap-8"
          >
            <RoleCard
              icon="encargado"
              onClick={() => setRole("ENCARGADO")}
              title="Encargado"
            />
            <RoleCard
              icon="administrador"
              onClick={() => setRole("ADMINISTRADOR")}
              title="Administrador"
            />
          </section>
        ) : role === "ENCARGADO" ? (
          <section>
            <button
              className="mb-6 min-h-11 font-bold text-accent hover:underline"
              onClick={() => {
                setRole(null);
                login.reset();
              }}
              type="button"
            >
              ← Cambiar rol
            </button>
            <h2 className="mb-7 text-center text-2xl font-black sm:text-4xl">
              ¿Encargado de qué negocio?
            </h2>
            <div className="grid gap-6 md:grid-cols-2">
              {businessOptions.map((business) => (
                <BusinessPinCard
                  business={business}
                  error={
                    login.isError &&
                    login.variables?.businessSlug === business.slug
                      ? getErrorMessage(login.error)
                      : undefined
                  }
                  isLoading={login.isPending}
                  key={business.slug}
                  onPinChange={(value) =>
                    setPins((current) => ({
                      ...current,
                      [business.slug]: value,
                    }))
                  }
                  onSubmit={(pin) =>
                    login.mutate({
                      role: "ENCARGADO",
                      businessSlug: business.slug,
                      pin,
                    })
                  }
                  pin={pins[business.slug]}
                />
              ))}
            </div>
          </section>
        ) : (
          <section className="mx-auto max-w-xl rounded-3xl border border-slate-200 bg-white p-6 shadow-card dark:border-slate-800 dark:bg-slate-900 sm:p-8">
            <button
              className="mb-6 min-h-11 text-sm font-bold text-accent hover:underline"
              onClick={() => {
                setRole(null);
                login.reset();
              }}
              type="button"
            >
              ← Cambiar rol
            </button>
            <h2 className="text-2xl font-black dark:text-white">
              Ingreso de administrador
            </h2>
            <form
              className="mt-6 space-y-5"
              onSubmit={(event) => {
                event.preventDefault();
                login.mutate({ role: "ADMINISTRADOR", password });
              }}
            >
              <label className="block">
                <span className="mb-2 block text-sm font-bold">
                  Contraseña maestra
                </span>
                <input
                  autoComplete="current-password"
                  className="min-h-12 w-full rounded-xl border border-slate-300 bg-white px-4 py-3 dark:border-slate-700 dark:bg-slate-950"
                  onChange={(event) => setPassword(event.target.value)}
                  required
                  type="password"
                  value={password}
                />
              </label>
              {login.isError && (
                <p className="rounded-xl bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-700 dark:bg-rose-950/50 dark:text-rose-200" role="alert">
                  {getErrorMessage(login.error)}
                </p>
              )}
              <button
                className="min-h-12 w-full rounded-xl bg-accent px-5 py-3.5 font-extrabold text-on-accent shadow-sm transition disabled:cursor-wait disabled:opacity-60"
                disabled={login.isPending || password.length === 0}
                type="submit"
              >
                {login.isPending ? "Validando…" : "Ingresar"}
              </button>
            </form>
          </section>
        )}
      </main>
    </div>
  );
}

function StaffLoginHeader() {
  const { theme, toggleTheme } = useTheme();

  return (
    <header className="border-b border-slate-200 bg-white/90 dark:border-slate-800 dark:bg-slate-950/90">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <img
            alt="Liga MX"
            className="h-12 w-12 object-contain sm:h-14 sm:w-14"
            src={logoLigaMx}
          />
          <img
            alt="Administración del sistema"
            className="h-12 w-12 rounded-xl bg-white object-contain p-1 sm:h-14 sm:w-14"
            src={negocios.personal.logo}
          />
          <span className="hidden text-sm font-bold text-slate-600 dark:text-slate-300 sm:block">
            Acceso del personal
          </span>
        </div>
        <button
          aria-label={theme === "dark" ? "Activar tema claro" : "Activar tema oscuro"}
          aria-pressed={theme === "dark"}
          className="grid h-11 w-11 shrink-0 place-items-center rounded-full border border-slate-300 bg-white text-xl font-bold text-slate-700 hover:border-accent dark:border-slate-700 dark:bg-slate-900 dark:text-white"
          onClick={toggleTheme}
          type="button"
        >
          <span aria-hidden="true">{theme === "dark" ? "☀" : "◐"}</span>
        </button>
      </div>
    </header>
  );
}

function AdminDashboard({
  accessToken,
  cleanupError,
  onSignOut,
}: {
  accessToken: string;
  cleanupError: string | null;
  onSignOut: () => void;
}) {
  const { theme, toggleTheme } = useTheme();

  return (
    <div className="min-h-screen bg-canvas text-ink dark:text-slate-100">
      <header className="border-b border-slate-200 bg-white/90 dark:border-slate-800 dark:bg-slate-950/90">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <a
            aria-label="Panel del Administrador Liga MX"
            className="flex min-w-0 items-center gap-3"
            href="/personal"
          >
            <img
              alt="Liga MX"
              className="h-12 w-12 object-contain sm:h-14 sm:w-14"
              src={logoLigaMx}
            />
            <img
              alt="Administración del sistema"
              className="h-12 w-12 rounded-xl bg-white object-contain p-1 sm:h-14 sm:w-14"
              src={negocios.personal.logo}
            />
            <span className="min-w-0">
              <span className="block truncate text-sm font-bold text-slate-500 dark:text-slate-400">
                Predicciones Liguilla
              </span>
              <span className="block truncate text-lg font-black">
                Panel del Administrador
              </span>
            </span>
          </a>
          <div className="flex shrink-0 items-center gap-2">
            <button
              aria-label={
                theme === "dark" ? "Activar tema claro" : "Activar tema oscuro"
              }
              aria-pressed={theme === "dark"}
              className="grid h-11 w-11 place-items-center rounded-full border border-slate-300 bg-white text-xl font-bold dark:border-slate-700 dark:bg-slate-900"
              onClick={toggleTheme}
              type="button"
            >
              <span aria-hidden="true">{theme === "dark" ? "☀" : "◐"}</span>
            </button>
            <button
              className="min-h-11 rounded-xl border border-slate-300 px-3 py-2 text-sm font-bold dark:border-slate-700 sm:px-4"
              onClick={onSignOut}
              type="button"
            >
              Cerrar sesión
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 sm:py-10">
        <header className="mb-7 flex items-center gap-4">
          <img
            alt=""
            className="hidden h-12 w-12 object-contain sm:block"
            src={negocios.personal.logo}
          />
          <div>
            <h1 className="text-2xl font-black tracking-tight sm:text-4xl">
              Sección de Administración Liga MX
            </h1>
            <p className="mt-1 text-sm font-semibold text-slate-600 dark:text-slate-300 sm:text-base">
              Los Peques y El Nuevo Milenio
            </p>
          </div>
        </header>
        <AdminPanel accessToken={accessToken} />
        {cleanupError && (
          <p
            className="mt-4 rounded-xl bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-700 dark:bg-rose-950/50 dark:text-rose-200"
            role="alert"
          >
            {cleanupError}
          </p>
        )}
      </main>
    </div>
  );
}

function BusinessPinCard({
  business,
  pin,
  isLoading,
  error,
  onPinChange,
  onSubmit,
}: {
  business: (typeof businessOptions)[number];
  pin: string;
  isLoading: boolean;
  error?: string;
  onPinChange: (value: string) => void;
  onSubmit: (pin: string) => void;
}) {
  return (
    <form
      className="flex flex-col items-center gap-5 rounded-3xl border border-slate-200 bg-white p-6 shadow-card dark:border-slate-800 dark:bg-slate-900 sm:flex-row sm:items-start sm:p-7"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit(pin);
      }}
    >
      <img
        alt={`Logo ${business.label}`}
        className="h-24 w-24 shrink-0 rounded-2xl bg-white object-contain p-2 sm:h-28 sm:w-28"
        src={business.logo}
      />
      <div className="w-full min-w-0">
        <h3 className="text-center text-xl font-black sm:text-left sm:text-2xl">
          {business.label}
        </h3>
        <label className="mt-4 block">
          <span className="mb-2 block text-sm font-bold">
            PIN numérico de 4 dígitos
          </span>
          <input
            autoComplete="current-password"
            className="min-h-12 w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-center font-mono text-xl tracking-[0.5em] dark:border-slate-700 dark:bg-slate-950"
            inputMode="numeric"
            maxLength={4}
            onChange={(event) =>
              onPinChange(event.target.value.replace(/\D/g, "").slice(0, 4))
            }
            pattern="[0-9]{4}"
            required
            type="password"
            value={pin}
          />
        </label>
        {error && (
          <p
            className="mt-3 rounded-xl bg-rose-50 px-3 py-2 text-sm font-semibold text-rose-700 dark:bg-rose-950/50 dark:text-rose-200"
            role="alert"
          >
            {error}
          </p>
        )}
        <button
          className="mt-4 min-h-12 w-full rounded-xl bg-accent px-5 py-3 font-extrabold text-on-accent shadow-sm disabled:cursor-wait disabled:opacity-60"
          disabled={isLoading || pin.length !== 4}
          type="submit"
        >
          {isLoading ? "Validando…" : "Ingresar"}
        </button>
      </div>
    </form>
  );
}

function EncargadoDashboard({
  accessToken,
  business,
  cleanupError,
  onSignOut,
}: {
  accessToken: string;
  business: (typeof businessOptions)[number];
  cleanupError: string | null;
  onSignOut: () => void;
}) {
  return (
    <div className="min-h-screen bg-canvas text-ink dark:text-slate-100">
      <AppHeader
        businessLogo={business.logo}
        businessName={business.label}
        businessSlug={business.slug}
        homeHref="/personal"
        showConnectivity
      />
      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-10">
        <header className="mb-7 flex flex-wrap items-center justify-between gap-4">
          <h1 className="text-2xl font-black tracking-tight sm:text-4xl">
            Sección de verificación de códigos ({business.label})
          </h1>
          <button
            className="min-h-11 rounded-xl border border-slate-300 px-4 py-2 text-sm font-bold hover:bg-white dark:border-slate-700 dark:hover:bg-slate-900"
            onClick={onSignOut}
            type="button"
          >
            Cerrar sesión
          </button>
        </header>
        <EncargadoPanel
          accessToken={accessToken}
          businessSlug={business.slug}
        />
        {cleanupError && (
          <p
            className="mt-4 rounded-xl bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-700 dark:bg-rose-950/50 dark:text-rose-200"
            role="alert"
          >
            {cleanupError}
          </p>
        )}
      </main>
    </div>
  );
}

function AdminPanel({ accessToken }: { accessToken: string }) {
  const queryClient = useQueryClient();
  const [section, setSection] = useState<"automatic" | "manual">("automatic");
  const [automaticView, setAutomaticView] = useState<"fixtures" | "results">(
    "fixtures",
  );
  const [manualView, setManualView] = useState<"fixtures" | "results">(
    "fixtures",
  );
  const [availabilityTarget, setAvailabilityTarget] = useState<{
    business: AdminBusiness;
    enabled: boolean;
  } | null>(null);
  const [suspendTarget, setSuspendTarget] = useState<AdminMatch | null>(null);
  const [sendTarget, setSendTarget] = useState<AdminMatch | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<AdminMatch | null>(null);
  const [toggleTarget, setToggleTarget] = useState<MatchToggleChange[] | null>(
    null,
  );
  const [matchSelection, setMatchSelection] = useState<Record<string, boolean>>(
    {},
  );
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [pushTestResult, setPushTestResult] = useState<PushTestResult | null>(null);
  const [home, setHome] = useState("");
  const [away, setAway] = useState("");
  const [homePosition, setHomePosition] = useState("");
  const [awayPosition, setAwayPosition] = useState("");
  const [kickoff, setKickoff] = useState("");
  const [startInDispute, setStartInDispute] = useState(false);
  const [manualSeries, setManualSeries] = useState<"IDA" | "VUELTA">("IDA");
  const [tournamentName, setTournamentName] = useState("");
  const [selectedTournamentId, setSelectedTournamentId] = useState("");
  const [selectedTournamentRound, setSelectedTournamentRound] = useState<LiguillaTipoFase>("CUARTOS_FINAL");
  const [summaryTournamentId, setSummaryTournamentId] = useState("");
  const [deleteTournamentTarget, setDeleteTournamentTarget] = useState<LiguillaTournament | null>(null);
  const [confirmActiveDeletion, setConfirmActiveDeletion] = useState(false);
  const [controlledConflict, setControlledConflict] = useState<ControlledConflict | null>(null);
  const [cleanupOpen, setCleanupOpen] = useState(false);
  const [purgeServer, setPurgeServer] = useState(false);
  const tournaments = useQuery({
    queryKey: ["admin-liguilla-tournaments", accessToken],
    queryFn: () => api.getLiguillaTournaments(accessToken),
  });
  const liguillaTournaments = useMemo(
    () => (tournaments.data ?? []).filter(
      (tournament) => !["cuartos de final", "semifinal", "final"].includes(tournament.nombre.trim().toLocaleLowerCase("es-MX")),
    ),
    [tournaments.data],
  );
  const selectedTournament = liguillaTournaments.find(
    (tournament) => tournament.torneo_id === selectedTournamentId,
  );
  const selectedRoundPhase = selectedTournament?.fases.find(
    (phase) => phase.tipo_fase === selectedTournamentRound,
  ) ?? null;
  const tournamentSummary = useQuery({
    queryKey: ["admin-liguilla-summary", accessToken, summaryTournamentId],
    queryFn: () => api.getLiguillaTournamentSummary(accessToken, summaryTournamentId),
    enabled: Boolean(summaryTournamentId),
  });
  const businesses = useQuery({
    queryKey: ["admin-businesses", accessToken],
    queryFn: () => api.getAdminBusinesses(accessToken),
  });
  const matches = useQuery({
    queryKey: ["admin-matches", accessToken, selectedTournamentId, selectedTournamentRound],
    queryFn: () => api.getAdminMatches(accessToken, selectedTournamentId, selectedTournamentRound),
    enabled: Boolean(selectedTournamentId),
  });
  const activePhase = useQuery({
    queryKey: ["admin-active-phase", accessToken],
    queryFn: () => api.getActiveLiguillaPhase(accessToken),
  });
  const apiSyncStatus = useQuery({
    queryKey: ["admin-api-sync-status", accessToken],
    queryFn: () => api.getApiSyncStatus(accessToken),
    refetchInterval: 60_000,
  });
  const controlledStatus = useQuery({
    queryKey: ["admin-controlled-status", accessToken],
    queryFn: () => api.getControlledModeStatus(accessToken),
  });
  /** Tras cambiar de Liguilla o de ronda, vuelve a elegir la Liguilla activa. */
  const refreshAfterRoundChange = async () => {
    setSelectedTournamentId("");
    await Promise.all([
      refreshTournaments(),
      refresh(),
      queryClient.invalidateQueries({ queryKey: ["admin-active-phase", accessToken] }),
      queryClient.invalidateQueries({ queryKey: ["admin-controlled-status", accessToken] }),
    ]);
  };
  const refreshTournaments = () => queryClient.invalidateQueries({ queryKey: ["admin-liguilla-tournaments", accessToken] });
  const createTournament = useMutation({
    mutationFn: () => api.createLiguillaTournament(accessToken, tournamentName.trim()),
    onSuccess: async (tournament) => {
      setTournamentName("");
      setActionMessage("Liguilla guardada con sus tres rondas.");
      setSelectedTournamentRound("CUARTOS_FINAL");
      await refreshTournaments();
      setSelectedTournamentId(tournament.torneo_id);
    },
  });
  const activateTournamentRound = useMutation({
    mutationFn: () => api.activateTournamentRound(accessToken, selectedTournamentId, selectedTournamentRound),
    onSuccess: async () => {
      setActionMessage(`Ronda ${roundDisplay(selectedTournamentRound)} activada.`);
      await Promise.all([refreshTournaments(), refresh(), queryClient.invalidateQueries({ queryKey: ["admin-active-phase", accessToken] })]);
    },
  });
  const deleteTournament = useMutation({
    mutationFn: ({ tournamentId, includeActive }: { tournamentId: string; includeActive: boolean }) =>
      api.deleteLiguillaTournament(accessToken, tournamentId, includeActive),
    onSuccess: async (result) => {
      setDeleteTournamentTarget(null);
      setConfirmActiveDeletion(false);
      setSummaryTournamentId("");
      setActionMessage(
        `Liguilla «${result.torneo}» eliminada: ${result.fases_eliminadas} ronda(s), ${result.partidos_eliminados} partido(s), ${result.pronosticos_eliminados ?? 0} pronóstico(s) y ${result.codigos_eliminados ?? 0} código(s).${result.era_activa ? " No queda ninguna Liguilla activa: crea o activa otra." : ""}`,
      );
      await refreshAfterRoundChange();
    },
  });
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: ["admin-matches", accessToken] });
  const refreshBusinesses = () =>
    queryClient.invalidateQueries({
      queryKey: ["admin-businesses", accessToken],
    });
  const syncApi = useMutation({
    mutationFn: ({ modoPrueba, estrategia = null }: { modoPrueba: boolean; estrategia?: ControlledStrategy | null }) =>
      api.syncApiMatches(accessToken, modoPrueba, estrategia),
    onSuccess: async (result) => {
      if (result.estado === "REQUIERE_CONFIRMACION") {
        // El modo controlado nunca mezcla partidos: el administrador decide.
        setControlledConflict(result.conflicto ?? null);
        setActionMessage(null);
        return;
      }
      setControlledConflict(null);
      queryClient.setQueryData<ApiSyncStatus>(["admin-api-sync-status", accessToken], result);
      const summary = `${result.importados} importado(s), ${result.actualizados} actualizado(s)`;
      setActionMessage(
        result.estado === "EXITO_PRUEBA"
          ? `Prueba controlada correcta: ${summary}.${result.detalle ? ` ${result.detalle}` : ""}`
          : result.estado === "EXITO"
            ? `Sincronización completada: ${summary}.`
            : result.detalle ?? `Sincronización: ${result.estado}.`,
      );
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["admin-api-sync-status", accessToken] }),
        result.modo_prueba ? refreshAfterRoundChange() : refresh(),
      ]);
    },
  });
  const advanceControlled = useMutation({
    mutationFn: () => api.advanceControlledMode(accessToken),
    onSuccess: async (result) => {
      queryClient.setQueryData<ApiSyncStatus>(["admin-api-sync-status", accessToken], result);
      setActionMessage(`Modo controlado: ${result.importados} partido(s) generado(s). ${result.detalle ?? ""}`.trim());
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["admin-api-sync-status", accessToken] }),
        refreshAfterRoundChange(),
      ]);
    },
  });
  const cleanup = useMutation({
    mutationFn: async (withServerPurge: boolean) => {
      const purged = withServerPurge ? await api.purgeTestData(accessToken) : null;
      const local = await clearBrowserCaches();
      await queryClient.resetQueries();
      return { purged, local };
    },
    onSuccess: ({ purged, local }) => {
      setCleanupOpen(false);
      setPurgeServer(false);
      setSelectedTournamentId("");
      setActionMessage(
        `Caché local vaciada (consultas, IndexedDB y ${local.swCaches} caché(s) del Service Worker).` +
          (purged
            ? ` Datos de prueba purgados: ${purged.liguillas_eliminadas} Liguilla(s), ${purged.partidos_eliminados} partido(s), ${purged.pronosticos_eliminados} pronóstico(s) y ${purged.codigos_eliminados} código(s)/canje(s).`
            : ""),
      );
    },
  });
  const testPush = useMutation({
    mutationFn: () => api.sendTestPush(accessToken),
    onSuccess: (result) => setPushTestResult(result),
  });
  const availability = useMutation({
    mutationFn: ({
      slug,
      enabled,
    }: {
      slug: string;
      enabled: boolean;
    }) => api.setBusinessAvailability(accessToken, slug, enabled),
    onSuccess: async () => {
      setAvailabilityTarget(null);
      setActionMessage("Disponibilidad del establecimiento actualizada.");
      await refreshBusinesses();
    },
  });
  const toggle = useMutation({
    mutationFn: async (changes: MatchToggleChange[]) => {
      const results = await Promise.allSettled(
        changes.map(({ match, enabled }) =>
          api.toggleAdminMatch(accessToken, match.partido_id, enabled, selectedTournamentId, selectedTournamentRound),
        ),
      );
      await refresh();
      const failures = results.filter(
        (result): result is PromiseRejectedResult =>
          result.status === "rejected",
      );
      if (failures.length > 0) {
        const messages = Array.from(
          new Set(failures.map((failure) => getErrorMessage(failure.reason))),
        );
        throw new Error(
          `No se guardaron ${failures.length} de ${changes.length} cambios. ${messages.join(" ")}`,
        );
      }
      return changes.length;
    },
    onSuccess: async (count) => {
      setToggleTarget(null);
      setActionMessage(
        `Se actualizaron ${count} partido(s) de la promoción.`,
      );
      await refresh();
    },
  });
  const saveResult = useMutation({
    mutationFn: ({
      matchId,
      result,
    }: {
      matchId: string;
      result: CapturedResult;
    }) =>
      api.updateAdminResult(accessToken, matchId, selectedTournamentId, selectedTournamentRound, {
        estado: "FINALIZADO_RETENIDO",
        goles_local_final: result.local,
        goles_visitante_final: result.visitor,
        goles_local_tiempo_extra: result.extraTime?.[0] ?? null,
        goles_visitante_tiempo_extra: result.extraTime?.[1] ?? null,
        penales_local: result.penalties?.[0] ?? null,
        penales_visitante: result.penalties?.[1] ?? null,
      }),
    onSuccess: async () => {
      setActionMessage("Marcador guardado y acertantes reevaluados.");
      await Promise.all([
        refresh(),
        queryClient.invalidateQueries({ queryKey: ["admin-controlled-status", accessToken] }),
      ]);
    },
  });
  const suspend = useMutation({
    mutationFn: (matchId: string) =>
      api.updateAdminResult(accessToken, matchId, selectedTournamentId, selectedTournamentRound, { estado: "SUSPENDIDO" }),
    onSuccess: async () => {
      setSuspendTarget(null);
      setActionMessage("Partido marcado como suspendido.");
      await refresh();
    },
  });
  const send = useMutation({
    mutationFn: (matchId: string) =>
      api.sendRewardCodes(accessToken, matchId, selectedTournamentId, selectedTournamentRound),
    onSuccess: async (result) => {
      setSendTarget(null);
      setActionMessage(
        `Envío confirmado: ${result.codigos_liberados} código(s) liberado(s) para ambos establecimientos.`,
      );
      await refresh();
    },
  });
  const deleteMatch = useMutation({
    mutationFn: (matchId: string) =>
      api.deleteAdminMatch(accessToken, matchId, selectedTournamentId, selectedTournamentRound),
    onSuccess: async (result) => {
      setDeleteTarget(null);
      setActionMessage(
        result.codigos_preservados > 0
          ? `Partido eliminado. Se conservaron ${result.codigos_preservados} código(s) ya emitido(s).`
          : "Partido y sus códigos retenidos eliminados.",
      );
      await refresh();
    },
  });
  const updateMatch = useMutation({
    mutationFn: ({ matchId, update }: { matchId: string; update: { equipo_local_slug: string; equipo_visitante_slug: string; posicion_local: number | null; posicion_visitante: number | null; juego_serie: "IDA" | "VUELTA"; fecha_hora_inicio: string } }) => api.updateAdminMatch(accessToken, matchId, selectedTournamentId, selectedTournamentRound, update),
    onSuccess: async () => {
      setActionMessage("Partido modificado.");
      await refresh();
    },
  });
  const createManual = useMutation({
    mutationFn: () =>
      api.createManualMatch(accessToken, {
        fase_id: selectedRoundPhase?.fase_id,
        equipo_local_slug: home.trim(),
        equipo_visitante_slug: away.trim(),
        posicion_local: Number(homePosition),
        posicion_visitante: Number(awayPosition),
        fecha_hora_inicio: kickoff,
        juego_serie: manualSeries,
        habilitado_promocion: startInDispute,
      }),
    onSuccess: async () => {
      setHome("");
      setAway("");
      setHomePosition("");
      setAwayPosition("");
      setKickoff("");
      setStartInDispute(false);
      setManualSeries("IDA");
      setSection("manual");
      setManualView("fixtures");
      setActionMessage("Partido manual registrado.");
      await refresh();
    },
  });
  const error =
    matches.error ??
    businesses.error ??
    activePhase.error ??
    availability.error ??
    toggle.error ??
    saveResult.error ??
    suspend.error ??
    send.error ??
    createManual.error ??
    syncApi.error ??
    testPush.error ??
    apiSyncStatus.error ??
    tournaments.error ?? tournamentSummary.error ?? createTournament.error ??
    activateTournamentRound.error ?? deleteTournament.error ?? updateMatch.error ??
    advanceControlled.error ?? cleanup.error;
  const mutationError = deleteMatch.error ?? error;
  useEffect(() => {
    if (matches.data) {
      setMatchSelection(
        Object.fromEntries(
          matches.data.map((match) => [
            match.partido_id,
            match.habilitado_promocion,
          ]),
        ),
      );
    }
  }, [matches.data]);
  useEffect(() => {
    if (liguillaTournaments.length && (!selectedTournamentId || (tournaments.isSuccess && !liguillaTournaments.some((item) => item.torneo_id === selectedTournamentId)))) {
      const activeTournament = liguillaTournaments.find((item) => item.ronda_activa);
      const initialTournament = activeTournament ?? liguillaTournaments[0];
      setSelectedTournamentId(initialTournament.torneo_id);
      setSelectedTournamentRound(initialTournament.ronda_activa ?? "CUARTOS_FINAL");
    }
  }, [liguillaTournaments, selectedTournamentId, tournaments.isSuccess]);
  const rows = (matches.data ?? []).filter((match) =>
    section === "automatic"
      ? match.origen_datos !== "MANUAL"
      : match.origen_datos === "MANUAL",
  );
  const fixtureRows = rows.filter((match) => !isResultMatch(match));
  const approvedFixtures = fixtureRows.filter((match) => match.habilitado_promocion);
  const upcomingFixtures = fixtureRows.filter((match) => !match.habilitado_promocion);
  const resultRows = rows;
  function getSelected(match: AdminMatch) {
    return matchSelection[match.partido_id] ?? match.habilitado_promocion;
  }

  function getToggleChanges(group: AdminMatch[]) {
    return group
      .filter((match) => getSelected(match) !== match.habilitado_promocion)
      .map((match) => ({
        match,
        enabled: getSelected(match),
      }));
  }

  function renderFixtureGroup(
    title: string,
    entries: AdminMatch[],
    confirmLabel: string,
    emptyMessage: string,
  ) {
    const changes = getToggleChanges(entries);
    return (
      <section
        aria-label={title}
        className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800 sm:p-5"
      >
        <h3 className="mb-4 text-lg font-black">{title}</h3>
        {entries.length === 0 ? (
          <p className="rounded-xl bg-slate-50 p-4 text-sm dark:bg-slate-950">
            {emptyMessage}
          </p>
        ) : (
          <div className="space-y-3">
            {entries.map((match) => (
              <AdminMatchCard
                isPending={toggle.isPending || updateMatch.isPending || deleteMatch.isPending}
                key={match.partido_id}
                match={match}
                mode="fixture"
                onEnable={(enabled) =>
                  setMatchSelection((current) => ({
                    ...current,
                    [match.partido_id]: enabled,
                  }))
                }
                onDelete={() => {
                  deleteMatch.reset();
                  setDeleteTarget(match);
                }}
                onUpdate={(update) => updateMatch.mutate({ matchId: match.partido_id, update })}
                selected={getSelected(match)}
              />
            ))}
            <button
              className="min-h-12 w-full rounded-xl bg-accent px-5 py-3 font-extrabold text-on-accent disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto"
              disabled={changes.length === 0 || toggle.isPending}
              onClick={() => {
                setActionMessage(null);
                setToggleTarget(changes);
              }}
              type="button"
            >
              {toggle.isPending ? "Guardando…" : confirmLabel}
            </button>
          </div>
        )}
      </section>
    );
  }

  return (
    <section className="space-y-7" aria-label="Administración de Liguilla">
      <AvailabilityCards
        businesses={businesses.data ?? []}
        isLoading={businesses.isPending}
        isPending={availability.isPending}
        onChange={(business, enabled) => {
          availability.reset();
          setAvailabilityTarget({ business, enabled });
        }}
      />

      <section className="space-y-6">
        <nav
          aria-label="Secciones de administración"
          className="grid gap-3 sm:grid-cols-2"
        >
          <button
            aria-pressed={section === "automatic"}
            className={`min-h-14 rounded-xl px-4 py-3 text-sm font-extrabold sm:text-base ${
              section === "automatic"
                ? "bg-accent text-on-accent"
                : "border border-slate-300 bg-white dark:border-slate-700 dark:bg-slate-900"
            }`}
            onClick={() => setSection("automatic")}
            type="button"
          >
            Gestión Automática y Envío de Códigos
          </button>
          <button
            aria-pressed={section === "manual"}
            className={`min-h-14 rounded-xl px-4 py-3 text-sm font-extrabold sm:text-base ${
              section === "manual"
                ? "bg-accent text-on-accent"
                : "border border-slate-300 bg-white dark:border-slate-700 dark:bg-slate-900"
            }`}
            onClick={() => setSection("manual")}
            type="button"
          >
            Gestión Manual y Envío de Códigos (Respaldo)
          </button>
        </nav>

        <div className="space-y-6 rounded-3xl border border-slate-200 bg-white p-4 shadow-card dark:border-slate-800 dark:bg-slate-900 sm:p-6">
          <h2 className="text-center text-xl font-black sm:text-2xl">
            {section === "automatic"
              ? "Gestión automática y envío de códigos"
              : "Gestión manual de marcador y envío de códigos"}
          </h2>

          {section === "automatic" && (
            <div className="grid gap-4 xl:grid-cols-2">
              <ApiSyncCard
                controlled={controlledStatus.data}
                error={syncApi.error ?? apiSyncStatus.error ?? advanceControlled.error}
                isAdvancing={advanceControlled.isPending}
                isLoading={apiSyncStatus.isPending}
                isSyncing={syncApi.isPending || advanceControlled.isPending}
                onAdvance={() => {
                  setActionMessage(null);
                  advanceControlled.mutate();
                }}
                onSync={() => syncApi.mutate({ modoPrueba: false })}
                onTest={() => syncApi.mutate({ modoPrueba: true })}
                status={apiSyncStatus.data}
                testMode={syncApi.variables?.modoPrueba === true && syncApi.isPending}
              />
              <PushTestCard
                error={testPush.error}
                isPending={testPush.isPending}
                onTest={() => {
                  testPush.reset();
                  setPushTestResult(null);
                  testPush.mutate();
                }}
                result={pushTestResult}
              />
            </div>
          )}

          <section aria-label="Historial de Liguillas" className="space-y-5 rounded-2xl border border-slate-200 p-4 dark:border-slate-800 sm:p-5">
            <div>
              <h3 className="text-lg font-black">Historial de Liguillas</h3>
              {tournaments.isPending ? <p className="mt-2 text-sm text-slate-500">Cargando Liguillas…</p> : liguillaTournaments.length ? (
                <div className="mt-3 space-y-3">
                  {liguillaTournaments.map((tournament) => {
                    const active = tournament.ronda_activa !== null;
                    return <article className="flex flex-col gap-3 rounded-xl bg-slate-50 p-3 dark:bg-slate-950 sm:flex-row sm:items-center sm:justify-between" key={tournament.torneo_id}>
                      <div><h4 className="font-extrabold">{tournament.nombre}</h4><p className="text-xs text-slate-500">{tournament.fases.length} rondas · {tournament.fases.reduce((sum, phase) => sum + phase.cantidad_partidos, 0)} partidos{active ? ` · Ronda activa: ${roundDisplay(tournament.ronda_activa!)}` : ""}</p>
                        {summaryTournamentId === tournament.torneo_id && tournamentSummary.data && (tournamentSummary.data.rondas.every((round) => round.cantidad_partidos === 0) ? <p className="mt-2 text-sm">No se encontró un resumen de esta liguilla {tournament.nombre}</p> : <ul className="mt-2 space-y-1 text-xs"><li className="font-bold">Resumen por ronda</li>{tournamentSummary.data.rondas.map((round) => <li key={round.fase_id}>{round.nombre}: {round.cantidad_partidos} partidos, {round.pronosticos} pronósticos y {round.recompensas} recompensas</li>)}</ul>)}
                        {summaryTournamentId === tournament.torneo_id && tournamentSummary.isError && <p className="mt-2 text-sm text-rose-700">No se encontró un resumen de esta liguilla {tournament.nombre}</p>}
                      </div>
                      <div className="flex shrink-0 flex-wrap gap-2">
                        <button className="min-h-10 rounded-lg border px-3 py-2 text-sm font-bold" onClick={() => { setSummaryTournamentId(tournament.torneo_id); void queryClient.fetchQuery({ queryKey: ["admin-liguilla-summary", accessToken, tournament.torneo_id], queryFn: () => api.getLiguillaTournamentSummary(accessToken, tournament.torneo_id) }).catch(() => undefined); }} type="button">Consultar</button>
                        <button className={`min-h-10 rounded-lg border px-3 py-2 text-sm font-bold disabled:opacity-50 ${active ? "border-rose-700 bg-rose-700 text-white" : "border-rose-300 text-rose-700 dark:border-rose-900 dark:text-rose-200"}`} disabled={deleteTournament.isPending} onClick={() => {
                          deleteTournament.reset();
                          setConfirmActiveDeletion(false);
                          setDeleteTournamentTarget(tournament);
                          setSummaryTournamentId(tournament.torneo_id);
                        }} type="button">{active ? "Eliminar Liguilla activa" : "Eliminar esta liguilla"}</button>
                      </div>
                    </article>;
                  })}
                </div>
              ) : <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">No hay Liguillas registradas.</p>}
            </div>
            <form className="grid gap-3 rounded-xl bg-slate-50 p-4 dark:bg-slate-950 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end" onSubmit={(event) => { event.preventDefault(); createTournament.mutate(); }}>
              <label className="text-sm font-bold">Agregar una nueva Liguilla
                <input className="mt-1 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900" maxLength={80} onChange={(event) => setTournamentName(event.target.value)} placeholder="Nombre de Liguilla" required value={tournamentName} />
              </label>
              <button className="min-h-11 rounded-xl bg-accent px-5 py-2.5 font-bold text-on-accent disabled:opacity-50" disabled={!tournamentName.trim() || createTournament.isPending} type="submit">{createTournament.isPending ? "Guardando…" : "Guardar Liguilla"}</button>
            </form>
            <div className="grid gap-3 rounded-xl bg-slate-50 p-4 dark:bg-slate-950 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-end">
              <label className="text-sm font-bold">Seleccionar Liguilla para modificar sus rondas
                <select className="mt-1 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900" disabled={liguillaTournaments.length === 0} onChange={(event) => {
                  const tournament = liguillaTournaments.find((item) => item.torneo_id === event.target.value);
                  setSelectedTournamentId(event.target.value);
                  setSelectedTournamentRound(tournament?.ronda_activa ?? "CUARTOS_FINAL");
                }} value={selectedTournamentId}>{liguillaTournaments.map((item) => <option key={item.torneo_id} value={item.torneo_id}>{item.nombre}</option>)}</select>
              </label>
              <label className="text-sm font-bold">Elegir ronda
                <select className="mt-1 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900" onChange={(event) => setSelectedTournamentRound(event.target.value as LiguillaTipoFase)} value={selectedTournamentRound}><option value="CUARTOS_FINAL">Cuartos de Final</option><option value="SEMIFINAL">Semifinal</option><option value="FINAL">Final</option></select>
              </label>
              <button className="min-h-11 rounded-xl bg-accent px-4 py-2.5 font-bold text-on-accent disabled:opacity-50" disabled={!selectedTournamentId || activateTournamentRound.isPending} onClick={() => activateTournamentRound.mutate()} type="button">{activateTournamentRound.isPending ? "Activando…" : `Activar ${roundDisplay(selectedTournamentRound)}`}</button>
              <p className="text-sm font-black sm:col-span-3">Liguilla Elegida: {selectedTournament?.nombre ?? "—"} · Ronda: {roundDisplay(selectedTournamentRound)}{activePhase.data ? ` · Activa: ${activePhase.data.nombre}` : ""}</p>
            </div>
          </section>

          <section aria-label="Limpieza de pruebas" className="flex flex-col gap-3 rounded-2xl border border-dashed border-slate-300 p-4 dark:border-slate-700 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h3 className="font-black">Limpiar datos de prueba y caché local</h3>
              <p className="text-sm text-slate-600 dark:text-slate-300">Vacía la caché del panel y, si lo confirmas, purga las Liguillas y partidos de prueba para iniciar un flujo limpio.</p>
            </div>
            <button className="min-h-11 shrink-0 rounded-xl border border-rose-300 px-4 py-2.5 text-sm font-bold text-rose-700 dark:border-rose-900 dark:text-rose-200" onClick={() => { cleanup.reset(); setPurgeServer(false); setCleanupOpen(true); }} type="button">Limpiar datos de prueba y caché local</button>
          </section>

          <AdminMatchTabs
            value={section === "automatic" ? automaticView : manualView}
            onChange={(view) =>
              section === "automatic"
                ? setAutomaticView(view)
                : setManualView(view)
            }
          />

          {matches.isPending && (Boolean(selectedTournamentId) || tournaments.isPending) ? (
            <p className="py-5 text-center text-sm text-slate-500" role="status">
              Cargando partidos…
            </p>
          ) : section === "automatic" && automaticView === "fixtures" ? (
            <div className="space-y-6">
              {renderFixtureGroup(
                "Partidos a disputar",
                approvedFixtures,
                "Confirmar partidos a disputar",
                "No hay partidos automáticos habilitados para la promoción.",
              )}
              {renderFixtureGroup(
                "Próximos partidos",
                upcomingFixtures,
                "Confirmar partidos próximos",
                "No hay próximos partidos automáticos.",
              )}
            </div>
          ) : section === "manual" && manualView === "fixtures" ? (
            <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(20rem,0.9fr)]">
              <div className="space-y-6">
                {renderFixtureGroup(
                  "Partidos a disputar",
                  approvedFixtures,
                  "Confirmar partidos a disputar",
                  "No hay partidos manuales habilitados para la promoción.",
                )}
                {renderFixtureGroup(
                  "Próximos partidos",
                  upcomingFixtures,
                  "Confirmar partidos próximos",
                  "No hay próximos partidos manuales.",
                )}
              </div>
              <ManualMatchForm
                activePhase={selectedRoundPhase}
                away={away}
                awayPosition={awayPosition}
                clubs={clubs}
                isLoading={createManual.isPending || tournaments.isPending}
                onAwayChange={setAway}
                onAwayPositionChange={setAwayPosition}
                onHomeChange={setHome}
                onHomePositionChange={setHomePosition}
                onKickoffChange={setKickoff}
                onSubmit={() => {
                  setActionMessage(null);
                  createManual.mutate();
                }}
                startInDispute={startInDispute}
                onStartInDisputeChange={setStartInDispute}
                home={home}
                homePosition={homePosition}
                kickoff={kickoff}
                gameSeries={manualSeries}
                onGameSeriesChange={setManualSeries}
              />
            </div>
          ) : (
            <div
              className={
                section === "manual"
                  ? "grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(20rem,0.9fr)]"
                  : "space-y-4"
              }
            >
              <section
                aria-label="Resultados de los enfrentamientos"
                className="space-y-4"
              >
                <h3 className="text-center text-lg font-black">
                  Resultados de los enfrentamientos
                </h3>
                {resultRows.length === 0 ? (
                  <p className="rounded-xl bg-slate-50 p-4 text-sm dark:bg-slate-950">
                    No hay resultados finales pendientes de revisión.
                  </p>
                ) : (
                  resultRows.map((match) => (
                    <AdminMatchCard
                      isPending={
                        saveResult.isPending ||
                        suspend.isPending ||
                        send.isPending ||
                        deleteMatch.isPending
                      }
                      key={match.partido_id}
                      match={match}
                      mode="result"
                      firstLeg={findFirstLeg(matches.data ?? [], match)}
                      onSaveResult={(result) => {
                        setActionMessage(null);
                        saveResult.mutate({
                          matchId: match.partido_id,
                          result,
                        });
                      }}
                      onSend={() => {
                        send.reset();
                        setSendTarget(match);
                      }}
                      onDelete={() => {
                        deleteMatch.reset();
                        setDeleteTarget(match);
                      }}
                      onSuspend={() => {
                        suspend.reset();
                        setSuspendTarget(match);
                      }}
                    />
                  ))
                )}
              </section>
              {section === "manual" && (
                <ManualMatchForm
                activePhase={selectedRoundPhase}
                  away={away}
                  awayPosition={awayPosition}
                  clubs={clubs}
                  isLoading={createManual.isPending || tournaments.isPending}
                  onAwayChange={setAway}
                  onAwayPositionChange={setAwayPosition}
                  onHomeChange={setHome}
                  onHomePositionChange={setHomePosition}
                  onKickoffChange={setKickoff}
                  onSubmit={() => {
                    setActionMessage(null);
                    createManual.mutate();
                  }}
                  startInDispute={startInDispute}
                  onStartInDisputeChange={setStartInDispute}
                  home={home}
                  homePosition={homePosition}
                  kickoff={kickoff}
                  gameSeries={manualSeries}
                  onGameSeriesChange={setManualSeries}
                />
              )}
            </div>
          )}

          {actionMessage && (
            <p
              className="rounded-xl bg-emerald-50 px-4 py-3 text-sm font-semibold text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200"
              role="status"
            >
              {actionMessage}
            </p>
          )}
          {mutationError && (
            <p
              className="rounded-xl bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-700 dark:bg-rose-950/50 dark:text-rose-200"
              role="alert"
            >
              {getErrorMessage(mutationError)}
            </p>
          )}
        </div>
      </section>

      {availabilityTarget && (
        <Modal
          actions={
            <>
              <button
                className="min-h-11 rounded-xl border border-slate-300 px-5 py-2 font-bold dark:border-slate-700"
                disabled={availability.isPending}
                onClick={() => setAvailabilityTarget(null)}
                type="button"
              >
                No
              </button>
              <button
                className="min-h-11 rounded-xl bg-accent px-5 py-2 font-extrabold text-on-accent disabled:opacity-50"
                disabled={availability.isPending}
                onClick={() => {
                  setActionMessage(null);
                  availability.mutate({
                    slug: availabilityTarget.business.negocio_slug,
                    enabled: availabilityTarget.enabled,
                  });
                }}
                type="button"
              >
                {availability.isPending
                  ? "Guardando…"
                  : `Sí, ${availabilityTarget.enabled ? "habilitar" : "deshabilitar"}`}
              </button>
            </>
          }
          labelledBy="availability-confirmation-title"
          onClose={() => {
            if (!availability.isPending) {
              setAvailabilityTarget(null);
            }
          }}
          title="Estado de establecimiento"
        >
          <p>
            ¿Quieres {availabilityTarget.enabled ? "habilitar" : "deshabilitar"}{" "}
            el establecimiento “{availabilityTarget.business.nombre}”?
          </p>
          {availability.isError && (
            <p className="mt-3 font-semibold text-rose-700 dark:text-rose-300" role="alert">
              {getErrorMessage(availability.error)}
            </p>
          )}
        </Modal>
      )}

      {toggleTarget && (
        <Modal
          actions={
            <>
              <button
                className="min-h-11 rounded-xl border border-slate-300 px-5 py-2 font-bold dark:border-slate-700"
                disabled={toggle.isPending}
                onClick={() => setToggleTarget(null)}
                type="button"
              >
                Cancelar
              </button>
              <button
                className="min-h-11 rounded-xl bg-accent px-5 py-2 font-extrabold text-on-accent disabled:opacity-50"
                disabled={toggle.isPending}
                onClick={() => {
                  setActionMessage(null);
                  toggle.mutate(toggleTarget);
                }}
                type="button"
              >
                {toggle.isPending ? "Guardando…" : "Confirmar partidos"}
              </button>
            </>
          }
          labelledBy="match-toggle-confirmation-title"
          onClose={() => {
            if (!toggle.isPending) {
              setToggleTarget(null);
            }
          }}
          title="Confirmar partidos de Liguilla"
        >
          <p>
            Se actualizará la participación en la promoción de estos partidos:
          </p>
          <ul className="mt-3 list-disc space-y-1 pl-5">
            {toggleTarget.map(({ match, enabled }) => (
              <li key={match.partido_id}>
                {getClubName(match.equipo_local_slug)} vs{" "}
                {getClubName(match.equipo_visitante_slug)} —{" "}
                {enabled ? "habilitado" : "deshabilitado"}
              </li>
            ))}
          </ul>
          {toggle.isError && (
            <p className="mt-3 font-semibold text-rose-700 dark:text-rose-300" role="alert">
              {getErrorMessage(toggle.error)}
            </p>
          )}
        </Modal>
      )}

      {suspendTarget && (
        <Modal
          actions={
            <>
              <button
                className="min-h-11 rounded-xl border border-slate-300 px-5 py-2 font-bold dark:border-slate-700"
                disabled={suspend.isPending}
                onClick={() => setSuspendTarget(null)}
                type="button"
              >
                Cancelar
              </button>
              <button
                className="min-h-11 rounded-xl bg-rose-700 px-5 py-2 font-extrabold text-white disabled:opacity-50"
                disabled={suspend.isPending}
                onClick={() => {
                  setActionMessage(null);
                  suspend.mutate(suspendTarget.partido_id);
                }}
                type="button"
              >
                {suspend.isPending ? "Guardando…" : "Confirmar suspensión"}
              </button>
            </>
          }
          labelledBy="suspend-confirmation-title"
          onClose={() => {
            if (!suspend.isPending) {
              setSuspendTarget(null);
            }
          }}
          title="Marcar partido suspendido"
        >
          <p>
            ¿Confirmas que se suspendió{" "}
            <strong>
              {getClubName(suspendTarget.equipo_local_slug)} vs{" "}
              {getClubName(suspendTarget.equipo_visitante_slug)}
            </strong>
            ? No se generarán códigos para este encuentro.
          </p>
          {suspend.isError && (
            <p className="mt-3 font-semibold text-rose-700 dark:text-rose-300" role="alert">
              {getErrorMessage(suspend.error)}
            </p>
          )}
        </Modal>
      )}

      {sendTarget && (
        <Modal
          actions={
            <>
              <button
                className="min-h-11 rounded-xl border border-slate-300 px-5 py-2 font-bold dark:border-slate-700"
                disabled={send.isPending}
                onClick={() => {
                  setSendTarget(null);
                  send.reset();
                }}
                type="button"
              >
                Cancelar
              </button>
              <button
                className="min-h-11 rounded-xl bg-accent px-5 py-2 font-extrabold text-on-accent disabled:opacity-50"
                disabled={send.isPending}
                onClick={() => {
                  setActionMessage(null);
                  send.mutate(sendTarget.partido_id);
                }}
                type="button"
              >
                {send.isPending ? "Enviando…" : "Enviar códigos"}
              </button>
            </>
          }
          labelledBy="send-codes-title"
          onClose={() => {
            if (!send.isPending) {
              setSendTarget(null);
            }
          }}
          title="Confirmar envío único"
        >
          <p>
            Se liberarán una sola vez los códigos retenidos de{" "}
            <strong>
              {getClubName(sendTarget.equipo_local_slug)} vs{" "}
              {getClubName(sendTarget.equipo_visitante_slug)}
            </strong>
            . El resultado quedará inmutable y comenzará la vigencia de 7 días.
          </p>
          {Object.values(sendTarget.acertantes_por_negocio).reduce((total, count) => total + count, 0) === 0 && (
            <p className="mt-3 rounded-xl bg-amber-50 p-3 text-sm font-bold text-amber-950 dark:bg-amber-950/50 dark:text-amber-100">Hay 0 acertantes. Al confirmar, el partido se cerrará sin liberar códigos.</p>
          )}
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {businessOptions.map((business) => (
              <div
                className="flex items-center gap-3 rounded-xl bg-slate-50 p-3 dark:bg-slate-950"
                key={business.slug}
              >
                <img
                  alt={`Logo ${business.label}`}
                  className="h-12 w-12 rounded-lg bg-white object-contain p-1"
                  src={business.logo}
                />
                <p className="text-sm">
                  <strong className="block">{business.label}</strong>
                  {sendTarget.codigos_retenidos_por_negocio[business.slug] ?? 0}{" "}
                  códigos retenidos
                </p>
              </div>
            ))}
          </div>
          {send.isError && (
            <p className="mt-3 font-semibold text-rose-700 dark:text-rose-300" role="alert">
              {getErrorMessage(send.error)}
            </p>
          )}
        </Modal>
      )}

      {deleteTarget && (
        <Modal
          actions={
            <>
              <button
                className="min-h-11 rounded-xl border border-slate-300 px-5 py-2 font-bold dark:border-slate-700"
                disabled={deleteMatch.isPending}
                onClick={() => setDeleteTarget(null)}
                type="button"
              >
                Cancelar
              </button>
              <button
                className="min-h-11 rounded-xl bg-rose-700 px-5 py-2 font-extrabold text-white disabled:opacity-50"
                disabled={deleteMatch.isPending}
                onClick={() => deleteMatch.mutate(deleteTarget.partido_id)}
                type="button"
              >
                {deleteMatch.isPending ? "Eliminando…" : "Eliminar partido"}
              </button>
            </>
          }
          labelledBy="delete-match-title"
          onClose={() => {
            if (!deleteMatch.isPending) {
              setDeleteTarget(null);
            }
          }}
          title={deleteTarget.estado === "PROGRAMADO" ? "Eliminar partido próximo" : "Eliminar partido"}
        >
          <p>
            Se eliminarán el partido y sus pronósticos del listado.{" "}
            {deleteTarget.estado === "CERRADO_ENVIADO"
              ? "Los códigos ya enviados se conservarán y seguirán vigentes."
              : "Los códigos retenidos que aún no se enviaron también se eliminarán."}
          </p>
          {deleteMatch.isError && (
            <p className="mt-3 font-semibold text-rose-700 dark:text-rose-300" role="alert">
              {getErrorMessage(deleteMatch.error)}
            </p>
          )}
        </Modal>
      )}

      {deleteTournamentTarget && (() => {
        const deletingActive = deleteTournamentTarget.ronda_activa !== null;
        const summary =
          summaryTournamentId === deleteTournamentTarget.torneo_id ? tournamentSummary.data : undefined;
        return (
          <Modal
            actions={<>
              <button className="min-h-11 rounded-xl border border-slate-300 px-5 py-2 font-bold dark:border-slate-700" disabled={deleteTournament.isPending} onClick={() => setDeleteTournamentTarget(null)} type="button">Cancelar</button>
              <button
                className="min-h-11 rounded-xl bg-rose-700 px-5 py-2 font-extrabold text-white disabled:opacity-50"
                disabled={deleteTournament.isPending || (deletingActive && !confirmActiveDeletion)}
                onClick={() => deleteTournament.mutate({ tournamentId: deleteTournamentTarget.torneo_id, includeActive: deletingActive })}
                type="button"
              >
                {deleteTournament.isPending ? "Eliminando…" : deletingActive ? "Eliminar Liguilla activa" : "Eliminar esta liguilla"}
              </button>
            </>}
            labelledBy="delete-whole-tournament-title"
            onClose={() => { if (!deleteTournament.isPending) setDeleteTournamentTarget(null); }}
            title={deletingActive ? "Eliminar Liguilla activa" : "Eliminar esta liguilla"}
          >
            <p>Se eliminarán todas las rondas, partidos, pronósticos y recompensas de <strong>{deleteTournamentTarget.nombre}</strong>. Esta acción no se puede deshacer.</p>
            {summary ? (
              <ul aria-label="Registros que se borrarán" className="mt-3 space-y-1 rounded-xl bg-slate-50 p-3 text-sm dark:bg-slate-950">
                {summary.rondas.map((round) => (
                  <li key={round.fase_id}>
                    <strong>{round.nombre}:</strong> {round.cantidad_partidos} partido(s), {round.pronosticos} pronóstico(s) y {round.recompensas} código(s)
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-3 text-sm text-slate-500" role="status">Calculando qué se borrará…</p>
            )}
            {deletingActive && (
              <label className="mt-4 flex items-start gap-3 rounded-xl border-2 border-rose-300 bg-rose-50 p-3 text-sm font-bold text-rose-900 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-100">
                <input checked={confirmActiveDeletion} className="mt-1" onChange={(event) => setConfirmActiveDeletion(event.target.checked)} type="checkbox" />
                Confirmo que quiero borrar la Liguilla activa; los clientes dejarán de ver partidos hasta que cree o active otra.
              </label>
            )}
            {deleteTournament.error && <p className="mt-3 font-semibold text-rose-700" role="alert">{getErrorMessage(deleteTournament.error)}</p>}
          </Modal>
        );
      })()}

      {controlledConflict && (
        <Modal
          actions={<>
            <button className="min-h-11 rounded-xl border border-slate-300 px-5 py-2 font-bold dark:border-slate-700" disabled={syncApi.isPending} onClick={() => setControlledConflict(null)} type="button">Cancelar</button>
            <button className="min-h-11 rounded-xl border border-rose-300 px-5 py-2 font-bold text-rose-700 disabled:opacity-50 dark:border-rose-900 dark:text-rose-200" disabled={syncApi.isPending} onClick={() => syncApi.mutate({ modoPrueba: true, estrategia: "LIMPIAR_LIGUILLA" })} type="button">Limpiar «{controlledConflict.torneo}» y generar ahí</button>
            <button className="min-h-11 rounded-xl bg-accent px-5 py-2 font-extrabold text-on-accent disabled:opacity-50" disabled={syncApi.isPending} onClick={() => syncApi.mutate({ modoPrueba: true, estrategia: "CREAR_LIGUILLA_PRUEBA" })} type="button">{syncApi.isPending ? "Generando…" : "Crear Liguilla de prueba dedicada"}</button>
          </>}
          labelledBy="controlled-conflict-title"
          onClose={() => { if (!syncApi.isPending) setControlledConflict(null); }}
          title="El modo controlado no mezcla partidos"
        >
          <p>La Liguilla activa <strong>{controlledConflict.torneo}</strong> ya tiene partidos que no son de la prueba controlada:</p>
          <ul className="mt-3 list-disc space-y-1 pl-5 text-sm">
            <li>{controlledConflict.partidos_manuales} partido(s) manual(es)</li>
            <li>{controlledConflict.partidos_automaticos} partido(s) automático(s) reales</li>
            <li>{controlledConflict.partidos_controlados_en_uso} partido(s) simulado(s) con pronósticos o códigos</li>
            <li>{controlledConflict.pronosticos} pronóstico(s) y {controlledConflict.codigos} código(s) asociados</li>
          </ul>
          <p className="mt-3 text-sm">Recomendado: crea una Liguilla de prueba dedicada (la actual queda intacta). Si eliges limpiar, se borrarán todos sus partidos, pronósticos y códigos.</p>
        </Modal>
      )}

      {cleanupOpen && (
        <Modal
          actions={<>
            <button className="min-h-11 rounded-xl border border-slate-300 px-5 py-2 font-bold dark:border-slate-700" disabled={cleanup.isPending} onClick={() => setCleanupOpen(false)} type="button">Cancelar</button>
            <button className="min-h-11 rounded-xl bg-rose-700 px-5 py-2 font-extrabold text-white disabled:opacity-50" disabled={cleanup.isPending} onClick={() => cleanup.mutate(purgeServer)} type="button">{cleanup.isPending ? "Limpiando…" : "Limpiar ahora"}</button>
          </>}
          labelledBy="cleanup-title"
          onClose={() => { if (!cleanup.isPending) setCleanupOpen(false); }}
          title="Limpiar datos de prueba y caché local"
        >
          <p>Se vaciará en este navegador la caché del panel (consultas guardadas, IndexedDB de la lista esperada y la cola de canjes de este dispositivo, y la caché del Service Worker).</p>
          <label className="mt-4 flex items-start gap-3 rounded-xl border border-slate-200 p-3 text-sm font-bold dark:border-slate-700">
            <input checked={purgeServer} className="mt-1" onChange={(event) => setPurgeServer(event.target.checked)} type="checkbox" />
            Modo pruebas: purgar también en el servidor las Liguillas «Prueba controlada…» y todos los partidos simulados con sus pronósticos, códigos y canjes.
          </label>
          {cleanup.error && <p className="mt-3 font-semibold text-rose-700" role="alert">{getErrorMessage(cleanup.error)}</p>}
        </Modal>
      )}
    </section>
  );
}

function AvailabilityCards({
  businesses,
  isLoading,
  isPending,
  onChange,
}: {
  businesses: AdminBusiness[];
  isLoading: boolean;
  isPending: boolean;
  onChange: (business: AdminBusiness, enabled: boolean) => void;
}) {
  return (
    <section
      aria-labelledby="availability-heading"
      className="rounded-3xl border border-slate-200 bg-white p-5 shadow-card dark:border-slate-800 dark:bg-slate-900 sm:p-7"
    >
      <h2
        className="mb-5 text-center text-xl font-black sm:text-2xl"
        id="availability-heading"
      >
        Estado de participación por establecimiento
      </h2>
      {isLoading ? (
        <p className="text-center text-sm text-slate-500" role="status">
          Cargando establecimientos…
        </p>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {businesses.map((business) => {
            const brand = businessOptions.find(
              (option) => option.slug === business.negocio_slug,
            );
            const hours =
              business.negocio_slug === "los-peques"
                ? "11:00–19:00"
                : "18:00–00:00";

            return (
              <article
                className="flex items-center gap-4 rounded-2xl border border-slate-200 p-4 dark:border-slate-800 sm:p-5"
                key={business.negocio_slug}
              >
                {brand && (
                  <img
                    alt={`Logo ${business.nombre}`}
                    className="h-12 w-12 shrink-0 rounded-xl bg-white object-contain p-1 sm:h-14 sm:w-14"
                    src={brand.logo}
                  />
                )}
                <div className="min-w-0 flex-1">
                  <h3 className="font-black sm:text-lg">{business.nombre}</h3>
                  <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                    Horario de participación: {hours}
                  </p>
                  <p
                    className={`mt-1 text-xs font-bold ${
                      business.estado_operativo === "ABIERTO"
                        ? "text-emerald-700 dark:text-emerald-300"
                        : "text-amber-700 dark:text-amber-300"
                    }`}
                  >
                    {business.estado_operativo === "DESHABILITADO_MANUALMENTE"
                      ? "Deshabilitado manualmente"
                      : business.estado_operativo === "ABIERTO"
                        ? "Abierto"
                        : "Cerrado por horario"}
                  </p>
                </div>
                <button
                  aria-label={`${business.habilitado_manual ? "Deshabilitar" : "Habilitar"} ${business.nombre}`}
                  className={`min-h-11 shrink-0 rounded-xl px-3 py-2 text-xs font-extrabold sm:px-4 sm:text-sm ${
                    business.habilitado_manual
                      ? "bg-accent text-on-accent"
                      : "border border-slate-300 bg-slate-100 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                  }`}
                  disabled={isPending}
                  onClick={() =>
                    onChange(business, !business.habilitado_manual)
                  }
                  type="button"
                >
                  {business.habilitado_manual ? "Habilitado" : "Deshabilitado"}
                </button>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}

function AdminMatchTabs({
  value,
  onChange,
}: {
  value: "fixtures" | "results";
  onChange: (value: "fixtures" | "results") => void;
}) {
  return (
    <nav
      aria-label="Vistas de partidos"
      className="grid gap-3 sm:grid-cols-2"
    >
      <button
        aria-pressed={value === "fixtures"}
        className={`min-h-12 rounded-xl px-4 py-2.5 text-sm font-extrabold ${
          value === "fixtures"
            ? "bg-accent text-on-accent"
            : "border border-slate-300 dark:border-slate-700"
        }`}
        onClick={() => onChange("fixtures")}
        type="button"
      >
        Partidos a disputar y partidos próximos
      </button>
      <button
        aria-pressed={value === "results"}
        className={`min-h-12 rounded-xl px-4 py-2.5 text-sm font-extrabold ${
          value === "results"
            ? "bg-accent text-on-accent"
            : "border border-slate-300 dark:border-slate-700"
        }`}
        onClick={() => onChange("results")}
        type="button"
      >
        Resultados de marcadores y envío de códigos
      </button>
    </nav>
  );
}

function ManualMatchForm({
  activePhase,
  away,
  awayPosition,
  clubs,
  isLoading,
  onAwayChange,
  onAwayPositionChange,
  onHomeChange,
  onHomePositionChange,
  onKickoffChange,
  onSubmit,
  startInDispute,
  onStartInDisputeChange,
  home,
  homePosition,
  kickoff,
  gameSeries,
  onGameSeriesChange,
}: {
  activePhase: ActiveLiguillaPhase | null;
  away: string;
  awayPosition: string;
  clubs: { slug: string; name: string }[];
  isLoading: boolean;
  onAwayChange: (slug: string) => void;
  onAwayPositionChange: (position: string) => void;
  onHomeChange: (slug: string) => void;
  onHomePositionChange: (position: string) => void;
  onKickoffChange: (value: string) => void;
  onSubmit: () => void;
  startInDispute: boolean;
  onStartInDisputeChange: (enabled: boolean) => void;
  home: string;
  homePosition: string;
  kickoff: string;
  gameSeries: "IDA" | "VUELTA";
  onGameSeriesChange: (value: "IDA" | "VUELTA") => void;
}) {
  const sameTeam = home !== "" && home === away;
  const samePosition =
    homePosition !== "" && homePosition === awayPosition;
  const positions = Array.from({ length: 8 }, (_, index) => index + 1);
  function renderClubField(
    label: "Local" | "Visitante",
    slug: string,
    position: string,
    side: "home" | "away",
  ) {
    return (
      <div>
        <label className="block text-sm font-bold">
          Equipo {label.toLowerCase()}
          <select
            className="mt-1 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
            onChange={(event) =>
              side === "home"
                ? onHomeChange(event.target.value)
                : onAwayChange(event.target.value)
            }
            required
            value={slug}
          >
            <option value="">Selecciona un equipo</option>
            {clubs.map((club) => (
              <option key={club.slug} value={club.slug}>
                {club.name}
              </option>
            ))}
          </select>
        </label>
        {slug && (
          <div className="mt-3 grid min-h-20 grid-cols-[3rem_minmax(0,1fr)] items-center gap-3 rounded-xl bg-slate-50 p-3 dark:bg-slate-950">
            <img
              alt={`Escudo ${getClubName(slug)}`}
              className="h-12 w-12 shrink-0 object-contain"
              src={getClubLogo(slug)}
            />
            <div className="min-w-0">
              <span className="block break-words text-sm font-bold leading-5">
                {getClubName(slug)}
              </span>
              {position && (
                <span className="mt-1 block text-xs font-medium leading-4 text-slate-500">
                  {position}° lugar
                </span>
              )}
            </div>
          </div>
        )}
      </div>
    );
  }

  return (
    <section
      aria-labelledby="manual-match-heading"
      className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800 sm:p-5"
    >
      <h3 className="text-lg font-black" id="manual-match-heading">
        Registrar partido manual
      </h3>
      <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
        {activePhase
          ? `Fase activa: ${activePhase.nombre}`
          : "Activa una fase de Liguilla antes de registrar partidos."}
      </p>
      <form
        className="mt-5 space-y-5"
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit();
        }}
      >
        <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] sm:items-center">
          {renderClubField("Local", home, homePosition, "home")}
          <span className="text-center text-sm font-black text-slate-500">
            VS
          </span>
          {renderClubField("Visitante", away, awayPosition, "away")}
        </div>

        <fieldset>
          <legend className="mb-2 text-sm font-black">Posición en tabla</legend>
          <div className="grid grid-cols-2 gap-3">
            <label className="text-sm font-bold">
              Local
              <select
                className="mt-1 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
                onChange={(event) => onHomePositionChange(event.target.value)}
                required
                value={homePosition}
              >
                <option value="">Posición</option>
                {positions.map((position) => (
                  <option key={position} value={position}>
                    {position}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm font-bold">
              Visitante
              <select
                className="mt-1 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
                onChange={(event) => onAwayPositionChange(event.target.value)}
                required
                value={awayPosition}
              >
                <option value="">Posición</option>
                {positions.map((position) => (
                  <option key={position} value={position}>
                    {position}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </fieldset>

        <label className="block text-sm font-bold">
          Fecha y hora del partido
          <input
            className="mt-1 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
            onChange={(event) => onKickoffChange(event.target.value)}
            required
            type="datetime-local"
            value={kickoff}
          />
        </label>
        <label className="block text-sm font-bold">Juego de la serie
          <select className="mt-1 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-950" onChange={(event) => onGameSeriesChange(event.target.value as "IDA" | "VUELTA")} value={gameSeries}>
            <option value="IDA">Ida</option><option value="VUELTA">Vuelta</option>
          </select>
        </label>
        <fieldset>
          <legend className="mb-2 text-sm font-black">
            Estado inicial del partido
          </legend>
          <div className="grid gap-2 sm:grid-cols-2">
            <label className="flex min-h-12 cursor-pointer items-center gap-3 rounded-xl border border-slate-200 px-3 py-2 text-sm font-semibold dark:border-slate-700">
              <input
                checked={startInDispute}
                name="manual-match-start-state"
                onChange={() => onStartInDisputeChange(true)}
                type="radio"
              />
              Partido a disputar (habilitado para pronósticos)
            </label>
            <label className="flex min-h-12 cursor-pointer items-center gap-3 rounded-xl border border-slate-200 px-3 py-2 text-sm font-semibold dark:border-slate-700">
              <input
                checked={!startInDispute}
                name="manual-match-start-state"
                onChange={() => onStartInDisputeChange(false)}
                type="radio"
              />
              Próximo partido (se confirma después)
            </label>
          </div>
        </fieldset>
        {sameTeam && (
          <p className="text-sm font-semibold text-rose-700 dark:text-rose-300" role="alert">
            Selecciona dos equipos distintos.
          </p>
        )}
        {samePosition && (
          <p className="text-sm font-semibold text-rose-700 dark:text-rose-300" role="alert">
            Selecciona una posición distinta para cada equipo.
          </p>
        )}
        <button
          className="min-h-12 w-full rounded-xl bg-accent px-4 py-3 font-extrabold text-on-accent disabled:cursor-not-allowed disabled:opacity-50"
          disabled={
            isLoading ||
            !activePhase ||
            !home ||
            !away ||
            sameTeam ||
            !homePosition ||
            !awayPosition ||
            samePosition ||
            !kickoff
          }
          type="submit"
        >
          {isLoading ? "Guardando…" : "Guardar cambios"}
        </button>
      </form>
    </section>
  );
}

function EncargadoPanel({
  accessToken,
  businessSlug,
}: {
  accessToken: string;
  businessSlug: BusinessSlug;
}) {
  const queryClient = useQueryClient();
  const {
    online,
    pendingCount,
    storageError,
    refreshOfflineStatus,
  } = useOnlineStatus();
  const [scopeReady, setScopeReady] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [validation, setValidation] = useState<StaffRewardCode | null>(null);
  const [validationDialogOpen, setValidationDialogOpen] = useState(false);
  const [redeemedNow, setRedeemedNow] = useState(false);
  const [winners, setWinners] = useState<StaffWinner[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [tournamentScope, setTournamentScope] = useState<TournamentScope | null>(null);
  const [tournamentName, setTournamentName] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function prepareScope() {
      try {
        await activateBusinessScope(businessSlug);
        const [cached, scope] = await Promise.all([
          getCachedCodes(businessSlug),
          getTournamentScope(),
        ]);
        if (active) {
          setTournamentScope(scope);
          setWinners(maskWinners(groupCachedCodes(cached)));
          setScopeReady(true);
          await refreshOfflineStatus();
        }
      } catch (error) {
        if (active) {
          setLocalError(
            error instanceof Error
              ? error.message
              : "No se pudo preparar el almacenamiento offline.",
          );
        }
      }
    }
    void prepareScope();
    return () => {
      active = false;
    };
  }, [businessSlug, refreshOfflineStatus]);

  const codesQuery = useQuery({
    queryKey: ["staff-codes", accessToken, businessSlug],
    queryFn: async () => {
      // Primero la Liguilla activa: si cambió (nueva, otra activada o la
      // anterior borrada) se vacía la caché local antes de guardar la nueva.
      const context = await api.getStaffContext(accessToken).catch(() => null);
      const scope: TournamentScope | null = context
        ? { torneo_id: context.torneo_id, fase_activa_id: context.fase_activa_id }
        : null;
      if (scope && (await syncTournamentScope(scope))) {
        setWinners([]);
      }
      const [currentWinners, offlineWinners] = await Promise.all([
        api.getStaffCodes(accessToken),
        api.getOfflineStaffCodes(accessToken),
      ]);
      await replaceCachedCodes(businessSlug, offlineWinners);
      await saveLastSync();
      return { winners: currentWinners, scope, torneo: context?.torneo ?? null };
    },
    enabled: scopeReady && online,
    // Refleja sin recargar los cambios de Liguilla hechos por el administrador.
    refetchInterval: 60_000,
  });

  useEffect(() => {
    if (codesQuery.data) {
      setWinners(maskWinners(codesQuery.data.winners));
      if (codesQuery.data.scope) setTournamentScope(codesQuery.data.scope);
      setTournamentName(codesQuery.data.torneo);
      void refreshOfflineStatus();
    }
  }, [codesQuery.data, refreshOfflineStatus]);

  // Vista operativa: códigos vigentes y todo lo de la ronda activa. Los
  // canjeados o vencidos de rondas anteriores quedan en un desplegable.
  const activePhaseId = tournamentScope?.fase_activa_id ?? null;
  const { operative, archived } = splitWinners(winners, activePhaseId);
  const archivedCount = archived.reduce((total, winner) => total + winner.codigos.length, 0);

  const validate = useMutation({
    mutationFn: async (value: string): Promise<StaffRewardCode> => {
      const normalized = value.trim().toUpperCase();
      if (online) {
        return api.validateStaffCode(accessToken, normalized);
      }
      const cached = await findCachedCode(businessSlug, normalized);
      if (cached) {
        return cached;
      }
      return {
        codigo: normalized,
        estado: "NO_VALIDO",
        descripcion_premio: "",
        compra_minima: businessSlug === "los-peques" ? "50.00" : "60.00",
        fecha_vencimiento: null,
        fecha_reclamo: null,
      };
    },
    onSuccess: (result) => {
      setValidation(result);
      setMessage(null);
      setRedeemedNow(false);
      setValidationDialogOpen(true);
    },
  });

  const redeem = useMutation({
    mutationFn: async (reward: StaffRewardCode) => {
      if (!online) {
        return queueOfflineRedemption(reward);
      }
      try {
        const result = await api.redeemStaffCode(accessToken, reward.codigo);
        await updateCachedCode(businessSlug, reward.codigo, {
          estado: "RECLAMADO",
          fecha_reclamo: result.fecha_reclamo,
        });
        return { mode: "online" as const, fecha_reclamo: result.fecha_reclamo };
      } catch (error) {
        if (error instanceof TypeError) {
          return queueOfflineRedemption(reward);
        }
        throw error;
      }
    },
    onSuccess: async (result) => {
      setRedeemedNow(true);
      setValidation((current) =>
        current
          ? {
              ...current,
              estado: "RECLAMADO",
              fecha_reclamo: result.fecha_reclamo,
            }
          : current,
      );
      setMessage(
        result.mode === "online"
          ? "Canje confirmado en línea."
          : "Canje guardado en este dispositivo y pendiente de sincronización.",
      );
      await refreshOfflineStatus();
      if (result.mode === "online") {
        await queryClient.invalidateQueries({
          queryKey: ["staff-codes", accessToken, businessSlug],
        });
      }
    },
  });

  const syncOffline = useMutation({
    mutationFn: async (): Promise<OfflineRedemptionResult[]> => {
      const events = await getPendingRedemptions();
      const businessEvents = events.filter(
        (event) => event.negocio_slug === businessSlug,
      );
      if (businessEvents.length === 0) {
        return [];
      }
      const results: OfflineRedemptionResult[] = [];
      for (let index = 0; index < businessEvents.length; index += 100) {
        const batch = businessEvents.slice(index, index + 100);
        const response = await api.syncOfflineRedemptions(accessToken, batch);
        results.push(...response.resultados);
      }
      return results;
    },
    onSuccess: async (results) => {
      const events = await getPendingRedemptions();
      const resultIds = new Set(results.map((result) => result.evento_canje_id));
      await Promise.all(
        events
          .filter((event) => resultIds.has(event.evento_canje_id))
          .map((event) => removePendingRedemption(event.evento_canje_id)),
      );
      if (results.length > 0) {
        await saveLastSync();
      }
      const confirmed = results.filter(
        (result) => result.resultado === "CONFIRMADO",
      ).length;
      const conflicts = results.filter(
        (result) => result.resultado === "CONFLICTO",
      );
      setMessage(
        conflicts.length
          ? `Sincronización: ${confirmed} canje(s) confirmado(s), ${conflicts.length} conflicto(s): ${conflicts.map((item) => item.codigo).join(", ")}.`
          : `Sincronización completada: ${confirmed} canje(s) confirmado(s).`,
      );
      await Promise.all([
        refreshOfflineStatus(),
        queryClient.invalidateQueries({
          queryKey: ["staff-codes", accessToken, businessSlug],
        }),
      ]);
    },
  });

  useEffect(() => {
    if (
      scopeReady &&
      online &&
      pendingCount > 0 &&
      !syncOffline.isPending
    ) {
      syncOffline.mutate();
    }
  }, [scopeReady, online, pendingCount]);

  async function queueOfflineRedemption(reward: StaffRewardCode) {
    const event: PendingRedemption = {
      evento_canje_id: crypto.randomUUID(),
      codigo: reward.codigo,
      fecha_local: new Date().toISOString(),
      negocio_slug: businessSlug,
    };
    await addPendingRedemption(event);
    await updateCachedCode(businessSlug, reward.codigo, {
      estado: "RECLAMADO",
      fecha_reclamo: event.fecha_local,
    });
    return { mode: "offline" as const, fecha_reclamo: event.fecha_local };
  }

  const pendingError = validate.error ?? redeem.error ?? syncOffline.error;

  return (
    <section className="mt-7 space-y-7" aria-label="Operación del encargado">
      <section
        aria-labelledby="winner-list-heading"
        className="rounded-3xl border border-slate-200 bg-white p-5 shadow-card dark:border-slate-800 dark:bg-slate-900 sm:p-7"
      >
        <h2
          className="text-xl font-black sm:text-2xl"
          id="winner-list-heading"
        >
          Lista esperada de ganadores
        </h2>
        {tournamentName && (
          <p className="mt-1 text-sm font-semibold text-slate-600 dark:text-slate-300">
            Liguilla activa: {tournamentName}
          </p>
        )}
        {codesQuery.isPending && online ? (
          <p className="mt-5 text-sm text-slate-500" role="status">
            Actualizando códigos…
          </p>
        ) : operative.length === 0 ? (
          <p className="mt-5 rounded-2xl bg-slate-50 px-5 py-6 text-center font-semibold text-slate-600 dark:bg-slate-950 dark:text-slate-300">
            No hay ningún ganador en esta fecha de Liguilla aún.
          </p>
        ) : (
          <WinnerList label="Ganadores de la Liguilla activa" winners={operative} />
        )}
        {archivedCount > 0 && (
          <details className="mt-5 rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
            <summary className="cursor-pointer text-sm font-extrabold">
              Canjeados o vencidos de rondas anteriores ({archivedCount})
            </summary>
            <WinnerList label="Códigos archivados" winners={archived} />
          </details>
        )}
      </section>

      <section
        aria-labelledby="code-validation-heading"
        className="rounded-3xl border border-slate-200 bg-white p-5 shadow-card dark:border-slate-800 dark:bg-slate-900 sm:p-7"
      >
        <h2
          className="mb-5 text-xl font-black sm:text-2xl"
          id="code-validation-heading"
        >
          Validar código de ganador
        </h2>
        <BuscadorCodigo
          isLoading={validate.isPending || redeem.isPending}
          onChange={(value) => {
            setCode(value);
            setValidation(null);
            setMessage(null);
            setRedeemedNow(false);
            setValidationDialogOpen(false);
            validate.reset();
            redeem.reset();
          }}
          onSearch={() => validate.mutate(code)}
          value={code}
        />
      </section>

      {validationDialogOpen && validation && (
        <Modal
          actions={
            validation.estado === "VALIDO" ? (
              <>
                <button
                  className="min-h-11 rounded-xl border border-slate-300 px-4 py-2 font-bold dark:border-slate-700"
                  disabled={redeem.isPending}
                  onClick={() => setValidationDialogOpen(false)}
                  type="button"
                >
                  Cancelar
                </button>
                <button
                  className="min-h-11 rounded-xl bg-accent px-5 py-2 font-extrabold text-on-accent disabled:opacity-50"
                  disabled={redeem.isPending}
                  onClick={() => redeem.mutate(validation)}
                  type="button"
                >
                  {redeem.isPending
                    ? "Procesando…"
                    : "Confirmar entrega y canje"}
                </button>
              </>
            ) : (
              <button
                className="min-h-11 rounded-xl bg-accent px-6 py-2 font-extrabold text-on-accent"
                onClick={() => setValidationDialogOpen(false)}
                type="button"
              >
                Ok
              </button>
            )
          }
          labelledBy="code-validation-dialog-title"
          onClose={() => {
            if (!redeem.isPending) {
              setValidationDialogOpen(false);
            }
          }}
          title={
            redeemedNow
              ? "Canje confirmado"
              : validation.estado === "VALIDO"
                ? "Código válido"
                : "Resultado de validación"
          }
        >
          <div aria-live="polite" className="space-y-2">
            <p className="font-bold">
              {redeemedNow
                ? "Código reclamado correctamente."
                : validation.estado === "VALIDO"
                  ? "Verifica la compra mínima antes de entregar el premio."
                  : validation.estado === "RECLAMADO"
                    ? "Este código ya fue reclamado."
                    : validation.estado === "VENCIDO"
                      ? "Este código está vencido."
                      : "El código no es válido."}
            </p>
            {validation.estado !== "NO_VALIDO" && (
              <>
                {(validation.partido || validation.equipo_local_slug) && (
                  <p>Ganado en: {rewardMatchLabel(validation)}</p>
                )}
                <p>Premio: {validation.descripcion_premio}</p>
                <p>Compra mínima: ${validation.compra_minima}</p>
                {validation.fecha_vencimiento && (
                  <p>
                    Vigencia hasta:{" "}
                    {new Intl.DateTimeFormat("es-MX", {
                      dateStyle: "medium",
                      timeZone: "America/Mexico_City",
                    }).format(new Date(validation.fecha_vencimiento))}
                  </p>
                )}
              </>
            )}
            {redeemedNow && message && (
              <p className="font-semibold text-emerald-700 dark:text-emerald-300">
                {message}
              </p>
            )}
            {redeem.isError && (
              <p className="font-semibold text-rose-700 dark:text-rose-300" role="alert">
                {getErrorMessage(redeem.error)}
              </p>
            )}
          </div>
        </Modal>
      )}

      {message && !(redeemedNow && validationDialogOpen) && (
        <p
          className="rounded-xl bg-emerald-50 px-4 py-3 text-sm font-semibold text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200"
          role="status"
        >
          {message}
        </p>
      )}
      {(pendingError || localError || storageError || codesQuery.error) && (
        <p
          className="rounded-xl bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-700 dark:bg-rose-950/50 dark:text-rose-200"
          role="alert"
        >
          {pendingError
            ? getErrorMessage(pendingError)
            : localError ??
              storageError ??
              getErrorMessage(codesQuery.error)}
        </p>
      )}
      {syncOffline.isPending && (
        <p className="text-sm text-slate-600 dark:text-slate-300" role="status">
          Sincronizando canjes pendientes…
        </p>
      )}
      {syncOffline.isError && online && pendingCount > 0 && (
        <button
          className="min-h-11 rounded-lg border border-accent px-4 py-2 text-sm font-bold text-accent"
          onClick={() => syncOffline.mutate()}
          type="button"
        >
          Reintentar sincronización
        </button>
      )}
    </section>
  );
}

function WinnerList({ label, winners }: { label: string; winners: StaffWinner[] }) {
  return (
    <ol aria-label={label} className="mt-5 divide-y divide-slate-200 dark:divide-slate-800">
      {winners.map((winner, winnerIndex) => (
        <li
          className="flex items-start gap-4 py-4 first:pt-0 last:pb-0"
          key={winner.participante_id}
        >
          <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-accent font-black text-on-accent">
            {winnerIndex + 1}
          </span>
          <div className="min-w-0 flex-1">
            <h3 className="font-extrabold">Participante {winnerIndex + 1}</h3>
            <ul className="mt-2 space-y-2">
              {winner.codigos.map((reward, rewardIndex) => (
                <li
                  className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-xl bg-slate-50 px-3 py-3 dark:bg-slate-950 sm:px-4"
                  key={`${reward.ronda}-${reward.partido}-${reward.fecha_partido}-${rewardIndex}`}
                >
                  <div className="min-w-0">
                    <p className="font-bold">
                      Código:{" "}
                      <span aria-label="Código oculto" className="font-mono tracking-widest">
                        {MASKED_CODE}
                      </span>
                    </p>
                    <p className="mt-1 text-sm">
                      Acertado en {rewardMatchLabel(reward)}
                      {reward.fecha_partido &&
                        ` · ${new Intl.DateTimeFormat("es-MX", {
                          day: "2-digit",
                          month: "2-digit",
                          year: "2-digit",
                          timeZone: "America/Mexico_City",
                        }).format(new Date(reward.fecha_partido))}`}
                    </p>
                    <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                      Premio: {reward.descripcion_premio}
                      {reward.fecha_vencimiento &&
                        ` · Vence ${new Intl.DateTimeFormat("es-MX", {
                          dateStyle: "short",
                          timeZone: "America/Mexico_City",
                        }).format(new Date(reward.fecha_vencimiento))}`}
                    </p>
                  </div>
                  <span
                    className={`rounded-full px-3 py-1 text-xs font-extrabold ${statusPillColor(reward.estado)}`}
                  >
                    {rewardStatusLabel(reward.estado)}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </li>
      ))}
    </ol>
  );
}

/**
 * Separa la lista del encargado: la vista principal solo lleva códigos
 * vigentes y los de la ronda activa (primero); los canjeados o vencidos de
 * rondas anteriores se archivan en un desplegable colapsado.
 */
export function splitWinners(
  winners: StaffWinner[],
  activePhaseId: string | null,
): { operative: StaffWinner[]; archived: StaffWinner[] } {
  const isOperative = (reward: StaffRewardCode) =>
    reward.estado === "VALIDO" ||
    (activePhaseId !== null && reward.fase_id === activePhaseId);
  const byRound = (left: StaffRewardCode, right: StaffRewardCode) =>
    Number(right.fase_id === activePhaseId) - Number(left.fase_id === activePhaseId) ||
    new Date(left.fecha_partido ?? 0).getTime() - new Date(right.fecha_partido ?? 0).getTime();
  const pick = (keep: boolean) =>
    winners
      .map((winner) => ({
        ...winner,
        codigos: winner.codigos
          .filter((reward) => isOperative(reward) === keep)
          .sort(byRound),
      }))
      .filter((winner) => winner.codigos.length > 0);
  const operative = pick(true).sort(
    (left, right) =>
      Number(right.codigos.some((reward) => reward.fase_id === activePhaseId)) -
      Number(left.codigos.some((reward) => reward.fase_id === activePhaseId)),
  );
  return { operative, archived: pick(false) };
}

function groupCachedCodes(
  cached: Awaited<ReturnType<typeof getCachedCodes>>,
): StaffWinner[] {
  const grouped = new Map<string, StaffRewardCode[]>();
  for (const { negocio_slug: _business, participante_id, ...reward } of cached) {
    const group = grouped.get(participante_id) ?? [];
    group.push(reward);
    grouped.set(participante_id, group);
  }
  return Array.from(grouped, ([participante_id, codigos]) => ({
    participante_id,
    codigos: codigos.sort(
      (left, right) =>
        new Date(left.fecha_partido ?? 0).getTime() -
        new Date(right.fecha_partido ?? 0).getTime(),
    ),
  }));
}

/**
 * La lista esperada de ganadores nunca conserva el texto real del código
 * (RF-10): ni el que llega de la caché offline ni el de la API.
 */
function maskWinners(winners: StaffWinner[]): StaffWinner[] {
  return winners.map((winner) => ({
    ...winner,
    codigos: winner.codigos.map((reward) => ({
      ...reward,
      codigo: MASKED_CODE,
    })),
  }));
}

function rewardMatchLabel(reward: StaffRewardCode): string {
  const match =
    reward.equipo_local_slug && reward.equipo_visitante_slug
      ? `${getClubName(reward.equipo_local_slug)} vs ${getClubName(reward.equipo_visitante_slug)}`
      : reward.partido || "partido de Liguilla";
  const details = [
    reward.ronda,
    reward.juego_serie === "IDA"
      ? "Ida"
      : reward.juego_serie === "VUELTA"
        ? "Vuelta"
        : null,
  ].filter(Boolean);
  return details.length ? `${match} (${details.join(" · ")})` : match;
}

function statusPillColor(status: RewardCodeStatus) {
  if (status === "VALIDO") {
    return "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200";
  }
  if (status === "RECLAMADO") {
    return "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-200";
  }
  return "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-200";
}

function rewardStatusLabel(status: RewardCodeStatus) {
  if (status === "VALIDO") {
    return "Sin reclamar";
  }
  if (status === "RECLAMADO") {
    return "Canjeado";
  }
  if (status === "VENCIDO") {
    return "Vencido";
  }
  return "No válido";
}

interface CapturedResult {
  local: number;
  visitor: number;
  /** Goles del tiempo extra (solo Final con global empatado). */
  extraTime?: [number, number] | null;
  /** Tanda de penales (solo si el empate persiste tras el tiempo extra). */
  penalties?: [number, number] | null;
}

/**
 * Ida de la misma serie (mismos clubes en cualquier orientación), para el
 * empate global de la Final en modo automático, controlado o manual.
 */
export function findFirstLeg(matches: AdminMatch[], match: AdminMatch) {
  if (match.juego_serie !== "VUELTA") return undefined;
  const teams = [match.equipo_local_slug, match.equipo_visitante_slug].sort().join("|");
  return matches.find(
    (candidate) =>
      candidate.partido_id !== match.partido_id &&
      candidate.fase_id === match.fase_id &&
      candidate.juego_serie === "IDA" &&
      [candidate.equipo_local_slug, candidate.equipo_visitante_slug].sort().join("|") === teams,
  );
}

function legGoals(leg: AdminMatch, slug: string): number {
  return (
    (leg.equipo_local_slug === slug ? leg.goles_local_final : leg.goles_visitante_final) ?? 0
  );
}

function parseGoals(value: string): number | null {
  if (value.trim() === "") return null;
  const number = Number(value);
  return Number.isInteger(number) && number >= 0 && number <= 99 ? number : null;
}

type AdminMatchCardProps =
  | {
      mode: "fixture";
      match: AdminMatch;
      isPending: boolean;
      selected: boolean;
      onEnable: (enabled: boolean) => void;
      onUpdate: (update: { equipo_local_slug: string; equipo_visitante_slug: string; posicion_local: number | null; posicion_visitante: number | null; juego_serie: "IDA" | "VUELTA"; fecha_hora_inicio: string }) => void;
      onDelete: () => void;
    }
  | {
      mode: "result";
      match: AdminMatch;
      isPending: boolean;
      /** Ida de la misma serie, para detectar el empate global de la Final. */
      firstLeg?: AdminMatch;
      onSaveResult: (result: CapturedResult) => void;
      onSuspend: () => void;
      onSend: () => void;
      onDelete: () => void;
    };

function ApiSyncCard({
  status,
  controlled,
  isLoading,
  isSyncing,
  isAdvancing = false,
  testMode,
  error,
  onSync,
  onTest,
  onAdvance,
}: {
  status?: ApiSyncStatus;
  controlled?: ControlledModeStatus;
  isLoading: boolean;
  isSyncing: boolean;
  isAdvancing?: boolean;
  testMode: boolean;
  error: unknown;
  onSync: () => void;
  onTest: () => void;
  onAdvance?: () => void;
}) {
  const providerLabels: Record<string, string> = {
    FALTA_URL: "Falta la URL del proveedor",
    FALTA_API_KEY: "Falta la API Key del proveedor",
    CONFIGURADO: "Configurado; pendiente de validar",
    DISPONIBLE: "Proveedor disponible",
    ERROR: "Último intento con error",
    SIN_EJECUCIONES: "Sin sincronizaciones registradas",
    SIN_LIGUILLA_ACTIVA: "No hay ronda activa",
    EXITO: "Sincronización correcta",
    EXITO_PRUEBA: "Prueba controlada correcta",
  };
  const providerStatus = status?.proveedor_estado ?? "SIN_EJECUCIONES";
  const dateLabel = status?.ultima_sincronizacion
    ? new Intl.DateTimeFormat("es-MX", {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "America/Mexico_City",
      }).format(new Date(status.ultima_sincronizacion))
    : "Todavía no se ha ejecutado";

  return (
    <section
      aria-label="Estado de Sincronización con API Externa"
      className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800 sm:p-5"
    >
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h3 className="text-lg font-black">Estado de Sincronización con API Externa</h3>
          <p className="mt-1 text-sm font-semibold text-slate-600 dark:text-slate-300">
            Proveedor: {providerLabels[providerStatus] ?? providerStatus}
          </p>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
            Última sincronización: {dateLabel}
          </p>
        </div>
        {status && (
          <div className="shrink-0 rounded-xl bg-slate-50 px-3 py-2 text-sm dark:bg-slate-950">
            <p>{status.importados} importados · {status.actualizados} actualizados</p>
            <p className="text-slate-500 dark:text-slate-400">{status.omitidos} omitidos</p>
          </div>
        )}
      </div>

      {isLoading && <p className="mt-3 text-sm text-slate-500">Consultando estado…</p>}
      {!status?.api_key_configurada && providerStatus === "FALTA_API_KEY" && (
        <p className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950/40 dark:text-amber-100" role="status">
          Configura SPORTS_API_KEY en .env y reinicia el backend. Puedes validar el flujo con la prueba controlada.
        </p>
      )}
      {status?.detalle && (
        <p className="mt-3 rounded-lg bg-slate-50 p-3 text-sm dark:bg-slate-950" role="status">
          {status.detalle}
        </p>
      )}
      {status?.bitacora.length ? (
        <div className="mt-3">
          <p className="text-xs font-extrabold uppercase tracking-wide text-slate-500">Bitácora reciente</p>
          <ul className="mt-1 space-y-1 text-sm">
            {status.bitacora.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}
          </ul>
        </div>
      ) : (
        <p className="mt-3 text-sm text-slate-500 dark:text-slate-400">Aún no hay partidos importados o actualizados en esta sesión.</p>
      )}
      {Boolean(error) && <p className="mt-3 text-sm text-rose-700 dark:text-rose-200" role="alert">{getErrorMessage(error)}</p>}

      <div className="mt-4 flex flex-wrap gap-2">
        <button
          className="min-h-11 rounded-xl bg-accent px-4 py-2.5 text-sm font-extrabold text-on-accent disabled:opacity-50"
          disabled={isLoading || isSyncing}
          onClick={onSync}
          type="button"
        >
          {isSyncing && !testMode ? "Sincronizando…" : "Sincronizar partidos ahora"}
        </button>
        <button
          className="min-h-11 rounded-xl border border-slate-300 px-4 py-2.5 text-sm font-bold disabled:opacity-50 dark:border-slate-700"
          disabled={isLoading || isSyncing}
          onClick={onTest}
          type="button"
        >
          {isSyncing && testMode ? "Probando…" : "Probar modo controlado"}
        </button>
      </div>
      {controlled?.es_controlada && (
        <ControlledModeSteps
          isAdvancing={isAdvancing}
          isBusy={isLoading || isSyncing}
          onAdvance={onAdvance}
          status={controlled}
        />
      )}
      {controlled?.mezcla_origenes && (
        <p className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950/40 dark:text-amber-100" role="status">
          {controlled.motivo} Usa «Eliminar Liguilla activa» o crea una Liguilla de prueba dedicada.
        </p>
      )}
    </section>
  );
}

/** Pasos del modo controlado: Cuartos → Semifinales → Final. */
export function ControlledModeSteps({
  status,
  isBusy,
  isAdvancing,
  onAdvance,
}: {
  status: ControlledModeStatus;
  isBusy: boolean;
  isAdvancing: boolean;
  onAdvance?: () => void;
}) {
  const progress = (kind: LiguillaTipoFase) => status.rondas.find((round) => round.tipo_fase === kind);
  return (
    <div aria-label="Avance del modo controlado" className="mt-4 rounded-xl border border-blue-200 bg-blue-50 p-3 text-sm text-blue-950 dark:border-blue-900 dark:bg-blue-950/40 dark:text-blue-50" role="group">
      <p className="font-extrabold">Modo controlado · {status.torneo}</p>
      <ul className="mt-1 space-y-0.5">
        {(["CUARTOS_FINAL", "SEMIFINAL", "FINAL"] as const).map((kind) => {
          const round = progress(kind);
          return <li key={kind}>{roundDisplay(kind)}: {round?.partidos ? `${round.con_resultado}/${round.partidos} con resultado` : "pendiente"}</li>;
        })}
      </ul>
      {status.motivo && <p className="mt-2">{status.motivo}</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        <button
          className="min-h-11 rounded-xl bg-blue-700 px-4 py-2.5 text-sm font-extrabold text-white disabled:opacity-50"
          disabled={isBusy || !(status.siguiente_paso === "SEMIFINAL" && status.puede_avanzar)}
          onClick={onAdvance}
          type="button"
        >
          {isAdvancing && status.siguiente_paso === "SEMIFINAL" ? "Generando…" : "Avanzar / Generar Semifinales (modo controlado)"}
        </button>
        <button
          className="min-h-11 rounded-xl bg-blue-700 px-4 py-2.5 text-sm font-extrabold text-white disabled:opacity-50"
          disabled={isBusy || !(status.siguiente_paso === "FINAL" && status.puede_avanzar)}
          onClick={onAdvance}
          type="button"
        >
          {isAdvancing && status.siguiente_paso === "FINAL" ? "Generando…" : "Avanzar / Generar Final (modo controlado)"}
        </button>
      </div>
      {status.campeon_slug && <p className="mt-2 font-extrabold">Campeón: {getClubName(status.campeon_slug)}</p>}
    </div>
  );
}

function PushTestCard({
  result,
  isPending,
  error,
  onTest,
}: {
  result: PushTestResult | null;
  isPending: boolean;
  error: unknown;
  onTest: () => void;
}) {
  return (
    <section aria-label="Prueba de notificaciones Push" className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800 sm:p-5">
      <h3 className="text-lg font-black">Prueba de notificaciones Push</h3>
      <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
        Envía un aviso real a todas las suscripciones activas para comprobar VAPID y la entrega del navegador.
      </p>
      {result && (
        <div className="mt-3 rounded-xl bg-slate-50 p-3 text-sm dark:bg-slate-950" role="status">
          <p className="font-bold">Resultado: {result.estado}</p>
          <p>{result.enviados} enviado(s) de {result.intentados} intento(s); {result.fallidos} fallido(s).</p>
          {result.detalle && <p className="mt-1">{result.detalle}</p>}
          {result.errores.length > 0 && (
            <ul className="mt-2 space-y-1 text-rose-700 dark:text-rose-200">
              {result.errores.map((item) => <li key={item.suscripcion_id}>{item.detalle}</li>)}
            </ul>
          )}
        </div>
      )}
      {Boolean(error) && <p className="mt-3 text-sm text-rose-700 dark:text-rose-200" role="alert">{getErrorMessage(error)}</p>}
      <button
        className="mt-4 min-h-11 rounded-xl border border-accent px-4 py-2.5 text-sm font-extrabold text-accent disabled:opacity-50 dark:text-slate-100"
        disabled={isPending}
        onClick={onTest}
        type="button"
      >
        {isPending ? "Enviando prueba…" : "Probar notificación Push"}
      </button>
    </section>
  );
}

export function AdminMatchCard(props: AdminMatchCardProps) {
  const { match, isPending } = props;
  const [local, setLocal] = useState(match.goles_local_final ?? 0);
  const [visitor, setVisitor] = useState(match.goles_visitante_final ?? 0);
  const [editing, setEditing] = useState(false);
  const [editHome, setEditHome] = useState(match.equipo_local_slug);
  const [editAway, setEditAway] = useState(match.equipo_visitante_slug);
  const [editHomePosition, setEditHomePosition] = useState(match.posicion_local?.toString() ?? "");
  const [editAwayPosition, setEditAwayPosition] = useState(match.posicion_visitante?.toString() ?? "");
  const [editSeries, setEditSeries] = useState<"IDA" | "VUELTA">(match.juego_serie);
  const [editKickoff, setEditKickoff] = useState(toDatetimeLocal(match.fecha_hora_inicio));
  const [extraLocal, setExtraLocal] = useState(match.goles_local_tiempo_extra?.toString() ?? "");
  const [extraVisitor, setExtraVisitor] = useState(match.goles_visitante_tiempo_extra?.toString() ?? "");
  const [penaltiesLocal, setPenaltiesLocal] = useState(match.penales_local?.toString() ?? "");
  const [penaltiesVisitor, setPenaltiesVisitor] = useState(match.penales_visitante?.toString() ?? "");
  const locked =
    match.estado === "CERRADO_ENVIADO" || match.estado === "SUSPENDIDO";
  const canEditResult = props.mode === "result" && !locked;

  // RN-22: la Final no se desempata por tabla. Si tras la Vuelta el global
  // queda empatado, se captura el tiempo extra y, si persiste, los penales.
  const firstLeg = props.mode === "result" ? props.firstLeg : undefined;
  const isFinalReturn = match.tipo_fase === "FINAL" && match.juego_serie === "VUELTA";
  const firstLegReady =
    firstLeg !== undefined &&
    firstLeg.goles_local_final !== null &&
    firstLeg.goles_visitante_final !== null;
  const homeAggregate = local + (firstLeg ? legGoals(firstLeg, match.equipo_local_slug) : 0);
  const awayAggregate = visitor + (firstLeg ? legGoals(firstLeg, match.equipo_visitante_slug) : 0);
  const aggregateTied = isFinalReturn && firstLegReady && homeAggregate === awayAggregate;
  const extraHome = parseGoals(extraLocal);
  const extraAway = parseGoals(extraVisitor);
  const extraCaptured = extraHome !== null && extraAway !== null;
  const extraInvalid =
    (extraLocal.trim() !== "" || extraVisitor.trim() !== "") && !extraCaptured;
  const needsPenalties = aggregateTied && (!extraCaptured || extraHome === extraAway);
  const penaltiesHome = parseGoals(penaltiesLocal);
  const penaltiesAway = parseGoals(penaltiesVisitor);
  const penaltiesValid =
    penaltiesHome !== null && penaltiesAway !== null && penaltiesHome !== penaltiesAway;
  const penaltiesTie =
    penaltiesHome !== null && penaltiesAway !== null && penaltiesHome === penaltiesAway;

  useEffect(() => {
    setLocal(match.goles_local_final ?? 0);
    setVisitor(match.goles_visitante_final ?? 0);
    setExtraLocal(match.goles_local_tiempo_extra?.toString() ?? "");
    setExtraVisitor(match.goles_visitante_tiempo_extra?.toString() ?? "");
    setPenaltiesLocal(match.penales_local?.toString() ?? "");
    setPenaltiesVisitor(match.penales_visitante?.toString() ?? "");
  }, [
    match.goles_local_final,
    match.goles_visitante_final,
    match.goles_local_tiempo_extra,
    match.goles_visitante_tiempo_extra,
    match.penales_local,
    match.penales_visitante,
  ]);

  return (
    <article className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800 sm:p-5">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 flex-1 items-center justify-center gap-3 sm:gap-5">
          <div className="flex min-w-0 flex-1 flex-col items-center gap-2 text-center">
            <ClubLogo
              position={match.posicion_local}
              slug={match.equipo_local_slug}
            />
            <p className="text-sm font-black sm:text-base">
              {getClubName(match.equipo_local_slug) ??
                match.equipo_local_slug}
            </p>
          </div>
          <span className="shrink-0 text-sm font-black text-slate-500 sm:text-base">
            VS
          </span>
          <div className="flex min-w-0 flex-1 flex-col items-center gap-2 text-center">
            <ClubLogo
              position={match.posicion_visitante}
              slug={match.equipo_visitante_slug}
            />
            <p className="text-sm font-black sm:text-base">
              {getClubName(match.equipo_visitante_slug) ??
                match.equipo_visitante_slug}
            </p>
          </div>
        </div>
        {props.mode === "fixture" && (
          <label className="flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-xl border border-slate-200 px-3 text-sm font-bold dark:border-slate-700 sm:w-auto">
            <input
              checked={props.selected}
              disabled={isPending || locked}
              onChange={(event) => props.onEnable(event.target.checked)}
              type="checkbox"
            />
            Habilitar promoción
          </label>
        )}
      </header>

      <div className="mt-4 flex flex-wrap items-center justify-center gap-x-3 gap-y-1 text-center text-xs text-slate-500 dark:text-slate-400 sm:text-sm">
        <span className="font-semibold">{match.fase_nombre}</span>
        <span aria-hidden="true">·</span>
        <span>{match.origen_datos === "MANUAL" ? "Manual" : "Automático"}</span>
        <span aria-hidden="true">·</span>
        <span>{formatAdminMatchDate(match.fecha_hora_inicio)}</span>
        <span className="rounded-full bg-blue-100 px-3 py-1 font-extrabold text-blue-800 dark:bg-blue-950 dark:text-blue-100">{match.juego_serie === "IDA" ? "Ida" : "Vuelta"}</span>
        <span
          className={`rounded-full px-3 py-1 font-extrabold ${
            match.estado === "SUSPENDIDO"
              ? "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-200"
              : match.estado === "CERRADO_ENVIADO"
                ? "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-200"
                : match.estado === "FINALIZADO_RETENIDO"
                  ? "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-200"
                  : "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200"
          }`}
        >
          {adminMatchStatusLabel(match.estado)}
        </span>
      </div>

      {props.mode === "fixture" && match.estado === "PROGRAMADO" && (
        <div className="mt-4 flex flex-wrap justify-center gap-2">
          <button className="min-h-10 rounded-lg border px-4 py-2 text-sm font-bold" onClick={() => setEditing((value) => !value)} type="button">{editing ? "Cancelar modificación" : "Modificar"}</button>
          <button className="min-h-10 rounded-lg border border-rose-300 px-4 py-2 text-sm font-bold text-rose-700 dark:border-rose-900 dark:text-rose-200" disabled={isPending} onClick={props.onDelete} type="button">{match.habilitado_promocion ? "Eliminar partido a disputar" : "Eliminar partido próximo"}</button>
        </div>
      )}
      {props.mode === "fixture" && editing && (
        <form className="mt-4 grid gap-3 rounded-xl bg-slate-50 p-4 dark:bg-slate-950 sm:grid-cols-2" onSubmit={(event) => { event.preventDefault(); props.onUpdate({ equipo_local_slug: editHome, equipo_visitante_slug: editAway, posicion_local: editHomePosition ? Number(editHomePosition) : null, posicion_visitante: editAwayPosition ? Number(editAwayPosition) : null, juego_serie: editSeries, fecha_hora_inicio: new Date(editKickoff).toISOString() }); setEditing(false); }}>
          <label className="text-sm font-bold">Equipo local<input className="mt-1 min-h-10 w-full rounded-lg border px-3 py-2 dark:bg-slate-900" onChange={(event) => setEditHome(event.target.value)} required value={editHome} /></label>
          <label className="text-sm font-bold">Equipo visitante<input className="mt-1 min-h-10 w-full rounded-lg border px-3 py-2 dark:bg-slate-900" onChange={(event) => setEditAway(event.target.value)} required value={editAway} /></label>
          <label className="text-sm font-bold">Posición local<input className="mt-1 min-h-10 w-full rounded-lg border px-3 py-2 dark:bg-slate-900" max={8} min={1} onChange={(event) => setEditHomePosition(event.target.value)} type="number" value={editHomePosition} /></label>
          <label className="text-sm font-bold">Posición visitante<input className="mt-1 min-h-10 w-full rounded-lg border px-3 py-2 dark:bg-slate-900" max={8} min={1} onChange={(event) => setEditAwayPosition(event.target.value)} type="number" value={editAwayPosition} /></label>
          <label className="text-sm font-bold">Juego de serie<select className="mt-1 min-h-10 w-full rounded-lg border px-3 py-2 dark:bg-slate-900" onChange={(event) => setEditSeries(event.target.value as "IDA" | "VUELTA")} value={editSeries}><option value="IDA">Ida</option><option value="VUELTA">Vuelta</option></select></label>
          <label className="text-sm font-bold">Fecha y hora<input className="mt-1 min-h-10 w-full rounded-lg border px-3 py-2 dark:bg-slate-900" onChange={(event) => setEditKickoff(event.target.value)} required type="datetime-local" value={editKickoff} /></label>
          <button className="min-h-11 rounded-xl bg-accent px-4 py-2 font-bold text-on-accent disabled:opacity-50 sm:col-span-2" disabled={isPending || !editKickoff} type="submit">Guardar modificación</button>
        </form>
      )}

      {props.mode === "result" && (
        <>
          {match.estado === "FINALIZADO_RETENIDO" && (
            <div className="mt-4 rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950 dark:border-amber-900 dark:bg-amber-950/50 dark:text-amber-100" role="status">
              <p className="font-extrabold">Resultado retenido · evaluación lista</p>
              <p className="mt-1">Acertantes: {Object.values(match.acertantes_por_negocio).reduce((total, count) => total + count, 0)} en total; el desglose actualizado aparece por establecimiento abajo.</p>
              {Object.values(match.acertantes_por_negocio).reduce((total, count) => total + count, 0) === 0 && (
                <p className="mt-1 font-bold">No hubo acertantes. Puedes enviar para cerrar el partido sin códigos pendientes.</p>
              )}
            </div>
          )}
          {(match.goles_local_final !== null ||
            match.goles_visitante_final !== null) && (
            <p className="mt-4 text-center text-2xl font-black tabular-nums">
              {match.goles_local_final ?? 0} –{" "}
              {match.goles_visitante_final ?? 0}
            </p>
          )}
          {(match.goles_local_tiempo_extra != null || match.penales_local != null) && (
            <p className="mt-1 text-center text-sm font-bold text-slate-600 dark:text-slate-300">
              {match.goles_local_tiempo_extra != null &&
                `Tiempo extra: ${match.goles_local_tiempo_extra} – ${match.goles_visitante_tiempo_extra}`}
              {match.goles_local_tiempo_extra != null && match.penales_local != null && " · "}
              {match.penales_local != null &&
                `Penales: ${match.penales_local} – ${match.penales_visitante}`}
            </p>
          )}

          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {businessOptions.map((business) => (
              <div
                className="flex items-center gap-3 rounded-xl bg-slate-50 p-3 dark:bg-slate-950"
                key={business.slug}
              >
                <img
                  alt={`Logo ${business.label}`}
                  className="h-12 w-12 shrink-0 rounded-lg bg-white object-contain p-1"
                  src={business.logo}
                />
                <p className="text-sm">
                  <strong className="block">{business.label}</strong>
                  {match.acertantes_por_negocio[business.slug] ?? 0}{" "}
                  acertantes ·{" "}
                  {match.codigos_retenidos_por_negocio[business.slug] ?? 0}{" "}
                  códigos retenidos
                </p>
              </div>
            ))}
          </div>

          {canEditResult && (
            <div className="mt-5 grid gap-3 rounded-xl border border-slate-200 p-4 dark:border-slate-800 sm:grid-cols-[1fr_1fr_auto_auto] sm:items-end">
              <label className="text-sm font-bold">
                Marcador local
                <input
                  className="mt-1 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-center text-lg font-black tabular-nums dark:border-slate-700 dark:bg-slate-900"
                  max={99}
                  min={0}
                  onChange={(event) => setLocal(Number(event.target.value))}
                  step={1}
                  type="number"
                  value={local}
                />
              </label>
              <label className="text-sm font-bold">
                Marcador visitante
                <input
                  className="mt-1 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-center text-lg font-black tabular-nums dark:border-slate-700 dark:bg-slate-900"
                  max={99}
                  min={0}
                  onChange={(event) => setVisitor(Number(event.target.value))}
                  step={1}
                  type="number"
                  value={visitor}
                />
              </label>
              <button
                className="min-h-11 rounded-xl bg-accent px-4 py-2.5 text-sm font-extrabold text-on-accent disabled:opacity-50"
                disabled={
                  isPending ||
                  !Number.isInteger(local) ||
                  !Number.isInteger(visitor) ||
                  local < 0 ||
                  local > 99 ||
                  visitor < 0 ||
                  visitor > 99 ||
                  (aggregateTied && extraInvalid) ||
                  (needsPenalties && !penaltiesValid)
                }
                onClick={() =>
                  props.onSaveResult({
                    local,
                    visitor,
                    extraTime:
                      aggregateTied && extraCaptured ? [extraHome!, extraAway!] : null,
                    penalties:
                      needsPenalties && penaltiesValid
                        ? [penaltiesHome!, penaltiesAway!]
                        : null,
                  })
                }
                type="button"
              >
                Guardar y evaluar
              </button>
              {match.estado !== "FINALIZADO_RETENIDO" && (
                <button
                  className="min-h-11 rounded-xl border border-rose-300 px-4 py-2.5 text-sm font-bold text-rose-700 disabled:opacity-50 dark:border-rose-900 dark:text-rose-200"
                  disabled={isPending}
                  onClick={props.onSuspend}
                  type="button"
                >
                  Marcar suspendido
                </button>
              )}
            </div>
          )}
          {canEditResult && isFinalReturn && firstLegReady && (
            <p className="mt-3 text-center text-sm font-bold" role="status">
              Global de la Final (Ida + Vuelta): {homeAggregate} – {awayAggregate}
              {aggregateTied ? " · empate: se habilitan tiempo extra y penales" : ""}
            </p>
          )}
          {canEditResult && isFinalReturn && !firstLegReady && (
            <p className="mt-3 text-sm text-slate-600 dark:text-slate-300" role="note">
              Captura primero el resultado de la Ida de la Final para habilitar
              el desempate por tiempo extra y penales.
            </p>
          )}
          {canEditResult && aggregateTied && (
            <fieldset
              aria-label="Desempate de la Final"
              className="mt-4 grid gap-3 rounded-xl border-2 border-amber-300 bg-amber-50 p-4 text-amber-950 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-50 sm:grid-cols-2"
            >
              <legend className="px-1 text-sm font-extrabold">
                Global empatado {homeAggregate} – {awayAggregate}: la Final se
                define en tiempo extra y, si persiste el empate, en penales
              </legend>
              <label className="text-sm font-bold">
                Tiempo extra local (opcional)
                <input className="mt-1 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-center text-lg font-black tabular-nums disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900" min={0} max={99} onChange={(event) => setExtraLocal(event.target.value)} step={1} type="number" value={extraLocal} />
              </label>
              <label className="text-sm font-bold">
                Tiempo extra visitante (opcional)
                <input className="mt-1 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-center text-lg font-black tabular-nums disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900" min={0} max={99} onChange={(event) => setExtraVisitor(event.target.value)} step={1} type="number" value={extraVisitor} />
              </label>
              <label className="text-sm font-bold">
                Penales local
                <input aria-invalid={penaltiesTie} className="mt-1 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-center text-lg font-black tabular-nums disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900" disabled={!needsPenalties} min={0} max={99} onChange={(event) => setPenaltiesLocal(event.target.value)} step={1} type="number" value={needsPenalties ? penaltiesLocal : ""} />
              </label>
              <label className="text-sm font-bold">
                Penales visitante
                <input aria-invalid={penaltiesTie} className="mt-1 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-center text-lg font-black tabular-nums disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900" disabled={!needsPenalties} min={0} max={99} onChange={(event) => setPenaltiesVisitor(event.target.value)} step={1} type="number" value={needsPenalties ? penaltiesVisitor : ""} />
              </label>
              <p className="text-xs sm:col-span-2" role="status">
                {extraInvalid
                  ? "Captura los goles del tiempo extra de ambos equipos o deja los dos vacíos."
                  : !needsPenalties
                    ? "El tiempo extra define al campeón; no hay tanda de penales."
                    : penaltiesTie
                      ? "Los penales deben ser distintos para definir al campeón."
                      : "Los penales solo desempatan: no cambian el marcador que evalúa los pronósticos."}
              </p>
            </fieldset>
          )}
          {match.estado === "FINALIZADO_RETENIDO" && (
            <button
              className="mt-4 min-h-12 w-full rounded-xl border-2 border-accent px-4 py-3 font-extrabold text-accent disabled:opacity-50 dark:text-slate-100"
              disabled={isPending}
              onClick={props.onSend}
              type="button"
            >
              Enviar códigos
            </button>
          )}
          {match.estado === "FINALIZADO_RETENIDO" && (
            <button
              className="mt-3 min-h-11 w-full rounded-xl border border-rose-300 px-4 py-2 text-sm font-bold text-rose-700 disabled:opacity-50 dark:border-rose-900 dark:text-rose-200"
              disabled={isPending}
              onClick={props.onDelete}
              type="button"
            >
              Eliminar partido del listado
            </button>
          )}
        </>
      )}
    </article>
  );
}

function formatAdminMatchDate(value: string) {
  return new Intl.DateTimeFormat("es-MX", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "America/Mexico_City",
  }).format(new Date(value));
}

function adminMatchStatusLabel(status: string) {
  if (status === "FINALIZADO_RETENIDO") {
    return "Resultado retenido";
  }
  if (status === "CERRADO_ENVIADO") {
    return "Códigos enviados";
  }
  if (status === "SUSPENDIDO") {
    return "Suspendido";
  }
  return "Programado";
}

function roundDisplay(round: LiguillaTipoFase) {
  return round === "CUARTOS_FINAL" ? "Cuartos de Final" : round === "SEMIFINAL" ? "Semifinal" : "Final";
}

function toDatetimeLocal(value: string) {
  const date = new Date(value);
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 16);
}

function RoleCard({
  title,
  icon,
  onClick,
}: {
  title: string;
  icon: "encargado" | "administrador";
  onClick: () => void;
}) {
  return (
    <button
      className="group flex min-h-56 flex-col items-center justify-center rounded-3xl border border-slate-200 bg-white p-7 text-center shadow-card transition hover:-translate-y-1 hover:border-accent focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent dark:border-slate-800 dark:bg-slate-900"
      onClick={onClick}
      type="button"
    >
      <span className="grid h-20 w-20 place-items-center rounded-2xl bg-blue-50 text-blue-800 group-hover:bg-accent group-hover:text-on-accent dark:bg-slate-800 dark:text-blue-200">
        <svg
          aria-hidden="true"
          className="h-11 w-11"
          fill="none"
          stroke="currentColor"
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth="1.8"
          viewBox="0 0 24 24"
        >
          {icon === "encargado" ? (
            <>
              <circle cx="12" cy="8" r="3.5" />
              <path d="M4.5 20a7.5 7.5 0 0 1 15 0" />
            </>
          ) : (
            <>
              <path d="M12 3 19 6v5c0 4.5-2.9 8-7 10-4.1-2-7-5.5-7-10V6l7-3Z" />
              <path d="m9 12 2 2 4-4" />
            </>
          )}
        </svg>
      </span>
      <span className="mt-5 block text-2xl font-black">{title}</span>
      <span className="mt-3 block text-sm font-bold text-accent">
        Ingresar →
      </span>
    </button>
  );
}
