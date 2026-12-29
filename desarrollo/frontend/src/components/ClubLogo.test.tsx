import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import ClubLogo from "./ClubLogo";

describe("ClubLogo", () => {
  it("falls back to readable initials when an image fails", () => {
    render(<ClubLogo slug="club-america" position={1} />);

    fireEvent.error(screen.getByAltText("Escudo Club América"));

    expect(screen.getByLabelText("Escudo Club América").textContent).toBe("CA");
  });
});
