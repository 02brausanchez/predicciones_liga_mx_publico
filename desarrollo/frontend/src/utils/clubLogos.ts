import logoCatalog from "../assets/logos_clubes/included-logos.json";

interface ClubLogoEntry {
  slug: string;
  name: string;
  filename: string;
}

const catalog = logoCatalog as ClubLogoEntry[];
const CLUB_LOGO_BASE = `${import.meta.env.BASE_URL}logos/clubes`;
const aliases: Record<string, string[]> = {
  atlas: ["Atlas FC", "Zorros"],
  "atletico-san-luis": [
    "Atlético de San Luis",
    "Atletico de San Luis",
    "Atlético San Luis",
    "Atletico San Luis",
  ],
  "cd-guadalajara": [
    "Chivas Guadalajara",
    "Chivas",
    "Guadalajara",
    "Club Deportivo Guadalajara",
    "CD Guadalajara",
  ],
  "club-america": [
    "Club América",
    "Club America",
    "América",
    "America",
    "CF América",
  ],
  "club-leon": ["Club León", "Club Leon", "León", "Leon", "León FC"],
  "club-tijuana": [
    "Club Tijuana",
    "Tijuana",
    "Xolos",
    "Xolos de Tijuana",
  ],
  "cruz-azul": ["Cruz Azul FC", "La Máquina", "La Maquina"],
  "fc-juarez": [
    "FC Juárez",
    "FC Juarez",
    "Juárez",
    "Juarez",
    "Bravos de Juárez",
    "Bravos",
  ],
  monterrey: ["CF Monterrey", "Rayados", "Rayados de Monterrey"],
  necaxa: ["Club Necaxa", "Rayos"],
  pachuca: ["CF Pachuca", "Tuzos"],
  puebla: ["Club Puebla", "Puebla FC", "La Franja"],
  "pumas-unam": [
    "Pumas UNAM",
    "Pumas",
    "UNAM",
    "Club Universidad Nacional",
  ],
  "queretaro-fc": [
    "Querétaro FC",
    "Queretaro FC",
    "Querétaro",
    "Queretaro",
    "Gallos Blancos",
  ],
  "santos-laguna": ["Santos Laguna", "Santos", "Guerreros"],
  "tigres-uanl": ["Tigres UANL", "Tigres", "UANL"],
  toluca: ["Deportivo Toluca", "Diablos Rojos", "Diablos"],
  atlante: ["Atlante FC"],
};

function normalizeClubName(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/&/g, " y ")
    .replace(/[^a-z0-9]+/g, " ")
    .trim()
    .replace(/\s+/g, " ");
}

const slugByAlias = new Map<string, string>();
for (const club of catalog) {
  slugByAlias.set(normalizeClubName(club.slug), club.slug);
  slugByAlias.set(normalizeClubName(club.name), club.slug);
  for (const alias of aliases[club.slug] ?? []) {
    slugByAlias.set(normalizeClubName(alias), club.slug);
  }
}

function resolveClub(slugOrName: string): ClubLogoEntry | undefined {
  const slug = slugByAlias.get(normalizeClubName(slugOrName));
  return catalog.find((club) => club.slug === slug);
}

export function getClubLogo(slugOrName: string): string | undefined {
  const entry = resolveClub(slugOrName);
  return entry ? `${CLUB_LOGO_BASE}/${entry.filename}` : undefined;
}

export function getClubName(slugOrName: string): string {
  const entry = resolveClub(slugOrName);
  if (entry) {
    return entry.name;
  }

  const fallback = normalizeClubName(slugOrName)
    .split(" ")
    .filter(Boolean)
    .map((word) => `${word[0]?.toUpperCase()}${word.slice(1)}`)
    .join(" ");
  return fallback || "Equipo";
}
