import "fake-indexeddb/auto";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type {
  AdminLiguillaPhase,
  AdminMatch,
  ApiSyncStatus,
  ControlledModeStatus,
  LiguillaTipoFase,
  LiguillaTournament,
} from "../api/types";
import PersonalPage, { AdminMatchCard, ControlledModeSteps, findFirstLeg } from "./PersonalPage";

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.restoreAllMocks();
});

function finalLeg(overrides: Partial<AdminMatch>): AdminMatch {
  return {
    partido_id: "final-vuelta",
    fase_id: "phase-final",
    fase_nombre: "Final",
    tipo_fase: "FINAL",
    juego_serie: "VUELTA",
    equipo_local_slug: "toluca",
    equipo_visitante_slug: "atlas",
    posicion_local: 1,
    posicion_visitante: 2,
    fecha_hora_inicio: "2026-12-20T20:00:00-06:00",
    goles_local_final: null,
    goles_visitante_final: null,
    estado: "PROGRAMADO",
    origen_datos: "MANUAL",
    habilitado_promocion: true,
    acertantes_por_negocio: {},
    codigos_retenidos_por_negocio: {},
    ...overrides,
  };
}

function renderCard(origen: string, firstLeg: AdminMatch, vuelta = finalLeg({ origen_datos: origen })) {
  const onSaveResult = vi.fn();
  render(
    <AdminMatchCard
      firstLeg={findFirstLeg([firstLeg, vuelta], vuelta)}
      isPending={false}
      match={vuelta}
      mode="result"
      onDelete={vi.fn()}
      onSaveResult={onSaveResult}
      onSend={vi.fn()}
      onSuspend={vi.fn()}
    />,
  );
  return onSaveResult;
}

describe.each(["MANUAL", "AUTOMATICO"])("Final empatada en modo %s", (origen) => {
  it("habilita los penales al instante, sin guardar ni recargar", () => {
    // Ida sin invertir la localía (captura manual): Toluca 1-1 Atlas.
    const ida = finalLeg({
      partido_id: "final-ida",
      juego_serie: "IDA",
      origen_datos: origen,
      goles_local_final: 1,
      goles_visitante_final: 1,
      estado: "FINALIZADO_RETENIDO",
    });
    const onSaveResult = renderCard(origen, ida);

    // Vuelta 0-0 por defecto: global 1-1 → aparecen los penales.
    const tiebreak = screen.getByRole("group", { name: "Desempate de la Final" });
    const penaltiesHome = within(tiebreak).getByLabelText("Penales local") as HTMLInputElement;
    const penaltiesAway = within(tiebreak).getByLabelText("Penales visitante") as HTMLInputElement;
    expect(penaltiesHome.disabled).toBe(false);
    expect(screen.getByText(/Global de la Final \(Ida \+ Vuelta\): 1 – 1/)).toBeTruthy();

    // Al romper el empate desaparecen; al volver a empatar regresan.
    fireEvent.change(screen.getByLabelText("Marcador local"), { target: { value: "1" } });
    expect(screen.queryByRole("group", { name: "Desempate de la Final" })).toBeNull();
    fireEvent.change(screen.getByLabelText("Marcador local"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("Marcador visitante"), { target: { value: "2" } });
    expect(screen.getByText(/Global de la Final \(Ida \+ Vuelta\): 3 – 3/)).toBeTruthy();

    const save = screen.getByRole("button", { name: "Guardar y evaluar" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true); // empate sin penales: no hay ganador por tabla
    const group = screen.getByRole("group", { name: "Desempate de la Final" });
    fireEvent.change(within(group).getByLabelText("Penales local"), { target: { value: "4" } });
    fireEvent.change(within(group).getByLabelText("Penales visitante"), { target: { value: "4" } });
    expect(save.disabled).toBe(true); // penales distintos obligatorios
    fireEvent.change(within(group).getByLabelText("Penales visitante"), { target: { value: "5" } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    expect(onSaveResult).toHaveBeenCalledWith({
      local: 2,
      visitor: 2,
      extraTime: null,
      penalties: [4, 5],
    });
    expect(penaltiesAway).toBeTruthy();
  });
});

it("detecta la Ida con localía invertida y orienta el global por club", () => {
  const ida = finalLeg({
    partido_id: "final-ida",
    juego_serie: "IDA",
    equipo_local_slug: "atlas",
    equipo_visitante_slug: "toluca",
    goles_local_final: 2,
    goles_visitante_final: 0,
    estado: "CERRADO_ENVIADO",
    origen_datos: "AUTOMATICO",
  });
  renderCard("AUTOMATICO", ida);
  // Toluca 0 + 0, Atlas 2 + 0.
  expect(screen.getByText(/Global de la Final \(Ida \+ Vuelta\): 0 – 2/)).toBeTruthy();
  expect(screen.queryByRole("group", { name: "Desempate de la Final" })).toBeNull();
  fireEvent.change(screen.getByLabelText("Marcador local"), { target: { value: "2" } });
  expect(screen.getByRole("group", { name: "Desempate de la Final" })).toBeTruthy();
});

describe("Pasos del modo controlado", () => {
  const status = (overrides: Partial<ControlledModeStatus>): ControlledModeStatus => ({
    torneo: "Prueba controlada 24/12/2026 10:00",
    ronda_activa: "CUARTOS_FINAL",
    es_controlada: true,
    mezcla_origenes: false,
    rondas: [
      { tipo_fase: "CUARTOS_FINAL", partidos: 8, con_resultado: 8 },
      { tipo_fase: "SEMIFINAL", partidos: 0, con_resultado: 0 },
      { tipo_fase: "FINAL", partidos: 0, con_resultado: 0 },
    ],
    siguiente_paso: "SEMIFINAL",
    puede_avanzar: true,
    motivo: null,
    campeon_slug: null,
    ...overrides,
  });

  it("habilita Semifinales solo con los 8 resultados de Cuartos", () => {
    const onAdvance = vi.fn();
    const { rerender } = render(
      <ControlledModeSteps isAdvancing={false} isBusy={false} onAdvance={onAdvance} status={status({})} />,
    );
    const semis = screen.getByRole("button", { name: "Avanzar / Generar Semifinales (modo controlado)" }) as HTMLButtonElement;
    const final = screen.getByRole("button", { name: "Avanzar / Generar Final (modo controlado)" }) as HTMLButtonElement;
    expect(semis.disabled).toBe(false);
    expect(final.disabled).toBe(true);
    expect(screen.getByText("Cuartos de Final: 8/8 con resultado")).toBeTruthy();
    fireEvent.click(semis);
    expect(onAdvance).toHaveBeenCalledTimes(1);

    rerender(
      <ControlledModeSteps
        isAdvancing={false}
        isBusy={false}
        onAdvance={onAdvance}
        status={status({ puede_avanzar: false, motivo: "Faltan 3 resultado(s) de Cuartos de Final para generar las Semifinales." })}
      />,
    );
    expect((screen.getByRole("button", { name: "Avanzar / Generar Semifinales (modo controlado)" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/Faltan 3 resultado/)).toBeTruthy();

    rerender(
      <ControlledModeSteps
        isAdvancing={false}
        isBusy={false}
        onAdvance={onAdvance}
        status={status({
          siguiente_paso: "FINAL",
          rondas: [
            { tipo_fase: "CUARTOS_FINAL", partidos: 8, con_resultado: 8 },
            { tipo_fase: "SEMIFINAL", partidos: 4, con_resultado: 4 },
            { tipo_fase: "FINAL", partidos: 0, con_resultado: 0 },
          ],
        })}
      />,
    );
    expect((screen.getByRole("button", { name: "Avanzar / Generar Semifinales (modo controlado)" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Avanzar / Generar Final (modo controlado)" }) as HTMLButtonElement).disabled).toBe(false);
  });
});

function phase(kind: LiguillaTipoFase, order: number, active: boolean): AdminLiguillaPhase {
  return {
    fase_id: `phase-${kind}`,
    nombre: kind,
    torneo: "liguilla test",
    orden: order,
    tipo_fase: kind,
    es_promocional: true,
    activa: active,
    cantidad_partidos: kind === "CUARTOS_FINAL" ? 22 : 0,
  };
}

function syncStatus(overrides: Partial<ApiSyncStatus> = {}): ApiSyncStatus {
  return {
    estado: "SIN_EJECUCIONES",
    proveedor_estado: "FALTA_URL",
    proveedor_configurado: false,
    api_key_configurada: false,
    ultima_sincronizacion: null,
    importados: 0,
    actualizados: 0,
    omitidos: 0,
    procesados: 0,
    detalle: null,
    bitacora: [],
    modo_prueba: false,
    ...overrides,
  };
}

function renderAdmin() {
  sessionStorage.setItem(
    "predicciones-staff-session",
    JSON.stringify({ access_token: "admin-token", token_type: "bearer", rol: "ADMINISTRADOR", negocio_id: null }),
  );
  const activeTournament: LiguillaTournament = {
    torneo_id: "t-active",
    nombre: "liguilla test",
    ronda_activa: "CUARTOS_FINAL",
    fases: [phase("CUARTOS_FINAL", 1, true), phase("SEMIFINAL", 2, false), phase("FINAL", 3, false)],
  };
  vi.spyOn(api, "getLiguillaTournaments").mockResolvedValue([activeTournament]);
  vi.spyOn(api, "getAdminBusinesses").mockResolvedValue([]);
  vi.spyOn(api, "getAdminMatches").mockResolvedValue([]);
  vi.spyOn(api, "getActiveLiguillaPhase").mockResolvedValue(activeTournament.fases[0]);
  vi.spyOn(api, "getApiSyncStatus").mockResolvedValue(syncStatus());
  vi.spyOn(api, "getControlledModeStatus").mockResolvedValue({
    torneo: "liguilla test",
    ronda_activa: "CUARTOS_FINAL",
    es_controlada: false,
    mezcla_origenes: true,
    rondas: [],
    siguiente_paso: "CUARTOS_FINAL",
    puede_avanzar: false,
    motivo: "La Liguilla activa mezcla partidos simulados con partidos manuales o reales.",
    campeon_slug: null,
  });
  vi.spyOn(api, "getLiguillaTournamentSummary").mockResolvedValue({
    torneo_id: "t-active",
    nombre: "liguilla test",
    rondas: [
      { ...phase("CUARTOS_FINAL", 1, true), partidos_programados: 22, partidos_finalizados: 0, pronosticos: 5, recompensas: 2 },
      { ...phase("SEMIFINAL", 2, false), partidos_programados: 0, partidos_finalizados: 0, pronosticos: 0, recompensas: 0 },
    ],
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <PersonalPage />
    </QueryClientProvider>,
  );
}

describe("Panel del administrador", () => {
  it("permite eliminar la Liguilla activa tras ver qué se borra y confirmar", async () => {
    renderAdmin();
    const remove = vi.spyOn(api, "deleteLiguillaTournament").mockResolvedValue({
      torneo: "liguilla test",
      fases_eliminadas: 3,
      partidos_eliminados: 22,
      pronosticos_eliminados: 5,
      codigos_eliminados: 2,
      era_activa: true,
    });

    fireEvent.click(await screen.findByRole("button", { name: "Eliminar Liguilla activa" }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/22 partido\(s\), 5 pronóstico\(s\) y 2 código\(s\)/)).toBeTruthy();
    const confirm = within(dialog).getByRole("button", { name: "Eliminar Liguilla activa" }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.click(within(dialog).getByRole("checkbox"));
    expect(confirm.disabled).toBe(false);
    fireEvent.click(confirm);

    await waitFor(() => expect(remove).toHaveBeenCalledWith("admin-token", "t-active", true));
    expect(await screen.findByText(/No queda ninguna Liguilla activa/)).toBeTruthy();
  });

  it("pide elegir Liguilla dedicada o limpieza antes de mezclar el modo controlado", async () => {
    renderAdmin();
    const sync = vi.spyOn(api, "syncApiMatches")
      .mockResolvedValueOnce(syncStatus({
        estado: "REQUIERE_CONFIRMACION",
        modo_prueba: true,
        conflicto: {
          torneo: "liguilla test",
          partidos_manuales: 14,
          partidos_automaticos: 0,
          partidos_controlados_en_uso: 8,
          pronosticos: 5,
          codigos: 2,
        },
      }))
      .mockResolvedValueOnce(syncStatus({ estado: "EXITO_PRUEBA", modo_prueba: true, importados: 8, detalle: "Se creó la Liguilla de prueba dedicada." }));

    expect(await screen.findByText(/mezcla partidos simulados/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Probar modo controlado" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("14 partido(s) manual(es)")).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Crear Liguilla de prueba dedicada" }));
    await waitFor(() =>
      expect(sync).toHaveBeenLastCalledWith("admin-token", true, "CREAR_LIGUILLA_PRUEBA"),
    );
    expect(await screen.findByText(/8 importado\(s\)/)).toBeTruthy();
  });

  it("limpia la caché local y, si se confirma, purga los datos de prueba", async () => {
    renderAdmin();
    const purge = vi.spyOn(api, "purgeTestData").mockResolvedValue({
      liguillas_eliminadas: 1,
      partidos_eliminados: 22,
      pronosticos_eliminados: 5,
      codigos_eliminados: 2,
    });
    fireEvent.click(await screen.findByRole("button", { name: "Limpiar datos de prueba y caché local" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("checkbox"));
    fireEvent.click(within(dialog).getByRole("button", { name: "Limpiar ahora" }));
    await waitFor(() => expect(purge).toHaveBeenCalledWith("admin-token"));
    expect(await screen.findByText(/Datos de prueba purgados: 1 Liguilla\(s\), 22 partido\(s\)/)).toBeTruthy();
  });
});
