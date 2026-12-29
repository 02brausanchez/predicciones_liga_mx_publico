import type { CSSProperties } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { BracketMatch, LiguillaBracket, LiguillaTipoFase } from "../api/types";
import ClubLogo from "./ClubLogo";
import { getClubName } from "../utils/clubLogos";
import { logoLigaMx } from "../utils/brandAssets";
import "./BracketLiguilla.css";

// `capacity`: series oficiales por ronda; nunca se apilan más en la llave.
const rounds: { key: LiguillaTipoFase; label: string; fallbackOrder: number; capacity: number }[] = [
  { key: "CUARTOS_FINAL", label: "Cuartos de Final", fallbackOrder: 1, capacity: 4 },
  { key: "SEMIFINAL", label: "Semifinal", fallbackOrder: 2, capacity: 2 },
  { key: "FINAL", label: "Final", fallbackOrder: 3, capacity: 1 },
];
type Tie = LiguillaBracket["enfrentamientos"][number];

export default function BracketLiguilla({ businessSlug, browserToken }: { businessSlug: string; browserToken: string }) {
  const bracket = useQuery({ queryKey: ["liguilla-bracket", businessSlug, browserToken], queryFn: () => api.getLiguillaBracket(businessSlug, browserToken), refetchInterval: 60_000 });
  if (bracket.isPending) return <section aria-label="Liguilla al Momento" className="surface-card mt-7 p-4 sm:p-6"><p className="text-center text-sm text-slate-500" role="status">Cargando la llave de Liguilla…</p></section>;
  if (bracket.isError) return <section aria-label="Liguilla al Momento" className="surface-card mt-7 p-4 sm:p-6"><div className="flex items-center justify-between gap-3"><h2 className="text-xl font-black">Liguilla al Momento</h2><button className="min-h-10 rounded-lg border px-3 py-2 text-sm font-bold" onClick={() => void bracket.refetch()} type="button">Reintentar</button></div><p className="mt-3 text-sm text-rose-700" role="alert">No se pudo cargar la llave de Liguilla.</p></section>;
  const data = bracket.data;
  const groups = rounds.map((round) => ({ ...round, ties: sortTies(data.enfrentamientos.filter((tie) => tie.tipo_fase === round.key || (tie.tipo_fase === null && tie.orden_fase === round.fallbackOrder)), round.key).slice(0, round.capacity) }));
  const finalTie = groups[2].ties[0];
  // El servidor decide quién avanza (global y, en Cuartos/Semifinal, mejor
  // posición en la tabla) y el campeón; aquí solo se presenta.
  const champion = data.campeon_slug ?? null;
  return <section aria-labelledby="bracket-liguilla-title" className="surface-card mt-7 min-w-0 p-4 sm:p-6">
    <header className="mb-5 flex items-center justify-between gap-3"><div><h2 className="text-xl font-black sm:text-2xl" id="bracket-liguilla-title">Liguilla al Momento</h2><p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{data.torneo ?? "No hay una Liguilla activa"}</p></div><img alt="Liga MX" className="h-12 w-12 shrink-0 object-contain sm:h-14 sm:w-14" src={logoLigaMx} /></header>
    {data.partidos.length === 0 ? <p className="rounded-xl bg-slate-50 p-4 text-sm dark:bg-slate-950">Todavía no hay enfrentamientos registrados para la Liguilla activa.</p> : <div className="bracket-scroll"><div className="bracket-grid" role="list">
      {groups.map((round, index) => <h3 className="bracket-heading" key={`${round.key}-heading`} style={{ gridColumn: index + 1, gridRow: 1 }}>{round.label}</h3>)}
      <h3 className="bracket-heading" style={{ gridColumn: 4, gridRow: 1 }}>CAMPEÓN</h3>
      {groups.flatMap((round, roundIndex) => round.ties.map((tie, matchIndex) => <TieCard key={`${tie.fase_id}-${tie.equipo_a_slug}-${tie.equipo_b_slug}`} tie={tie} roundIndex={roundIndex} style={{ gridColumn: roundIndex + 1, gridRow: bracketGridRow(roundIndex, matchIndex) }} />))}
      <div aria-label="Campeón de la Liguilla" aria-live="polite" className="bracket-champion" style={{ gridColumn: 4, gridRow: "3 / span 2" }}>
        {champion && finalTie ? (
          <>
            <span aria-hidden="true" className="bracket-champion-trophy">🏆</span>
            <ClubLogo large position={teamPosition(finalTie, champion)} slug={champion} />
            <strong className="bracket-champion-name">{getClubName(champion)}</strong>
            {finalTie.definido_por === "PENALES" && <span className="bracket-champion-detail">Campeón en tanda de penales</span>}
            {finalTie.definido_por === "TIEMPO_EXTRA" && <span className="bracket-champion-detail">Campeón en tiempo extra</span>}
          </>
        ) : <p>Por definir</p>}
      </div>
    </div></div>}
  </section>;
}

function bracketGridRow(roundIndex: number, matchIndex: number): string {
  if (roundIndex === 0) return `${matchIndex + 2}`;
  if (roundIndex === 1) return `${matchIndex * 2 + 2} / span 2`;
  return "3 / span 2";
}

function teamPosition(tie: Tie, slug: string) {
  const positions = [tie.ida, tie.vuelta]
    .filter((leg): leg is BracketMatch => leg !== null)
    .map((leg) => leg.equipo_local_slug === slug ? leg.posicion_local : leg.posicion_visitante)
    .filter((position): position is number => position !== null);
  return positions.length ? Math.min(...positions) : Number.MAX_SAFE_INTEGER;
}

function sortTies(ties: Tie[], round: LiguillaTipoFase): Tie[] {
  const quarterOrder = new Map([["1-8", 0], ["2-7", 1], ["3-6", 2], ["4-5", 3]]);
  const semifinalOrder = new Map([["1-4", 0], ["2-3", 1]]);
  return [...ties].sort((left, right) => {
    const leftSeeds = [teamPosition(left, left.equipo_a_slug), teamPosition(left, left.equipo_b_slug)].sort((a, b) => a - b);
    const rightSeeds = [teamPosition(right, right.equipo_a_slug), teamPosition(right, right.equipo_b_slug)].sort((a, b) => a - b);
    if (round === "CUARTOS_FINAL") {
      const leftRank = quarterOrder.get(leftSeeds.join("-")) ?? 99;
      const rightRank = quarterOrder.get(rightSeeds.join("-")) ?? 99;
      if (leftRank !== rightRank) return leftRank - rightRank;
    }
    if (round === "SEMIFINAL") {
      const leftPair = leftSeeds.filter(Number.isFinite).join("-");
      const rightPair = rightSeeds.filter(Number.isFinite).join("-");
      const leftRank = semifinalOrder.get(leftPair) ?? 99;
      const rightRank = semifinalOrder.get(rightPair) ?? 99;
      if (leftRank !== rightRank) return leftRank - rightRank;
    }
    return leftSeeds[0] - rightSeeds[0]
      || leftSeeds[1] - rightSeeds[1]
      || left.equipo_a_slug.localeCompare(right.equipo_a_slug);
  });
}

function TieCard({ tie, roundIndex, style }: { tie: Tie; roundIndex: number; style: CSSProperties }) {
  const teams = [tie.equipo_a_slug, tie.equipo_b_slug]
    .map((slug) => ({ slug, position: teamPosition(tie, slug) }))
    .sort((left, right) => left.position - right.position || left.slug.localeCompare(right.slug));
  const goalsInLeg = (leg: BracketMatch | null, slug: string) => {
    if (!leg || leg.goles_local_final === null || leg.goles_visitante_final === null) return "–";
    return leg.equipo_local_slug === slug ? leg.goles_local_final : leg.goles_visitante_final;
  };
  const globalGoals = (slug: string) => slug === tie.marcador_global.equipo_a_slug
    ? tie.marcador_global.goles_equipo_a
    : tie.marcador_global.goles_equipo_b;
  const advancingSlug = tie.clasificado_slug ?? null;
  // RN-22: en la Final se muestran tiempo extra (T.E.) y penales (PEN) cuando
  // existen; el global ya incluye el tiempo extra y nunca los penales.
  const extraGoals = (slug: string) => {
    const leg = [tie.vuelta, tie.ida].find((item) => item?.goles_local_tiempo_extra != null);
    if (!leg) return null;
    return leg.equipo_local_slug === slug ? leg.goles_local_tiempo_extra : leg.goles_visitante_tiempo_extra;
  };
  const showExtraTime = extraGoals(tie.equipo_a_slug) != null;
  const penalties = (slug: string) => slug === tie.equipo_a_slug ? tie.penales_equipo_a : tie.penales_equipo_b;
  const showPenalties = tie.penales_equipo_a != null && tie.penales_equipo_b != null;
  const scoreColumns = 3 + (showExtraTime ? 1 : 0) + (showPenalties ? 1 : 0);
  return <article className={`bracket-match-card bracket-match-card--round-${roundIndex}`} role="listitem" style={{ ...style, "--score-columns": scoreColumns } as CSSProperties}>
    <div aria-hidden="true" className="bracket-score-heading"><span></span><span>IDA</span><span>VUELTA</span>{showExtraTime && <span>T.E.</span>}<span>GLOBAL</span>{showPenalties && <span>PEN</span>}</div>
    {teams.map(({ slug, position }) => <div className={`bracket-team-score-row ${advancingSlug === slug ? "bracket-team-score-row--advancing" : ""}`} key={slug}>
      <div className="bracket-team-info"><span className="bracket-position">{position < Number.MAX_SAFE_INTEGER ? `${position}°` : "–"}</span><ClubLogo compact position={position < Number.MAX_SAFE_INTEGER ? position : null} slug={slug} /><span className="bracket-team-name" title={getClubName(slug)}>{getClubName(slug)}</span>{advancingSlug === slug && <span className="sr-only"> (clasificado)</span>}</div>
      <span className="bracket-score-cell">{goalsInLeg(tie.ida, slug)}</span>
      <span className="bracket-score-cell">{goalsInLeg(tie.vuelta, slug)}</span>
      {showExtraTime && <span aria-label={`Tiempo extra ${getClubName(slug)}: ${extraGoals(slug)}`} className="bracket-score-cell">{extraGoals(slug)}</span>}
      <span aria-label={`Global ${getClubName(slug)}: ${globalGoals(slug) ?? "pendiente"}`} className="bracket-score-cell bracket-global-score">{globalGoals(slug) ?? "–"}</span>
      {showPenalties && <span aria-label={`Penales ${getClubName(slug)}: ${penalties(slug)}`} className="bracket-score-cell bracket-penalty-score">({penalties(slug)})</span>}
    </div>)}
  </article>;
}
