import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { BracketMatch, LiguillaBracket, LiguillaTipoFase } from "../api/types";
import BracketLiguilla from "./BracketLiguilla";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("BracketLiguilla", () => {
  it("shows club names, positions, match scores, and two-leg aggregate", async () => {
    vi.spyOn(api, "getLiguillaBracket").mockResolvedValue({
      torneo: "Liguilla MX 2026",
      partidos: [
        {
          partido_id: "match-1",
          fase_id: "phase-1",
          fase_nombre: "Cuartos de Final",
          tipo_fase: "CUARTOS_FINAL",
          orden_fase: 1,
          juego_serie: "IDA",
          equipo_local_slug: "atlas",
          equipo_visitante_slug: "club-america",
          posicion_local: 1,
          posicion_visitante: 8,
          fecha_hora_inicio: "2026-11-29T18:00:00-06:00",
          goles_local_final: 1,
          goles_visitante_final: 0,
          estado: "FINALIZADO_RETENIDO",
        },
        {
          partido_id: "match-2",
          fase_id: "phase-1",
          fase_nombre: "Cuartos de Final",
          tipo_fase: "CUARTOS_FINAL",
          orden_fase: 1,
          juego_serie: "VUELTA",
          equipo_local_slug: "club-america",
          equipo_visitante_slug: "atlas",
          posicion_local: 8,
          posicion_visitante: 1,
          fecha_hora_inicio: "2026-12-01T18:00:00-06:00",
          goles_local_final: 2,
          goles_visitante_final: 1,
          estado: "FINALIZADO_RETENIDO",
        },
      ],
      enfrentamientos: [{
        fase_id: "phase-1",
        tipo_fase: "CUARTOS_FINAL",
        fase_nombre: "Cuartos de Final",
        orden_fase: 1,
        equipo_a_slug: "atlas",
        equipo_b_slug: "club-america",
        ida: {
          partido_id: "match-1", fase_id: "phase-1", fase_nombre: "Cuartos de Final", tipo_fase: "CUARTOS_FINAL", orden_fase: 1, juego_serie: "IDA", equipo_local_slug: "atlas", equipo_visitante_slug: "club-america", posicion_local: 1, posicion_visitante: 8, fecha_hora_inicio: "2026-11-29T18:00:00-06:00", goles_local_final: 1, goles_visitante_final: 0, estado: "FINALIZADO_RETENIDO",
        },
        vuelta: {
          partido_id: "match-2", fase_id: "phase-1", fase_nombre: "Cuartos de Final", tipo_fase: "CUARTOS_FINAL", orden_fase: 1, juego_serie: "VUELTA", equipo_local_slug: "club-america", equipo_visitante_slug: "atlas", posicion_local: 8, posicion_visitante: 1, fecha_hora_inicio: "2026-12-01T18:00:00-06:00", goles_local_final: 2, goles_visitante_final: 1, estado: "FINALIZADO_RETENIDO",
        },
        marcador_global: { equipo_a_slug: "atlas", equipo_b_slug: "club-america", goles_equipo_a: 2, goles_equipo_b: 2 },
      }],
    });
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <BracketLiguilla businessSlug="los-peques" browserToken="browser-token" />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Liguilla MX 2026")).toBeTruthy();
    expect(screen.getByLabelText("Global Atlas: 2")).toBeTruthy();
    expect(screen.getByLabelText("Global Club América: 2")).toBeTruthy();
    expect(screen.getAllByText("1", { selector: ".bracket-score-cell" })).toHaveLength(2);
    expect(screen.getAllByText("2", { selector: ".bracket-score-cell" }).length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText("Atlas")).toHaveLength(1);
    expect(screen.getAllByText("Club América").length).toBeGreaterThan(0);
    expect(screen.getByText("1°")).toBeTruthy();
    expect(screen.getByText("8°")).toBeTruthy();
    expect(screen.getByAltText("Escudo Atlas")).toBeTruthy();
    expect(screen.getByAltText("Escudo Club América")).toBeTruthy();
    expect(screen.getByText("Por definir")).toBeTruthy();
    expect(
      screen.getAllByAltText("Escudo Atlas")[0].getAttribute("src"),
    ).toBe("/logos/clubes/atlas-logo-footylogos.png");
  });

  it("orders the official bracket independently of database order and shows the champion", async () => {
    const makeTie = (
      id: string,
      phase: LiguillaTipoFase,
      order: number,
      home: string,
      homePosition: number,
      away: string,
      awayPosition: number,
      idaScore: [number, number] | null = null,
      vueltaScore: [number, number] | null = null,
      winner: string | null = null,
    ): LiguillaBracket["enfrentamientos"][number] => {
      const makeMatch = (
        suffix: string,
        leg: "IDA" | "VUELTA",
        local: string,
        localPosition: number,
        visitor: string,
        visitorPosition: number,
        score: [number, number] | null,
      ): BracketMatch => ({
        partido_id: `${id}-${suffix}`,
        fase_id: `phase-${phase}`,
        fase_nombre:
          phase === "CUARTOS_FINAL"
            ? "Cuartos de Final"
            : phase === "SEMIFINAL"
              ? "Semifinal"
              : "Final",
        tipo_fase: phase,
        orden_fase: order,
        juego_serie: leg,
        equipo_local_slug: local,
        equipo_visitante_slug: visitor,
        posicion_local: localPosition,
        posicion_visitante: visitorPosition,
        fecha_hora_inicio: "2026-12-01T20:00:00-06:00",
        goles_local_final: score?.[0] ?? null,
        goles_visitante_final: score?.[1] ?? null,
        estado: score ? "CERRADO_ENVIADO" : "PROGRAMADO",
      });
      const ida = makeMatch(
        "ida",
        "IDA",
        home,
        homePosition,
        away,
        awayPosition,
        idaScore,
      );
      const vuelta = makeMatch(
        "vuelta",
        "VUELTA",
        away,
        awayPosition,
        home,
        homePosition,
        vueltaScore,
      );
      const goals = new Map<string, number>([[home, 0], [away, 0]]);
      for (const match of [ida, vuelta]) {
        if (match.goles_local_final !== null && match.goles_visitante_final !== null) {
          goals.set(
            match.equipo_local_slug,
            goals.get(match.equipo_local_slug)! + match.goles_local_final,
          );
          goals.set(
            match.equipo_visitante_slug,
            goals.get(match.equipo_visitante_slug)! + match.goles_visitante_final,
          );
        }
      }
      const [teamA, teamB] = [home, away].sort();
      return {
        fase_id: `phase-${phase}`,
        tipo_fase: phase,
        fase_nombre:
          phase === "CUARTOS_FINAL"
            ? "Cuartos de Final"
            : phase === "SEMIFINAL"
              ? "Semifinal"
              : "Final",
        orden_fase: order,
        equipo_a_slug: teamA,
        equipo_b_slug: teamB,
        ida,
        vuelta,
        marcador_global: {
          equipo_a_slug: teamA,
          equipo_b_slug: teamB,
          goles_equipo_a: idaScore || vueltaScore ? goals.get(teamA)! : null,
          goles_equipo_b: idaScore || vueltaScore ? goals.get(teamB)! : null,
        },
        clasificado_slug: winner,
      };
    };
    const ties = [
      // Global 3-3: el servidor resuelve a favor del 4° por mejor posición.
      makeTie("qf-4", "CUARTOS_FINAL", 1, "toluca", 4, "pachuca", 5, [2, 1], [2, 1], "toluca"),
      makeTie("qf-3", "CUARTOS_FINAL", 1, "necaxa", 3, "monterrey", 6),
      makeTie("qf-2", "CUARTOS_FINAL", 1, "cruz-azul", 2, "club-leon", 7),
      makeTie("qf-1", "CUARTOS_FINAL", 1, "atlas", 1, "club-america", 8),
      makeTie("semi-2", "SEMIFINAL", 2, "cruz-azul", 2, "necaxa", 3),
      makeTie("semi-1", "SEMIFINAL", 2, "atlas", 1, "toluca", 4),
      makeTie("final", "FINAL", 3, "atlas", 1, "cruz-azul", 2, [2, 0], [1, 1], "atlas"),
    ];
    vi.spyOn(api, "getLiguillaBracket").mockResolvedValue({
      torneo: "Liguilla MX 2026",
      partidos: ties
        .flatMap((tie) => [tie.ida, tie.vuelta])
        .filter((match): match is BracketMatch => match !== null),
      enfrentamientos: ties,
      campeon_slug: "atlas",
    });
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <BracketLiguilla businessSlug="los-peques" browserToken="browser-token" />
      </QueryClientProvider>,
    );

    await screen.findByRole("heading", { name: "CAMPEÓN" });
    const cards = screen.getAllByRole("listitem");
    const seedPairs = cards.map((card) =>
      Array.from(card.querySelectorAll(".bracket-position"))
        .map((position) => position.textContent)
        .join("-"),
    );
    expect(seedPairs).toEqual([
      "1°-8°",
      "2°-7°",
      "3°-6°",
      "4°-5°",
      "1°-4°",
      "2°-3°",
      "1°-2°",
    ]);

    expect(screen.getByRole("heading", { name: "CAMPEÓN" })).toBeTruthy();
    const champion = screen.getByLabelText("Campeón de la Liguilla");
    expect(within(champion).getByText("Atlas")).toBeTruthy();
    expect(within(champion).getByAltText("Escudo Atlas")).toBeTruthy();

    const tiedQuarter = cards[3];
    const advancing = tiedQuarter.querySelector(".bracket-team-score-row--advancing");
    expect(advancing?.textContent).toContain("Toluca");
    expect(within(tiedQuarter).getByText("(clasificado)", { exact: false })).toBeTruthy();
  });

  it("shows extra time and penalties of the Final and a large champion crest", async () => {
    const base = {
      fase_id: "phase-final",
      fase_nombre: "Final",
      tipo_fase: "FINAL" as const,
      orden_fase: 3,
      estado: "CERRADO_ENVIADO" as const,
    };
    const ida: BracketMatch = {
      ...base,
      partido_id: "final-ida",
      juego_serie: "IDA",
      equipo_local_slug: "cruz-azul",
      equipo_visitante_slug: "atlas",
      posicion_local: 2,
      posicion_visitante: 1,
      fecha_hora_inicio: "2026-12-10T20:00:00-06:00",
      goles_local_final: 1,
      goles_visitante_final: 1,
    };
    const vuelta: BracketMatch = {
      ...base,
      partido_id: "final-vuelta",
      juego_serie: "VUELTA",
      equipo_local_slug: "atlas",
      equipo_visitante_slug: "cruz-azul",
      posicion_local: 1,
      posicion_visitante: 2,
      fecha_hora_inicio: "2026-12-13T20:00:00-06:00",
      goles_local_final: 2,
      goles_visitante_final: 2,
      tiempo_extra: true,
      goles_local_tiempo_extra: 0,
      goles_visitante_tiempo_extra: 0,
      penales_local: 4,
      penales_visitante: 5,
    };
    vi.spyOn(api, "getLiguillaBracket").mockResolvedValue({
      torneo: "Liguilla MX 2026",
      partidos: [ida, vuelta],
      enfrentamientos: [{
        fase_id: "phase-final",
        tipo_fase: "FINAL",
        fase_nombre: "Final",
        orden_fase: 3,
        equipo_a_slug: "atlas",
        equipo_b_slug: "cruz-azul",
        ida,
        vuelta,
        marcador_global: { equipo_a_slug: "atlas", equipo_b_slug: "cruz-azul", goles_equipo_a: 3, goles_equipo_b: 3 },
        clasificado_slug: "cruz-azul",
        penales_equipo_a: 4,
        penales_equipo_b: 5,
        definido_por: "PENALES",
      }],
      campeon_slug: "cruz-azul",
    });
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <BracketLiguilla businessSlug="los-peques" browserToken="browser-token" />
      </QueryClientProvider>,
    );

    await screen.findByRole("heading", { name: "CAMPEÓN" });
    const [finalCard] = screen.getAllByRole("listitem");
    expect(within(finalCard).getByText("PEN")).toBeTruthy();
    expect(within(finalCard).getByText("T.E.")).toBeTruthy();
    expect(screen.getByLabelText("Penales Atlas: 4").textContent).toBe("(4)");
    expect(screen.getByLabelText("Penales Cruz Azul: 5").textContent).toBe("(5)");
    expect(screen.getByLabelText("Tiempo extra Atlas: 0")).toBeTruthy();
    expect(screen.getByLabelText("Global Atlas: 3")).toBeTruthy();
    expect(screen.getByLabelText("Global Cruz Azul: 3")).toBeTruthy();
    expect(
      finalCard.querySelector(".bracket-team-score-row--advancing")?.textContent,
    ).toContain("Cruz Azul");

    const champion = screen.getByLabelText("Campeón de la Liguilla");
    expect(within(champion).getByText("Cruz Azul")).toBeTruthy();
    expect(within(champion).getByText("Campeón en tanda de penales")).toBeTruthy();
    const crest = within(champion).getByAltText("Escudo Cruz Azul");
    expect(crest.parentElement?.className).toContain("h-28");
  });
});
