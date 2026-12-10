import { render, type RenderOptions } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { AppProviders } from "@/providers";

/** Exposes the current location for assertions. */
export function LocationProbe() {
  const loc = useLocation();
  return <span data-testid="location" hidden>{loc.pathname + loc.search}</span>;
}

export function renderWithProviders(ui: ReactElement, { route = "/", ...opts }: { route?: string } & Omit<RenderOptions, "wrapper"> = {}) {
  const Wrapper = ({ children }: { children: ReactNode }) => (
    <MemoryRouter initialEntries={[route]}>
      <AppProviders>
        {children}
        <LocationProbe />
      </AppProviders>
    </MemoryRouter>
  );
  return render(ui, { wrapper: Wrapper, ...opts });
}
