// One of a few choices, side by side.

interface SwitchProps<T extends string> {
  readonly label: string;
  readonly options: readonly { readonly id: T; readonly label: string }[];
  readonly selected: T;
  readonly onSelect: (id: T) => void;
}

export function Switch<T extends string>({ label, options, selected, onSelect }: SwitchProps<T>) {
  return (
    <div className="switch" role="group" aria-label={label}>
      {options.map((option) => (
        <button
          key={option.id}
          type="button"
          aria-pressed={option.id === selected}
          onClick={() => {
            onSelect(option.id);
          }}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
