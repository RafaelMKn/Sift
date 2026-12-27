/** Uma exportação do histórico, sem os valores, e o "baixar de novo". */
import { useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useCarregar } from "../hooks";
import { Dialogo } from "../listas/Dialogo";
import { dataHora } from "../pages/loja/formato";
import { baixar } from "./baixar";
import { api } from "./fonte";
import { contagens } from "./Historico";
import { Grupos } from "./Leads";
import { ResultadoDaGeracao } from "./Resultado";
import { FINALIDADES, type Resultado } from "./tipos";
import "./Exportacoes.css";

function Registro({ id }: { id: string }) {
  const { dados, erro, carregando, recarregar } = useCarregar(
    () => api.obter(id),
    [id],
  );
  const [confirmando, setConfirmando] = useState(false);
  const [feito, setFeito] = useState<{
    resultado: Resultado;
    vez: number;
  } | null>(null);
  const titulo = useRef<HTMLHeadingElement>(null);
  return (
    <div className="page listas">
      <nav className="listas-voltar" aria-label="Localização">
        <Link to="/exportacoes">Exportações</Link>
        <span aria-hidden="true">›</span>
        <span aria-current="page">Registro</span>
      </nav>
      <header className="page-head">
        <div>
          <h1 ref={titulo} tabIndex={-1}>
            Exportação
          </h1>
          {dados && (
            <p>
              {FINALIDADES[dados.finalidade]} · {dataHora(dados.criado_em)} ·{" "}
              {contagens(dados)} · Versão das colunas:{" "}
              {dados.versao_das_colunas}
            </p>
          )}
        </div>
        {dados && (
          <div className="exportar-repetir">
            <button
              type="button"
              className="btn"
              aria-describedby="exportar-repetir-nota"
              onClick={() => setConfirmando(true)}
            >
              Baixar de novo
            </button>
            <p id="exportar-repetir-nota">
              A repetição usa os mesmos Leads desta exportação, inclusive quem
              saiu da lista depois. Quem perdeu a qualificação ou foi bloqueado
              fica de fora.
            </p>
          </div>
        )}
      </header>
      {carregando && <p role="status">Carregando a exportação…</p>}
      {!carregando && erro && (
        <div className="card listas-secao listas-falha" role="alert">
          <p>{erro}</p>
          <button
            type="button"
            className="btn ghost"
            onClick={() => {
              titulo.current?.focus();
              recarregar();
            }}
          >
            Tentar de novo
          </button>
        </div>
      )}
      {dados && feito && (
        <ResultadoDaGeracao
          key={feito.vez}
          resultado={feito.resultado}
          nomes={dados.itens}
        />
      )}
      {dados && (
        <section className="card listas-secao" aria-labelledby="registro-leads">
          <h2 id="registro-leads">Leads deste pedido</h2>
          <p className="muted">
            O registro não guarda os valores que saíram no arquivo.
          </p>
          <Grupos itens={dados.itens} />
        </section>
      )}
      {confirmando && (
        <Dialogo
          titulo="Baixar de novo"
          confirmar="Conferir e baixar"
          destino={titulo}
          aoFechar={() => setConfirmando(false)}
          aoConfirmar={async () => {
            const resultado = await api.repetir(id);
            if (resultado.arquivo) baixar(resultado.arquivo);
            setFeito((antes) => ({ resultado, vez: (antes?.vez ?? 0) + 1 }));
          }}
        >
          <p>
            Os Leads são conferidos outra vez, com as regras de agora, e quem
            deixou de passar fica fora. Isso entra no histórico como uma nova
            exportação.
          </p>
          <p>O arquivo é baixado neste computador e não é enviado a ninguém.</p>
        </Dialogo>
      )}
    </div>
  );
}

export default function Exportacao() {
  const { id = "" } = useParams();
  return <Registro key={id} id={id} />;
}
