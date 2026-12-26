import type { KeyboardEvent } from "react";

/** Enter segurado repete o keydown, e cada um viraria um clique: só o primeiro vale. */
export function semRepeticao(e: KeyboardEvent) {
  if (e.repeat && e.key === "Enter") e.preventDefault();
}
