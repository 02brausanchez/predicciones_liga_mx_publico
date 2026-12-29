interface BuscadorCodigoProps {
  value: string;
  isLoading?: boolean;
  onChange: (value: string) => void;
  onSearch: () => void;
}

export default function BuscadorCodigo({
  value,
  isLoading = false,
  onChange,
  onSearch,
}: BuscadorCodigoProps) {
  return (
    <form
      className="flex flex-col gap-3 sm:flex-row sm:items-end"
      onSubmit={(event) => {
        event.preventDefault();
        onSearch();
      }}
    >
      <label className="flex-1">
        <span className="mb-2 block text-sm font-bold">
          Código de recompensa (5 caracteres)
        </span>
        <input
          aria-label="Código de recompensa"
          autoCapitalize="characters"
          autoComplete="off"
          className="min-h-12 w-full rounded-xl border border-slate-300 bg-white px-4 py-3 font-mono text-lg uppercase tracking-[0.3em] dark:border-slate-700 dark:bg-slate-950"
          disabled={isLoading}
          inputMode="text"
          maxLength={5}
          onChange={(event) => onChange(event.target.value.trim().toUpperCase())}
          pattern="[A-HJ-NP-Z2-9]{5}"
          placeholder="ABC23"
          required
          value={value}
        />
      </label>
      <button
        className="min-h-12 rounded-xl bg-accent px-5 py-3 font-bold text-on-accent disabled:opacity-50 sm:shrink-0"
        disabled={isLoading || !/^[A-HJ-NP-Z2-9]{5}$/.test(value)}
        type="submit"
      >
        {isLoading ? "Buscando…" : "Validar código"}
      </button>
    </form>
  );
}
