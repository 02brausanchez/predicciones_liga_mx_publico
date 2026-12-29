import "fake-indexeddb/auto";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { StaffRewardCode, StaffWinner } from "../api/types";
import {
  addPendingRedemption,
  clearOfflineStorage,
  getCachedCodes,
  getPendingRedemptions,
  getTournamentScope,
  replaceCachedCodes,
  syncTournamentScope,
} from "../services/offlineStorage";
import PersonalPage from "./PersonalPage";

afterEach(async () => {
  cleanup();
  sessionStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  await clearOfflineStorage({ includePendingRedemptions: true });
});

function winnerWithCode(codigo: string): StaffWinner[] {
  return [
    {
      participante_id: "participant-1",
      codigos: [
        {
          codigo,
          estado: "VALIDO",
          descripcion_premio: "2 paletas",
          compra_minima: "50.00",
          fecha_vencimiento: "2026-12-27T12:00:00-06:00",
          fecha_reclamo: null,
          ronda: "Cuartos de Final",
          tipo_fase: "CUARTOS_FINAL",
          partido: "Chivas Guadalajara vs Pachuca",
          equipo_local_slug: "cd-guadalajara",
          equipo_visitante_slug: "pachuca",
          juego_serie: "IDA",
          fecha_partido: "2026-12-19T17:30:00-06:00",
          partido_id: "match-1",
          fase_id: "phase-1",
        },
      ],
    },
  ];
}

function renderAsEncargado() {
  sessionStorage.setItem(
    "predicciones-staff-session",
    JSON.stringify({
      access_token: "staff-token",
      token_type: "bearer",
      rol: "ENCARGADO",
      negocio_id: "business-1",
      negocio_slug: "los-peques",
    }),
  );
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <PersonalPage />
    </QueryClientProvider>,
  );
}

function setOnline(value: boolean) {
  Object.defineProperty(window.navigator, "onLine", {
    configurable: true,
    value,
  });
}

describe("PersonalPage expected winners list", () => {
  afterEach(() => setOnline(true));

  it("masks codes and shows readable club names from the online API", async () => {
    setOnline(true);
    vi.spyOn(api, "getStaffCodes").mockResolvedValue(winnerWithCode("*****"));
    vi.spyOn(api, "getOfflineStaffCodes").mockResolvedValue(winnerWithCode("6TQJY"));

    renderAsEncargado();

    expect(
      await screen.findByText(/Acertado en Chivas Guadalajara vs Pachuca \(Cuartos de Final · Ida\)/),
    ).toBeTruthy();
    expect(screen.getByLabelText("Código oculto").textContent).toBe("*****");
    expect(document.body.textContent).not.toContain("6TQJY");
    expect(document.body.textContent).not.toContain("cd-guadalajara");
  });

  it("never renders the real code from the offline cache", async () => {
    setOnline(false);
    await replaceCachedCodes("los-peques", winnerWithCode("6TQJY"));
    const online = vi.spyOn(api, "getStaffCodes");

    renderAsEncargado();

    expect(
      await screen.findByText(/Acertado en Chivas Guadalajara vs Pachuca/),
    ).toBeTruthy();
    expect(screen.getByLabelText("Código oculto").textContent).toBe("*****");
    expect(document.body.textContent).not.toContain("6TQJY");
    expect(online).not.toHaveBeenCalled();
  });
});

function reward(overrides: Partial<StaffRewardCode>): StaffRewardCode {
  return {
    ...winnerWithCode("*****")[0].codigos[0],
    ...overrides,
  };
}

describe("PersonalPage active Liguilla scope", () => {
  afterEach(() => setOnline(true));

  it("clears cached winners when the active Liguilla changes but keeps pending redemptions", async () => {
    setOnline(true);
    await replaceCachedCodes("los-peques", winnerWithCode("OLD22"));
    await syncTournamentScope({ torneo_id: "liguilla-a", fase_activa_id: "phase-1" });
    await addPendingRedemption({
      evento_canje_id: "event-1",
      codigo: "OLD22",
      fecha_local: "2026-12-20T12:00:00-06:00",
      negocio_slug: "los-peques",
    });
    vi.spyOn(api, "getStaffContext").mockResolvedValue({
      torneo_id: "liguilla-b",
      torneo: "Liguilla B",
      fase_activa_id: "phase-b",
      ronda_activa: "CUARTOS_FINAL",
    });
    vi.spyOn(api, "getStaffCodes").mockResolvedValue([]);
    vi.spyOn(api, "getOfflineStaffCodes").mockResolvedValue([]);
    vi.spyOn(api, "syncOfflineRedemptions").mockResolvedValue({ resultados: [] });

    renderAsEncargado();

    expect(await screen.findByText("Liguilla activa: Liguilla B")).toBeTruthy();
    expect(screen.getByText("No hay ningún ganador en esta fecha de Liguilla aún.")).toBeTruthy();
    expect(screen.queryByText(/Acertado en/)).toBeNull();
    expect(await getCachedCodes("los-peques")).toEqual([]);
    expect(await getTournamentScope()).toEqual({ torneo_id: "liguilla-b", fase_activa_id: "phase-b" });
    expect(await getPendingRedemptions()).toHaveLength(1);
  });

  it("keeps only current codes in the main list and archives older redeemed ones", async () => {
    setOnline(true);
    vi.spyOn(api, "getStaffContext").mockResolvedValue({
      torneo_id: "liguilla-a",
      torneo: "Liguilla A",
      fase_activa_id: "phase-2",
      ronda_activa: "SEMIFINAL",
    });
    const winners: StaffWinner[] = [{
      participante_id: "participant-1",
      codigos: [
        reward({ estado: "VALIDO", fase_id: "phase-1", ronda: "Cuartos de Final" }),
        reward({ estado: "RECLAMADO", fase_id: "phase-1", ronda: "Cuartos de Final", juego_serie: "VUELTA", fecha_reclamo: "2026-12-20T12:00:00-06:00" }),
        reward({ estado: "RECLAMADO", fase_id: "phase-2", ronda: "Semifinal", fecha_reclamo: "2026-12-22T12:00:00-06:00" }),
      ],
    }];
    vi.spyOn(api, "getStaffCodes").mockResolvedValue(winners);
    vi.spyOn(api, "getOfflineStaffCodes").mockResolvedValue(winners);

    renderAsEncargado();

    const main = await screen.findByRole("list", { name: "Ganadores de la Liguilla activa" });
    const items = within(main).getAllByText(/Acertado en/);
    expect(items).toHaveLength(2);
    expect(items[0].textContent).toContain("Semifinal");
    expect(items[1].textContent).toContain("Cuartos de Final · Ida");
    expect(screen.getByText("Canjeados o vencidos de rondas anteriores (1)")).toBeTruthy();
    const archive = screen.getByRole("list", { name: "Códigos archivados" });
    expect(within(archive).getByText(/Cuartos de Final · Vuelta/)).toBeTruthy();
  });
});

describe("PersonalPage authentication", () => {
  it("clears an expired session and returns to the login screen", async () => {
    sessionStorage.setItem(
      "predicciones-staff-session",
      JSON.stringify({
        access_token: "expired-token",
        token_type: "bearer",
        rol: "ADMINISTRADOR",
        negocio_id: null,
      }),
    );
    vi.stubGlobal("localStorage", {
      getItem: () => null,
      setItem: vi.fn(),
    });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(() =>
        Promise.resolve(
          new Response(JSON.stringify({ detail: "Token inválido o expirado." }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
          }),
        ),
      ),
    );
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <PersonalPage />
      </QueryClientProvider>,
    );

    expect(
      await screen.findByText(
        "Tu sesión expiró. Inicia sesión nuevamente para continuar.",
      ),
    ).toBeTruthy();
    expect(sessionStorage.getItem("predicciones-staff-session")).toBeNull();
    expect(screen.getByText("Elija el rol al que pertenece:")).toBeTruthy();
  });
});

describe("PersonalPage sign out with pending offline redemptions (SEC-04)", () => {
  afterEach(() => setOnline(true));

  async function renderWithPendingRedemption() {
    setOnline(false);
    await replaceCachedCodes("los-peques", winnerWithCode("6TQJY"));
    await addPendingRedemption({
      evento_canje_id: "event-pending",
      codigo: "6TQJY",
      fecha_local: "2026-12-20T12:00:00-06:00",
      negocio_slug: "los-peques",
    });
    renderAsEncargado();
    await screen.findByText(/Acertado en Chivas Guadalajara vs Pachuca/);
  }

  it("asks for confirmation and stays signed in when the encargado cancels", async () => {
    await renderWithPendingRedemption();
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);

    fireEvent.click(screen.getAllByRole("button", { name: "Cerrar sesión" })[0]);

    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    expect(confirm.mock.calls[0][0]).toContain("1 canje registrado sin conexión");
    expect(sessionStorage.getItem("predicciones-staff-session")).not.toBeNull();
    expect(screen.getByText(/Acertado en Chivas Guadalajara vs Pachuca/)).toBeTruthy();
    expect(await getPendingRedemptions()).toHaveLength(1);
  });

  it("signs out after explicit confirmation and still keeps the queue", async () => {
    await renderWithPendingRedemption();
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);

    fireEvent.click(screen.getAllByRole("button", { name: "Cerrar sesión" })[0]);

    expect(await screen.findByText("Elija el rol al que pertenece:")).toBeTruthy();
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(sessionStorage.getItem("predicciones-staff-session")).toBeNull();
    expect(await getCachedCodes("los-peques")).toEqual([]);
    expect(await getPendingRedemptions()).toEqual([
      expect.objectContaining({ evento_canje_id: "event-pending" }),
    ]);
  });

  it("signs out without asking when there is nothing pending", async () => {
    setOnline(false);
    await replaceCachedCodes("los-peques", winnerWithCode("6TQJY"));
    renderAsEncargado();
    await screen.findByText(/Acertado en Chivas Guadalajara vs Pachuca/);
    const confirm = vi.spyOn(window, "confirm");

    fireEvent.click(screen.getAllByRole("button", { name: "Cerrar sesión" })[0]);

    expect(await screen.findByText("Elija el rol al que pertenece:")).toBeTruthy();
    expect(confirm).not.toHaveBeenCalled();
  });
});
