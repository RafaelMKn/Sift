import { render } from "@testing-library/react";
import { type ReactElement, StrictMode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

export { screen, within } from "@testing-library/react";
export { default as userEvent } from "@testing-library/user-event";

export function renderComRota(
  ui: ReactElement,
  { rota = "/", caminho = "*", strict = false } = {},
) {
  const router = (
    <MemoryRouter initialEntries={[rota]}>
      <Routes>
        <Route path={caminho} element={ui} />
      </Routes>
    </MemoryRouter>
  );
  return render(strict ? <StrictMode>{router}</StrictMode> : router);
}
