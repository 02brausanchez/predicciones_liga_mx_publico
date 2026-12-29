export interface BusinessState {
  negocio_slug: string;
  nombre: string;
  logo_filename: string;
  hora_inicio_participacion: string;
  hora_fin_participacion: string;
  compra_minima: string;
  descripcion_premio: string;
  habilitado_manual: boolean;
  abierto: boolean;
  acepto_reglas: boolean;
}

export interface CurrentPrediction {
  pronostico_id: string;
  goles_local: number;
  goles_visitante: number;
}

export interface Match {
  partido_id: string;
  fase_id: string;
  tipo_fase: LiguillaTipoFase | null;
  fase_nombre: string;
  juego_serie: "IDA" | "VUELTA";
  equipo_local_slug: string;
  equipo_visitante_slug: string;
  posicion_local: number | null;
  posicion_visitante: number | null;
  fecha_hora_inicio: string;
  fecha_cierre_pronosticos: string;
  segundos_para_cierre: number;
  estado: string;
  habilitado_promocion: boolean;
  pronostico_actual: CurrentPrediction | null;
}

export interface HistoryItem {
  pronostico_id: string;
  partido_id: string;
  tipo_fase: LiguillaTipoFase | null;
  fase_nombre: string;
  juego_serie: "IDA" | "VUELTA";
  equipo_local_slug: string;
  equipo_visitante_slug: string;
  goles_local: number;
  goles_visitante: number;
  goles_local_final?: number | null;
  goles_visitante_final?: number | null;
  acertado: boolean | null;
  estado_partido: string;
  fecha_hora_inicio: string;
}

export interface Rewards {
  negocio_slug: string;
  compra_minima: string;
  descripcion_premio: string;
  codigo: string | null;
  estado_codigo: string | null;
  fecha_vencimiento: string | null;
  recompensas?: {
    codigo: string;
    estado_codigo: string;
    fecha_vencimiento: string | null;
    partido_id: string | null;
    fase_id: string;
    tipo_fase: LiguillaTipoFase | null;
    ronda: string;
    fecha: string | null;
    equipo_local_slug: string | null;
    equipo_visitante_slug: string | null;
    partido: string;
  }[];
  acierto_retenido?: {
    equipo_local_slug: string;
    equipo_visitante_slug: string;
    ronda: string;
    partido_id: string;
  } | null;
  /** Una entrada por ronda con código; `codigo` solo llega si está vigente. */
  rondas?: RewardRound[];
}

export interface RewardRound {
  fase_id: string;
  tipo_fase: LiguillaTipoFase | null;
  ronda: string;
  orden_fase: number;
  estado_codigo: "RETENIDO" | "VALIDO" | "RECLAMADO" | "VENCIDO";
  codigo: string | null;
  fecha_vencimiento: string | null;
  fecha_reclamo: string | null;
  partido_id: string | null;
  partido: string;
  equipo_local_slug: string | null;
  equipo_visitante_slug: string | null;
  juego_serie: "IDA" | "VUELTA" | null;
  fecha: string | null;
}

export interface LoginResponse {
  access_token: string;
  token_type: "bearer";
  rol: "ENCARGADO" | "ADMINISTRADOR";
  negocio_id: string | null;
}

export interface AdminMatch {
  partido_id: string;
  fase_id: string;
  fase_nombre: string;
  juego_serie: "IDA" | "VUELTA";
  equipo_local_slug: string;
  equipo_visitante_slug: string;
  posicion_local: number | null;
  posicion_visitante: number | null;
  fecha_hora_inicio: string;
  goles_local_final: number | null;
  goles_visitante_final: number | null;
  estado: string;
  origen_datos: string;
  habilitado_promocion: boolean;
  acertantes_por_negocio: Record<string, number>;
  codigos_retenidos_por_negocio: Record<string, number>;
  tipo_fase?: LiguillaTipoFase | null;
  tiempo_extra?: boolean | null;
  goles_local_tiempo_extra?: number | null;
  goles_visitante_tiempo_extra?: number | null;
  penales_local?: number | null;
  penales_visitante?: number | null;
}

export interface AdminBusiness {
  negocio_slug: string;
  nombre: string;
  habilitado_manual: boolean;
  estado_operativo: "ABIERTO" | "CERRADO" | "DESHABILITADO_MANUALMENTE";
}

export interface ApiSyncStatus {
  estado: string;
  proveedor_estado: string;
  proveedor_configurado: boolean;
  api_key_configurada: boolean;
  ultima_sincronizacion: string | null;
  importados: number;
  actualizados: number;
  omitidos: number;
  procesados: number;
  detalle: string | null;
  bitacora: string[];
  modo_prueba: boolean;
  /** Solo con estado REQUIERE_CONFIRMACION: el modo controlado no mezcla orígenes. */
  conflicto?: ControlledConflict | null;
}

export type ControlledStrategy = "CREAR_LIGUILLA_PRUEBA" | "LIMPIAR_LIGUILLA";

export interface ControlledConflict {
  torneo: string;
  partidos_manuales: number;
  partidos_automaticos: number;
  partidos_controlados_en_uso: number;
  pronosticos: number;
  codigos: number;
}

export interface ControlledModeStatus {
  torneo: string | null;
  ronda_activa: string | null;
  es_controlada: boolean;
  mezcla_origenes: boolean;
  rondas: { tipo_fase: LiguillaTipoFase; partidos: number; con_resultado: number }[];
  siguiente_paso: LiguillaTipoFase | null;
  puede_avanzar: boolean;
  motivo: string | null;
  campeon_slug: string | null;
}

export interface PurgeTestDataResult {
  liguillas_eliminadas: number;
  partidos_eliminados: number;
  pronosticos_eliminados: number;
  codigos_eliminados: number;
}

export interface StaffContext {
  torneo_id: string | null;
  torneo: string | null;
  fase_activa_id: string | null;
  ronda_activa: LiguillaTipoFase | null;
}

export interface PushTestResult {
  estado: string;
  intentados: number;
  enviados: number;
  fallidos: number;
  detalle: string | null;
  errores: { suscripcion_id: string; detalle: string }[];
}

export type LiguillaTipoFase = "CUARTOS_FINAL" | "SEMIFINAL" | "FINAL";

export interface ActiveLiguillaPhase {
  fase_id: string;
  nombre: string;
  torneo: string;
  orden: number;
  tipo_fase: LiguillaTipoFase | null;
  es_promocional: boolean;
  activa: boolean;
}

export interface AdminLiguillaPhase extends ActiveLiguillaPhase {
  cantidad_partidos: number;
}

export interface DeletedAdminMatch {
  partido_id: string;
  eliminado: boolean;
  codigos_preservados: number;
}

export interface DeletedLiguillaTournament {
  torneo: string;
  fases_eliminadas: number;
  partidos_eliminados: number;
  pronosticos_eliminados?: number;
  codigos_eliminados?: number;
  era_activa?: boolean;
}

export interface BracketMatch {
  partido_id: string;
  fase_id: string;
  fase_nombre: string;
  tipo_fase: LiguillaTipoFase | null;
  orden_fase: number;
  juego_serie: "IDA" | "VUELTA";
  equipo_local_slug: string;
  equipo_visitante_slug: string;
  posicion_local: number | null;
  posicion_visitante: number | null;
  fecha_hora_inicio: string;
  goles_local_final: number | null;
  goles_visitante_final: number | null;
  estado: string;
  tiempo_extra?: boolean | null;
  goles_local_tiempo_extra?: number | null;
  goles_visitante_tiempo_extra?: number | null;
  penales_local?: number | null;
  penales_visitante?: number | null;
}

export interface LiguillaBracket {
  torneo: string | null;
  partidos: BracketMatch[];
  enfrentamientos: {
    fase_id: string;
    tipo_fase: LiguillaTipoFase | null;
    fase_nombre: string;
    orden_fase: number;
    equipo_a_slug: string;
    equipo_b_slug: string;
    ida: BracketMatch | null;
    vuelta: BracketMatch | null;
    marcador_global: {
      equipo_a_slug: string;
      equipo_b_slug: string;
      goles_equipo_a: number | null;
      goles_equipo_b: number | null;
    };
    posicion_equipo_a?: number | null;
    posicion_equipo_b?: number | null;
    /** Club que avanza (global o, en Cuartos/Semifinal, mejor posición). */
    clasificado_slug?: string | null;
    /** Penales de la Final por club (no se suman al global). */
    penales_equipo_a?: number | null;
    penales_equipo_b?: number | null;
    definido_por?: "GLOBAL" | "POSICION" | "TIEMPO_EXTRA" | "PENALES" | null;
  }[];
  campeon_slug?: string | null;
}

export interface LiguillaTournament {
  torneo_id: string;
  nombre: string;
  ronda_activa: LiguillaTipoFase | null;
  fases: AdminLiguillaPhase[];
}

export interface LiguillaTournamentSummary {
  torneo_id: string;
  nombre: string;
  rondas: (AdminLiguillaPhase & {
    partidos_programados: number;
    partidos_finalizados: number;
    pronosticos: number;
    recompensas: number;
  })[];
}

export type RewardCodeStatus =
  | "VALIDO"
  | "RECLAMADO"
  | "VENCIDO"
  | "NO_VALIDO";

export interface StaffRewardCode {
  codigo: string;
  estado: RewardCodeStatus;
  descripcion_premio: string;
  compra_minima: string;
  fecha_vencimiento: string | null;
  fecha_reclamo: string | null;
  ronda?: string | null;
  tipo_fase?: LiguillaTipoFase | null;
  partido?: string | null;
  equipo_local_slug?: string | null;
  equipo_visitante_slug?: string | null;
  juego_serie?: "IDA" | "VUELTA" | null;
  fecha_partido?: string | null;
  partido_id?: string | null;
  fase_id?: string | null;
}

export interface StaffWinner {
  participante_id: string;
  codigos: StaffRewardCode[];
}

export interface PendingRedemption {
  evento_canje_id: string;
  codigo: string;
  fecha_local: string;
  negocio_slug: string;
}

export interface OfflineRedemptionResult {
  evento_canje_id: string;
  codigo: string;
  resultado: "CONFIRMADO" | "CONFLICTO";
  estado_codigo: RewardCodeStatus;
  fecha_reclamo: string | null;
  idempotente: boolean;
}
