import { useEffect, useState } from "react";
import { getClubLogo, getClubName } from "../utils/clubLogos";

interface ClubLogoProps {
  slug: string;
  position: number | null;
  compact?: boolean;
  /** Escudo destacado (por ejemplo, el campeón de la Liguilla). */
  large?: boolean;
}

export default function ClubLogo({
  slug,
  position,
  compact = false,
  large = false,
}: ClubLogoProps) {
  const src = getClubLogo(slug);
  const clubName = getClubName(slug);
  const [imageFailed, setImageFailed] = useState(false);

  useEffect(() => {
    setImageFailed(false);
  }, [slug, src]);

  const fallback = clubName
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word[0])
    .join("")
    .toUpperCase();

  if (compact) {
    return (
      <div className="grid h-7 w-7 shrink-0 place-items-center">
        {src && !imageFailed ? (
          <img
            alt={`Escudo ${clubName}`}
            className="h-full w-full object-contain"
            onError={() => setImageFailed(true)}
            src={src}
          />
        ) : (
          <span
            aria-label={`Escudo ${clubName}`}
            className="text-center text-[9px] font-black"
          >
            {fallback || "?"}
          </span>
        )}
      </div>
    );
  }

  return (
    <div className="flex min-w-0 flex-col items-center gap-2">
      <div
        className={`grid place-items-center rounded-2xl bg-slate-100 dark:bg-slate-800 ${
          large
            ? "h-28 w-28 p-3 sm:h-36 sm:w-36 sm:p-4"
            : "h-16 w-16 p-2 sm:h-20 sm:w-20 sm:p-3"
        }`}
      >
        {src && !imageFailed ? (
          <img
            alt={`Escudo ${clubName}`}
            className="h-full w-full object-contain"
            onError={() => setImageFailed(true)}
            src={src}
          />
        ) : (
          <span aria-label={`Escudo ${clubName}`} className="text-center text-xs font-black">
            {fallback || "?"}
          </span>
        )}
      </div>
      <span className="max-w-full rounded-full bg-slate-100 px-2.5 py-1 text-center text-xs font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
        {position ? `${position}° lugar` : "Liguilla"}
      </span>
    </div>
  );
}
