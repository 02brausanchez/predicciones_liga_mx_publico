import { useTheme } from "../hooks/useTheme";
import { useOnlineStatus } from "../hooks/useOnlineStatus";
import pequesLogo from "../assets/logos_negocios/los-peques.png";
import milenioLogo from "../assets/logos_negocios/el-nuevo-milenio.png";

const businessLogos: Record<string, string> = {
  "los-peques": pequesLogo,
  "el-nuevo-milenio": milenioLogo,
};

interface AppHeaderProps {
  businessSlug?: string;
  businessName?: string;
  businessLogo?: string;
  homeHref?: string;
  showConnectivity?: boolean;
}

export default function AppHeader({
  businessSlug,
  businessName,
  businessLogo,
  homeHref,
  showConnectivity = false,
}: AppHeaderProps) {
  const { theme, toggleTheme } = useTheme();
  const { online, pendingCount, lastSync, storageError } =
    useOnlineStatus(showConnectivity);
  const logo = businessLogo ?? (businessSlug ? businessLogos[businessSlug] : undefined);

  return (
    <header className="border-b border-slate-200/80 bg-white/80 backdrop-blur-xl dark:border-slate-800 dark:bg-slate-950/75">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
        <a
          aria-label="Sistema de predicciones Liga MX"
          className="flex min-w-0 items-center gap-3"
          href={homeHref ?? (businessSlug ? `/p/${businessSlug}` : "/personal")}
        >
          {logo ? (
            <img
              alt={`Logo ${businessName ?? ""}`}
              className="h-12 w-12 rounded-2xl object-contain p-1"
              src={logo}
            />
          ) : (
            <span className="grid h-12 w-12 place-items-center rounded-2xl bg-brand-600 text-lg font-black text-white">
              LMX
            </span>
          )}
          <span className="min-w-0">
            <span className="block truncate text-sm font-bold text-slate-500 dark:text-slate-400">
              Predicciones Liguilla
            </span>
            <span className="block truncate text-lg font-black text-ink dark:text-white">
              {businessName ?? "Liga MX"}
            </span>
          </span>
        </a>
        {showConnectivity && (
          <div className="max-w-28 min-w-0 text-right text-[10px] sm:max-w-none sm:text-xs">
            <p
              aria-live="polite"
              className={`font-extrabold ${
                online ? "text-emerald-700 dark:text-emerald-300" : "text-amber-700 dark:text-amber-300"
              }`}
              role="status"
            >
              <span aria-hidden="true">{online ? "●" : "●"}</span>{" "}
              {online ? "En línea" : "Sin conexión"}
            </p>
            <p
              className="mt-1 truncate text-slate-500 dark:text-slate-400"
              title={
                lastSync
                  ? `Última sincronización: ${new Intl.DateTimeFormat("es-MX", {
                    dateStyle: "short",
                    timeStyle: "short",
                    }).format(new Date(lastSync))}`
                  : "Sin sincronizaciones"
              }
            >
              Sinc.{" "}
              {lastSync
                ? new Intl.DateTimeFormat("es-MX", {
                    dateStyle: "short",
                    timeStyle: "short",
                  }).format(new Date(lastSync))
                : "—"}
            </p>
            <p className="truncate text-slate-500 dark:text-slate-400">
              {pendingCount} pend.
            </p>
            {storageError && (
              <p className="text-rose-700 dark:text-rose-300" role="alert">
                Error de almacenamiento local
              </p>
            )}
          </div>
        )}
        <button
          aria-label={theme === "dark" ? "Activar tema claro" : "Activar tema oscuro"}
          aria-pressed={theme === "dark"}
          className="inline-flex shrink-0 items-center gap-2 rounded-full border border-slate-200 bg-white px-4 py-2 text-sm font-bold text-slate-700 shadow-sm transition hover:border-brand-500 hover:text-brand-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:text-brand-100"
          onClick={toggleTheme}
          type="button"
        >
          <span aria-hidden="true">{theme === "dark" ? "☀" : "◐"}</span>
          <span className="hidden sm:inline">
            {theme === "dark" ? "Tema claro" : "Tema oscuro"}
          </span>
        </button>
      </div>
    </header>
  );
}
