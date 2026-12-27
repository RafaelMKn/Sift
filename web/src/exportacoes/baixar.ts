import type { Arquivo } from "./tipos";

/** O texto já vem com o BOM; o Blob o grava em UTF-8 sem tocar em nada. */
export function baixar({ nome, conteudo }: Arquivo) {
  const url = URL.createObjectURL(
    new Blob([conteudo], { type: "text/csv;charset=utf-8" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = nome;
  document.body.append(link);
  link.click();
  link.remove();
  // Revogar na hora pode cancelar o download em alguns navegadores.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
