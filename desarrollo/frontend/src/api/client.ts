import type {
  BusinessState,
  HistoryItem,
  LoginResponse,
  Match,
  Rewards,
  AdminMatch,
  AdminBusiness,
  AdminLiguillaPhase,
  ActiveLiguillaPhase,
  DeletedAdminMatch,
  DeletedLiguillaTournament,
  LiguillaBracket,
  LiguillaTipoFase,
  LiguillaTournament,
  LiguillaTournamentSummary,
  OfflineRedemptionResult,
  PendingRedemption,
  StaffRewardCode,
  StaffWinner,
  ApiSyncStatus,
  ControlledModeStatus,
  ControlledStrategy,
  PurgeTestDataResult,
  PushTestResult,
  StaffContext,
} from "./types";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "";
export const STAFF_SESSION_EXPIRED_EVENT = "predicciones:staff-session-expired";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(
  path: string,
  options: {
    method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
    browserToken?: string;
    accessToken?: string;
    body?: unknown;
  } = {},
): Promise<T> {
  const headers = new Headers({ Accept: "application/json" });
  if (options.browserToken) {
    headers.set("X-Browser-Token", options.browserToken);
  }
  if (options.accessToken) {
    headers.set("Authorization", `Bearer ${options.accessToken}`);
  }
  if (options.body !== undefined) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: options.method ?? "GET",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as
      | { detail?: string }
      | null;
    if (response.status === 401 && options.accessToken) {
      window.dispatchEvent(new Event(STAFF_SESSION_EXPIRED_EVENT));
    }
    throw new ApiError(
      body?.detail ?? "No fue posible completar la solicitud.",
      response.status,
    );
  }
  return (await response.json()) as T;
}

const publicPath = (slug: string, suffix: string) =>
  `/api/v1/publico/${encodeURIComponent(slug)}/${suffix}`;
const roundLabel = (round: LiguillaTipoFase) => ({
  CUARTOS_FINAL: "Cuartos de Final",
  SEMIFINAL: "Semifinal",
  FINAL: "Final",
})[round];
const adminMatchScope = (tournamentId?: string, round?: LiguillaTipoFase) => {
  const params = new URLSearchParams();
  if (tournamentId) params.set("torneo_id", tournamentId);
  if (round) params.set("tipo_fase", round);
  const query = params.toString();
  return query ? `?${query}` : "";
};
const adminMatchPath = (
  matchId: string,
  tournamentId?: string,
  round?: LiguillaTipoFase,
) => `/api/v1/admin/partidos/${encodeURIComponent(matchId)}${adminMatchScope(tournamentId, round)}`;
const adminMatchActionPath = (
  matchId: string,
  action: string,
  tournamentId?: string,
  round?: LiguillaTipoFase,
) => `/api/v1/admin/partidos/${encodeURIComponent(matchId)}/${action}${adminMatchScope(tournamentId, round)}`;

export const api = {
  getBusinessState(slug: string, browserToken: string) {
    return request<BusinessState>(publicPath(slug, "estado"), { browserToken });
  },
  acceptRules(slug: string, browserToken: string) {
    return request<{ participante_id: string; acepto_reglas: boolean }>(
      publicPath(slug, "aceptar-reglas"),
      { method: "POST", browserToken },
    );
  },
  getMatches(slug: string, browserToken: string) {
    return request<Match[]>(publicPath(slug, "partidos"), { browserToken });
  },
  getLiguillaBracket(slug: string, browserToken: string, series?: "IDA" | "VUELTA") {
    return request<LiguillaBracket>(`${publicPath(slug, "liguilla")}${series ? `?juego_serie=${series}` : ""}`, {
      browserToken,
    });
  },
  savePrediction(
    slug: string,
    browserToken: string,
    matchId: string,
    score: { goles_local: number; goles_visitante: number },
  ) {
    return request(publicPath(slug, `pronosticos/${matchId}`), {
      method: "PUT",
      browserToken,
      body: score,
    });
  },
  getHistory(slug: string, browserToken: string, round?: LiguillaTipoFase) {
    return request<{ pronosticos: HistoryItem[] }>(
      `${publicPath(slug, "historial")}${round ? `?ronda=${round}` : ""}`,
      { browserToken },
    );
  },
  clearResolvedHistory(slug: string, browserToken: string) {
    return request<{ pronosticos_ocultos: number }>(
      publicPath(slug, "historial"),
      { method: "DELETE", browserToken },
    );
  },
  getRewards(slug: string, browserToken: string) {
    return request<Rewards>(publicPath(slug, "recompensas"), {
      browserToken,
    });
  },
  login(credentials: {
    rol: "ENCARGADO" | "ADMINISTRADOR";
    negocio_slug?: string;
    pin?: string;
    password?: string;
  }) {
    return request<LoginResponse>("/api/v1/personal/login", {
      method: "POST",
      body: credentials,
    });
  },
  getAdminMatches(
    accessToken: string,
    tournamentId?: string,
    round?: LiguillaTipoFase,
    series?: "IDA" | "VUELTA",
  ) {
    const params = new URLSearchParams(adminMatchScope(tournamentId, round).slice(1));
    if (series) params.set("juego_serie", series);
    const query = params.toString();
    return request<AdminMatch[]>(`/api/v1/admin/partidos${query ? `?${query}` : ""}`, { accessToken });
  },
  getActiveLiguillaPhase(accessToken: string) {
    return request<ActiveLiguillaPhase | null>("/api/v1/admin/fases/activa", {
      accessToken,
    });
  },
  getAdminLiguillaPhases(accessToken: string) {
    return request<AdminLiguillaPhase[]>("/api/v1/admin/liguilla/fases", {
      accessToken,
    });
  },
  deleteAdminLiguillaPhase(accessToken: string, phaseId: string) {
    return request<DeletedLiguillaTournament>(
      `/api/v1/admin/liguilla/fases/${encodeURIComponent(phaseId)}`,
      { method: "DELETE", accessToken },
    );
  },
  activateLiguillaPhase(
    accessToken: string,
    phase: { nombre: string; tipo_fase: LiguillaTipoFase },
  ) {
    return request<ActiveLiguillaPhase>("/api/v1/admin/fases/activar", {
      method: "POST",
      accessToken,
      body: phase,
    });
  },
  getAdminBusinesses(accessToken: string) {
    return request<AdminBusiness[]>("/api/v1/admin/negocios", { accessToken });
  },
  getApiSyncStatus(accessToken: string) {
    return request<ApiSyncStatus>("/api/v1/admin/estado-api", { accessToken });
  },
  syncApiMatches(
    accessToken: string,
    modoPrueba = false,
    estrategia: ControlledStrategy | null = null,
  ) {
    return request<ApiSyncStatus>("/api/v1/admin/sincronizar-api", {
      method: "POST",
      accessToken,
      body: estrategia
        ? { modo_prueba: modoPrueba, estrategia }
        : { modo_prueba: modoPrueba },
    });
  },
  getControlledModeStatus(accessToken: string) {
    return request<ControlledModeStatus>("/api/v1/admin/modo-controlado/estado", {
      accessToken,
    });
  },
  advanceControlledMode(accessToken: string) {
    return request<ApiSyncStatus>("/api/v1/admin/modo-controlado/avanzar", {
      method: "POST",
      accessToken,
    });
  },
  purgeTestData(accessToken: string) {
    return request<PurgeTestDataResult>("/api/v1/admin/pruebas/purgar", {
      method: "POST",
      accessToken,
      body: { confirmar: true },
    });
  },
  sendTestPush(accessToken: string) {
    return request<PushTestResult>("/api/v1/admin/notificaciones/prueba", {
      method: "POST",
      accessToken,
    });
  },
  setBusinessAvailability(
    accessToken: string,
    slug: string,
    enabled: boolean,
  ) {
    return request<AdminBusiness>(
      `/api/v1/admin/negocios/${encodeURIComponent(slug)}/disponibilidad`,
      {
        method: "PATCH",
        accessToken,
        body: { habilitado_manual: enabled },
      },
    );
  },
  toggleAdminMatch(accessToken: string, matchId: string, enabled: boolean, tournamentId?: string, round?: LiguillaTipoFase) {
    return request<AdminMatch>(adminMatchActionPath(matchId, "habilitar", tournamentId, round), {
      method: "PATCH",
      accessToken,
      body: { habilitado_promocion: enabled },
    });
  },
  createManualMatch(
    accessToken: string,
    match: {
      equipo_local_slug: string;
      equipo_visitante_slug: string;
      juego_serie?: "IDA" | "VUELTA";
      fecha_hora_inicio: string;
      habilitado_promocion?: boolean;
      posicion_local?: number;
      posicion_visitante?: number;
      fase_id?: string;
    },
  ) {
    return request<AdminMatch>("/api/v1/admin/partidos/manual", {
      method: "POST",
      accessToken,
      body: match,
    });
  },
  deleteAdminMatch(accessToken: string, matchId: string, tournamentId?: string, round?: LiguillaTipoFase) {
    return request<DeletedAdminMatch>(
      adminMatchPath(matchId, tournamentId, round),
      { method: "DELETE", accessToken },
    );
  },
  updateAdminMatch(
    accessToken: string,
    matchId: string,
    tournamentId: string | undefined,
    round: LiguillaTipoFase | undefined,
    update: {
      equipo_local_slug?: string;
      equipo_visitante_slug?: string;
      posicion_local?: number | null;
      posicion_visitante?: number | null;
      juego_serie?: "IDA" | "VUELTA";
      fecha_hora_inicio?: string;
      fase_id?: string;
    },
  ) {
    return request<AdminMatch>(adminMatchPath(matchId, tournamentId, round), {
      method: "PUT",
      accessToken,
      body: update,
    });
  },
  getLiguillaTournaments(accessToken: string) {
    return request<LiguillaTournament[]>("/api/v1/admin/liguilla/torneos", { accessToken });
  },
  createLiguillaTournament(accessToken: string, name: string) {
    return request<LiguillaTournament>("/api/v1/admin/liguilla/torneos", {
      method: "POST", accessToken, body: { nombre: name },
    });
  },
  getLiguillaTournamentSummary(accessToken: string, tournamentId: string) {
    return request<LiguillaTournamentSummary>(
      `/api/v1/admin/liguilla/torneos/${encodeURIComponent(tournamentId)}/resumen`,
      { accessToken },
    );
  },
  deleteLiguillaTournament(
    accessToken: string,
    tournamentId: string,
    includeActive = false,
  ) {
    return request<DeletedLiguillaTournament>(
      `/api/v1/admin/liguilla/torneos/${encodeURIComponent(tournamentId)}${includeActive ? "?incluir_activa=true" : ""}`,
      { method: "DELETE", accessToken },
    );
  },
  activateTournamentRound(accessToken: string, tournamentId: string, round: LiguillaTipoFase) {
    return request<ActiveLiguillaPhase>(
      `/api/v1/admin/liguilla/torneos/${encodeURIComponent(tournamentId)}/activar-ronda`,
      { method: "POST", accessToken, body: { nombre: roundLabel(round), tipo_fase: round } },
    );
  },
  updateAdminResult(
    accessToken: string,
    matchId: string,
    tournamentId: string | undefined,
    round: LiguillaTipoFase | undefined,
    result:
      | {
          estado: "FINALIZADO_RETENIDO";
          goles_local_final: number;
          goles_visitante_final: number;
          goles_local_tiempo_extra?: number | null;
          goles_visitante_tiempo_extra?: number | null;
          penales_local?: number | null;
          penales_visitante?: number | null;
        }
      | { estado: "SUSPENDIDO" },
  ) {
    return request<AdminMatch>(adminMatchActionPath(matchId, "resultado", tournamentId, round), {
      method: "PUT",
      accessToken,
      body: result,
    });
  },
  sendRewardCodes(accessToken: string, matchId: string, tournamentId?: string, round?: LiguillaTipoFase) {
    return request<{ partido_id: string; codigos_liberados: number; estado: string }>(
      adminMatchActionPath(matchId, "enviar-codigos", tournamentId, round),
      { method: "POST", accessToken },
    );
  },
  subscribePush(
    slug: string,
    browserToken: string,
    subscription: { endpoint: string; keys: { p256dh: string; auth: string } },
  ) {
    return request<{ suscrito: boolean }>(
      publicPath(slug, "push/suscribir"),
      { method: "POST", browserToken, body: subscription },
    );
  },
  getStaffContext(accessToken: string) {
    return request<StaffContext>("/api/v1/personal/contexto", { accessToken });
  },
  getStaffCodes(accessToken: string) {
    return request<StaffWinner[]>("/api/v1/personal/codigos", { accessToken });
  },
  getOfflineStaffCodes(accessToken: string) {
    return request<StaffWinner[]>("/api/v1/personal/codigos/offline", {
      accessToken,
    });
  },
  validateStaffCode(accessToken: string, codigo: string) {
    return request<StaffRewardCode>("/api/v1/personal/codigos/validar", {
      method: "POST",
      accessToken,
      body: { codigo },
    });
  },
  redeemStaffCode(accessToken: string, codigo: string) {
    return request<{ codigo: string; estado: "RECLAMADO"; fecha_reclamo: string }>(
      `/api/v1/personal/codigos/${encodeURIComponent(codigo)}/canjear`,
      { method: "POST", accessToken },
    );
  },
  syncOfflineRedemptions(
    accessToken: string,
    eventos: PendingRedemption[],
  ) {
    return request<{ resultados: OfflineRedemptionResult[] }>(
      "/api/v1/personal/codigos/sincronizar-offline",
      { method: "POST", accessToken, body: { eventos } },
    );
  },
};
