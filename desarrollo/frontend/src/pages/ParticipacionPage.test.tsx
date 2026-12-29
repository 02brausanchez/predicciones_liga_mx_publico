import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { api } from "../api/client";
import type { HistoryItem, Match, RewardRound, Rewards } from "../api/types";
import ParticipacionPage from "./ParticipacionPage";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function renderPage(path = "/p/los-peques") {
  const storage = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => storage.set(key, value),
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/p/:negocioSlug" element={<ParticipacionPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function match(
  partido_id: string,
  habilitado_promocion: boolean,
  equipo_local_slug: string,
  equipo_visitante_slug: string,
): Match {
  return {
    partido_id,
    fase_id: "phase-1",
    tipo_fase: "CUARTOS_FINAL",
    fase_nombre: "Cuartos de Final",
    juego_serie: "IDA",
    equipo_local_slug,
    equipo_visitante_slug,
    posicion_local: 1,
    posicion_visitante: 8,
    fecha_hora_inicio: "2099-12-01T20:00:00-06:00",
    fecha_cierre_pronosticos: "2099-12-01T19:30:00-06:00",
    segundos_para_cierre: 1_000_000_000,
    estado: "PROGRAMADO",
    habilitado_promocion,
    pronostico_actual: null,
  };
}

function quarterHit(): HistoryItem {
  return {
    pronostico_id: "prediction-quarter",
    partido_id: "quarter-match",
    tipo_fase: "CUARTOS_FINAL",
    fase_nombre: "Cuartos de Final",
    juego_serie: "IDA",
    equipo_local_slug: "cd-guadalajara",
    equipo_visitante_slug: "pachuca",
    goles_local: 1,
    goles_visitante: 0,
    goles_local_final: 1,
    goles_visitante_final: 0,
    acertado: true,
    estado_partido: "CERRADO_ENVIADO",
    fecha_hora_inicio: "2026-12-01T20:00:00-06:00",
  };
}

function rewardRound(overrides: Partial<RewardRound> = {}): RewardRound {
  return {
    fase_id: "phase-quarter",
    tipo_fase: "CUARTOS_FINAL",
    ronda: "Cuartos de Final",
    orden_fase: 1,
    estado_codigo: "VALIDO",
    codigo: "DEF45",
    fecha_vencimiento: "2026-12-08T20:00:00-06:00",
    fecha_reclamo: null,
    partido_id: "quarter-match",
    partido: "Chivas Guadalajara vs Pachuca",
    equipo_local_slug: "cd-guadalajara",
    equipo_visitante_slug: "pachuca",
    juego_serie: "IDA",
    fecha: "2026-12-01T20:00:00-06:00",
    ...overrides,
  };
}

function rewardsWith(rondas: RewardRound[]): Rewards {
  return {
    negocio_slug: "los-peques",
    compra_minima: "50.00",
    descripcion_premio: "2 paletas",
    codigo: null,
    estado_codigo: null,
    fecha_vencimiento: null,
    rondas,
  };
}

async function openRewardsFromQuarterHistory(linkIndex = 0) {
  fireEvent.click(
    await screen.findByRole("tab", { name: "Historial de predicciones" }),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Ronda: Cuartos de Final" }),
  );
  const links = await screen.findAllByRole("button", {
    name: "Felicidades, consulta Mis recompensas",
  });
  fireEvent.click(links[linkIndex]);
}

function mockBusinessState() {
  vi.spyOn(api, "getBusinessState").mockResolvedValue({
    negocio_slug: "los-peques",
    nombre: "Los Peques",
    logo_filename: "los-peques.png",
    hora_inicio_participacion: "11:00:00",
    hora_fin_participacion: "19:00:00",
    compra_minima: "50.00",
    descripcion_premio: "2 paletas",
    habilitado_manual: true,
    abierto: true,
    acepto_reglas: true,
  });
}

describe("ParticipacionPage", () => {
  it("shows unenabled upcoming fixtures with date and official club logos", async () => {
    mockBusinessState();
    vi.spyOn(api, "getMatches").mockResolvedValue([
      match("enabled", true, "club-america", "pumas-unam"),
      match("upcoming", false, "necaxa", "atletico-san-luis"),
    ]);

    renderPage();
    fireEvent.click(
      await screen.findByRole("tab", { name: "Próximos partidos" }),
    );

    expect(await screen.findByText("Necaxa")).toBeTruthy();
    expect(screen.getByText("Atlético San Luis")).toBeTruthy();
    expect(screen.getByAltText("Escudo Necaxa").getAttribute("src")).toBe(
      "/logos/clubes/necaxa-logo-footylogos.png",
    );
    expect(
      screen.getByAltText("Escudo Atlético San Luis").getAttribute("src"),
    ).toBe("/logos/clubes/atletico-san-luis-logo-footylogos.png");
    const upcomingPanel = within(screen.getByRole("tabpanel"));
    expect(upcomingPanel.getByText("Cuartos de Final · Ida")).toBeTruthy();
    expect(upcomingPanel.getByText(/martes, 1 de diciembre de 2099, 08:00 p\.m\./i)).toBeTruthy();
    expect(upcomingPanel.getByText("1° lugar")).toBeTruthy();
    expect(upcomingPanel.getByText("8° lugar")).toBeTruthy();
  });

  it("shows a real final score in history and reserves pending for unfinished matches", async () => {
    mockBusinessState();
    vi.spyOn(api, "getMatches").mockResolvedValue([]);
    const history: HistoryItem[] = [
      {
        pronostico_id: "prediction-finished",
        partido_id: "finished",
        tipo_fase: "CUARTOS_FINAL",
        fase_nombre: "Cuartos de Final",
        juego_serie: "IDA",
        equipo_local_slug: "necaxa",
        equipo_visitante_slug: "puebla",
        goles_local: 0,
        goles_visitante: 0,
        goles_local_final: 2,
        goles_visitante_final: 1,
        acertado: false,
        estado_partido: "FINALIZADO_RETENIDO",
        fecha_hora_inicio: "2026-11-30T20:00:00-06:00",
      },
      {
        pronostico_id: "prediction-pending",
        partido_id: "pending",
        tipo_fase: "CUARTOS_FINAL",
        fase_nombre: "Cuartos de Final",
        juego_serie: "VUELTA",
        equipo_local_slug: "atlas",
        equipo_visitante_slug: "toluca",
        goles_local: 1,
        goles_visitante: 1,
        goles_local_final: null,
        goles_visitante_final: null,
        acertado: null,
        estado_partido: "PROGRAMADO",
        fecha_hora_inicio: "2099-12-01T20:00:00-06:00",
      },
    ];
    vi.spyOn(api, "getHistory").mockResolvedValue({ pronosticos: history });

    renderPage();
    fireEvent.click(
      await screen.findByRole("tab", {
        name: "Historial de predicciones",
      }),
    );
    fireEvent.click(await screen.findByRole("button", { name: "Ronda: Cuartos de Final" }));

    expect(await screen.findByRole("group", { name: "Filtrar partidos por juego de serie" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Vuelta" }));
    expect(screen.getByText("Atlas vs Toluca")).toBeTruthy();
    expect(screen.queryByText("Necaxa vs Puebla")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Todos" }));

    const results = await screen.findAllByText(/Resultado final:/, {
      selector: "p",
    });
    expect(results.some((result) => result.textContent?.includes("2 - 1"))).toBe(
      true,
    );
    expect(
      results.some((result) => result.textContent?.includes("Pendiente")),
    ).toBe(true);
  });

  it("shows each current round reward and focuses the reward linked from history", async () => {
    mockBusinessState();
    vi.spyOn(api, "getMatches").mockResolvedValue([]);
    vi.spyOn(api, "getHistory").mockResolvedValue({
      pronosticos: [quarterHit()],
    });
    vi.spyOn(api, "getRewards").mockResolvedValue(
      rewardsWith([
        rewardRound({
          fase_id: "phase-semi",
          tipo_fase: "SEMIFINAL",
          ronda: "Semifinal",
          orden_fase: 2,
          codigo: "GHJ67",
          partido_id: "semi-match",
          equipo_local_slug: "monterrey",
          equipo_visitante_slug: "cd-guadalajara",
        }),
        rewardRound({ codigo: "DEF45" }),
      ]),
    );

    renderPage();
    await openRewardsFromQuarterHistory();

    const cards = await screen.findAllByRole("listitem", { name: /Recompensa/ });
    expect(cards.map((card) => card.getAttribute("aria-label"))).toEqual([
      "Recompensa Cuartos de Final · Ida",
      "Recompensa Semifinal · Ida",
    ]);
    const quarterCard = screen.getByRole("listitem", { name: "Recompensa Cuartos de Final · Ida" });
    expect(quarterCard.getAttribute("aria-current")).toBe("true");
    expect(quarterCard.className).toContain("ring-4");
    expect(within(quarterCard).getByText(/Ronda: Cuartos de Final · Ida/)).toBeTruthy();
    expect(within(quarterCard).getByText(/Chivas Guadalajara vs Pachuca/)).toBeTruthy();
    fireEvent.click(within(quarterCard).getByRole("button", { name: "Ver código" }));
    expect(await within(quarterCard).findByText("DEF45")).toBeTruthy();
    expect(screen.queryByText("GHJ67")).toBeNull();
    const semifinalCard = screen.getByRole("listitem", { name: "Recompensa Semifinal · Ida" });
    expect(semifinalCard.getAttribute("aria-current")).toBeNull();
    expect(within(semifinalCard).getByText(/Monterrey vs Chivas Guadalajara/)).toBeTruthy();
  });

  it("keeps the clicked round visible when a later round is still retained", async () => {
    mockBusinessState();
    vi.spyOn(api, "getMatches").mockResolvedValue([]);
    vi.spyOn(api, "getHistory").mockResolvedValue({
      pronosticos: [quarterHit()],
    });
    vi.spyOn(api, "getRewards").mockResolvedValue(
      rewardsWith([
        rewardRound({
          estado_codigo: "RECLAMADO",
          codigo: null,
          fecha_reclamo: "2026-12-02T13:00:00-06:00",
        }),
        rewardRound({
          fase_id: "phase-semi",
          tipo_fase: "SEMIFINAL",
          ronda: "Semifinal",
          orden_fase: 2,
          estado_codigo: "RETENIDO",
          codigo: null,
          fecha_vencimiento: null,
          partido_id: "semi-match",
          equipo_local_slug: "monterrey",
          equipo_visitante_slug: "cd-guadalajara",
        }),
      ]),
    );

    renderPage();
    await openRewardsFromQuarterHistory();

    const quarterCard = await screen.findByRole("listitem", {
      name: "Recompensa Cuartos de Final · Ida",
    });
    expect(quarterCard.getAttribute("aria-current")).toBe("true");
    expect(within(quarterCard).getByText(/Código canjeado el/)).toBeTruthy();
    expect(within(quarterCard).queryByText(/aún no se han enviado/)).toBeNull();
    const semifinalCard = screen.getByRole("listitem", { name: "Recompensa Semifinal · Ida" });
    expect(
      within(semifinalCard).getByText(
        /Has acertado: Monterrey vs Chivas Guadalajara, pero aún no se han enviado los códigos/,
      ),
    ).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Ver código" })).toBeNull();
  });

  it("highlights the exact round and leg reward linked from a Vuelta hit", async () => {
    mockBusinessState();
    vi.spyOn(api, "getMatches").mockResolvedValue([]);
    vi.spyOn(api, "getHistory").mockResolvedValue({
      pronosticos: [
        quarterHit(),
        {
          ...quarterHit(),
          pronostico_id: "prediction-quarter-return",
          partido_id: "quarter-return",
          juego_serie: "VUELTA",
          equipo_local_slug: "pachuca",
          equipo_visitante_slug: "cd-guadalajara",
          fecha_hora_inicio: "2026-12-04T20:00:00-06:00",
        },
      ],
    });
    vi.spyOn(api, "getRewards").mockResolvedValue(
      rewardsWith([
        rewardRound({
          juego_serie: "VUELTA",
          codigo: "VWX89",
          partido_id: "quarter-return",
          partido: "Pachuca vs Chivas Guadalajara",
          equipo_local_slug: "pachuca",
          equipo_visitante_slug: "cd-guadalajara",
          estado_codigo: "VENCIDO",
          fecha_vencimiento: "2026-12-11T20:00:00-06:00",
        }),
        rewardRound({ codigo: "DEF45" }),
      ]),
    );

    renderPage();
    const links = await (async () => {
      fireEvent.click(await screen.findByRole("tab", { name: "Historial de predicciones" }));
      fireEvent.click(await screen.findByRole("button", { name: "Ronda: Cuartos de Final" }));
      return screen.findAllByRole("button", { name: "Felicidades, consulta Mis recompensas" });
    })();
    expect(links).toHaveLength(2);
    const vueltaArticle = (await screen.findByText(/Pachuca vs Chivas Guadalajara/)).closest("article");
    const vueltaLink = links.find((link) => vueltaArticle?.contains(link)) ?? links[1];
    fireEvent.click(vueltaLink);

    const cards = await screen.findAllByRole("listitem", { name: /Recompensa/ });
    expect(cards.map((card) => card.getAttribute("aria-label"))).toEqual([
      "Recompensa Cuartos de Final · Ida",
      "Recompensa Cuartos de Final · Vuelta",
    ]);
    const vueltaCard = screen.getByRole("listitem", { name: "Recompensa Cuartos de Final · Vuelta" });
    const idaCard = screen.getByRole("listitem", { name: "Recompensa Cuartos de Final · Ida" });
    expect(vueltaCard.getAttribute("aria-current")).toBe("true");
    expect(vueltaCard.className).toContain("ring-4");
    expect(idaCard.getAttribute("aria-current")).toBeNull();
    // Sin punto doble tras la abreviatura "p.m.".
    expect(vueltaCard.textContent).toMatch(/Código vencido el/);
    expect(vueltaCard.textContent).not.toMatch(/\.\./);
  });
});
