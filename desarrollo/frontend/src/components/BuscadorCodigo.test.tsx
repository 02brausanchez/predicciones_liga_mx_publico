import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import BuscadorCodigo from "./BuscadorCodigo";

describe("BuscadorCodigo", () => {
  it("shows and submits a trimmed, uppercase code", () => {
    const onChange = vi.fn();
    const onSearch = vi.fn();
    function SearchHarness() {
      const [value, setValue] = useState("");
      return (
        <BuscadorCodigo
          onChange={(nextValue) => {
            onChange(nextValue);
            setValue(nextValue);
          }}
          onSearch={() => onSearch(value)}
          value={value}
        />
      );
    }

    render(
      <SearchHarness />,
    );

    fireEvent.change(screen.getByLabelText("Código de recompensa"), {
      target: { value: " 6tqjy " },
    });

    expect(onChange).toHaveBeenCalledWith("6TQJY");
    expect(screen.getByDisplayValue("6TQJY")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Validar código" }));
    expect(onSearch).toHaveBeenCalledWith("6TQJY");
  });

  it("only enables valid five-character reward codes", () => {
    const onChange = vi.fn();
    const onSearch = vi.fn();
    const { container, rerender } = render(
      <BuscadorCodigo
        onChange={onChange}
        onSearch={onSearch}
        value="01IO?"
      />,
    );
    const submit = container.querySelector("button");
    expect(submit?.disabled).toBe(true);

    rerender(
      <BuscadorCodigo
        onChange={onChange}
        onSearch={onSearch}
        value="6TQJY"
      />,
    );
    expect(submit?.disabled).toBe(false);
  });
});
