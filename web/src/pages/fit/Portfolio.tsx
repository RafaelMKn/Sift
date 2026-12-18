export function AvisoFitSemNotas({
  motivo,
  leads,
  ofertas,
  aoAbrirPortfolio,
}: {
  motivo: string | null;
  leads: number;
  ofertas: number;
  aoAbrirPortfolio: () => void;
}) {
  return (
    <div className="card fit-aviso">
      <div role="status">
        <h2>
          {ofertas
            ? "Nenhuma nota de fit para as ofertas ativas"
            : "Nenhuma oferta ativa"}
        </h2>
        <p>
          {ofertas
            ? motivo || "Ainda não há notas de fit para exibir."
            : "Crie uma oferta ou reative uma arquivada para avaliar os leads."}
        </p>
        {ofertas > 0 && (
          <p className="muted num">
            {leads} leads na fila · {ofertas} ofertas ativas
          </p>
        )}
      </div>
      <button className="btn ghost sm" type="button" onClick={aoAbrirPortfolio}>
        Gerenciar portfólio
      </button>
    </div>
  );
}
