interface GoalPickerProps {
  label: string;
  value: number;
  disabled: boolean;
  onChange: (value: number) => void;
}

export default function GoalPicker({
  label,
  value,
  disabled,
  onChange,
}: GoalPickerProps) {
  return (
    <fieldset className="flex items-center gap-0 sm:gap-1" disabled={disabled}>
      <legend className="sr-only">{label}</legend>
      <button
        aria-label={`Restar gol ${label}`}
        className="grid h-11 w-11 place-items-center rounded-full border border-slate-300 bg-white text-lg font-black text-slate-700 transition hover:border-accent disabled:cursor-not-allowed disabled:opacity-40 dark:border-slate-600 dark:bg-slate-900 dark:text-white"
        disabled={disabled || value <= 0}
        onClick={() => onChange(Math.max(0, value - 1))}
        type="button"
      >
        −
      </button>
      <output
        aria-label={`Goles ${label}`}
        className="grid h-12 w-9 place-items-center rounded-xl border border-slate-200 bg-slate-50 text-2xl font-black tabular-nums text-ink dark:border-slate-700 dark:bg-slate-950 dark:text-white"
      >
        {value}
      </output>
      <button
        aria-label={`Sumar gol ${label}`}
        className="grid h-11 w-11 place-items-center rounded-full border border-slate-300 bg-white text-lg font-black text-slate-700 transition hover:border-accent disabled:cursor-not-allowed disabled:opacity-40 dark:border-slate-600 dark:bg-slate-900 dark:text-white"
        disabled={disabled || value >= 15}
        onClick={() => onChange(Math.min(15, value + 1))}
        type="button"
      >
        +
      </button>
    </fieldset>
  );
}
