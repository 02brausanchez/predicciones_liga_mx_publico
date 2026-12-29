import { describe, expect, it } from "vitest";
import catalog from "../assets/logos_clubes/included-logos.json";
import { getClubLogo, getClubName } from "./clubLogos";

describe("club logo aliases", () => {
  it.each([
    ["Atlas", "atlas-logo-footylogos.png", "Atlas"],
    ["Chivas Guadalajara", "cd-guadalajara-logo-footylogos.png", "Chivas Guadalajara"],
    ["Club América", "club-america-logo-footylogos.png", "Club América"],
    ["Pumas UNAM", "pumas-unam-logo-footylogos.png", "Pumas UNAM"],
    ["Tigres UANL", "tigres-uanl-logo-footylogos.png", "Tigres UANL"],
    ["FC Juárez", "fc-juarez-logo-footylogos.png", "FC Juárez"],
    ["Atlético San Luis", "atletico-san-luis-logo-footylogos.png", "Atlético San Luis"],
    ["ATLETICO DE SAN LUIS", "atletico-san-luis-logo-footylogos.png", "Atlético San Luis"],
    ["Querétaro FC", "queretaro-fc-logo-footylogos.png", "Querétaro FC"],
    ["Club León", "club-leon-logo-footylogos.png", "Club León"],
    ["Club Tijuana", "club-tijuana-logo-footylogos.png", "Club Tijuana (Los Xolos)"],
    ["Santos Laguna", "santos-laguna-logo-footylogos.png", "Santos Laguna"],
    ["Monterrey", "monterrey-logo-footylogos.png", "Monterrey"],
    ["Pachuca", "pachuca-logo-footylogos.png", "Pachuca"],
    ["Necaxa", "necaxa-logo-footylogos.png", "Necaxa"],
    ["Puebla", "puebla-logo-footylogos.png", "Puebla"],
    ["Atlante", "atlante-logo-footylogos.png", "Atlante"],
    ["Cruz Azul", "cruz-azul-logo-footylogos.png", "Cruz Azul"],
    ["Toluca", "toluca-logo-footylogos.png", "Toluca"],
    ["Xolos de Tijuana", "club-tijuana-logo-footylogos.png", "Club Tijuana (Los Xolos)"],
    ["Rayados", "monterrey-logo-footylogos.png", "Monterrey"],
    ["Tuzos", "pachuca-logo-footylogos.png", "Pachuca"],
    ["Gallos Blancos", "queretaro-fc-logo-footylogos.png", "Querétaro FC"],
  ])("resolves %s to the canonical club", (alias, filename, name) => {
    expect(getClubLogo(alias)).toBe(`/logos/clubes/${filename}`);
    expect(getClubName(alias)).toBe(name);
  });

  it("returns a readable fallback for unknown names", () => {
    expect(getClubLogo("unknown-team")).toBeUndefined();
    expect(getClubName("unknown-team")).toBe("Unknown Team");
    expect(getClubName("")).toBe("Equipo");
  });

  it("maps every canonical catalog slug to its official image", () => {
    for (const club of catalog) {
      expect(getClubLogo(club.slug)).toBe(
        `/logos/clubes/${club.filename}`,
      );
      expect(getClubName(club.slug)).toBe(club.name);
    }
  });
});
