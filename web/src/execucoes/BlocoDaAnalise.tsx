// O passo da análise de uma empresa (issue 512). Só o resumo é anunciado pelo leitor de tela, e só
// quando muda; os detalhes ficam fora da região anunciada.
import type { Analise, OfertaDaAnalise, SituacaoDaAnalise } from "./analise";
import {
  desfechoDoPasso,
  fraseDaIa,
  fraseDoAlvo,
  fraseDoCodigo,
  fraseDoMotivo,
  fraseDoSite,
  nomeDoPasso,
  resumoDaAnalise,
  rotuloDaOferta,
} from "./analiseFrases";
import { EstadoTag } from "./rotulos";

/** A releitura que traz a análise tira o botão da tela: o foco vai para o título do bloco. */
function focoNoTituloAoSair(botao: HTMLButtonElement | null) {
  if (!botao) return;
  return () => {
    if (document.activeElement === botao)
      botao.closest("section")?.querySelector("h2")?.focus();
  };
}

/** O botão de quando a tela parou de conferir; o título da seção precisa aceitar foco. */
export function RecarregarAnalise({ aoClicar }: { aoClicar: () => void }) {
  return (
    <div>
      <button
        type="button"
        className="btn ghost sm"
        ref={focoNoTituloAoSair}
        onClick={aoClicar}
      >
        Recarregar a análise
      </button>
    </div>
  );
}

function Passos({ passos }: { passos: Analise["passos"] }) {
  if (passos.length === 0) return null;
  return (
    <>
      <h3>Passos encerrados</h3>
      <ul className="exec-eventos">
        {passos.map(({ chave, passo, estado, codigo }) => (
          <li key={chave}>
            {`${nomeDoPasso(passo)}: ${desfechoDoPasso(estado)}.${codigo ? ` ${fraseDoCodigo(codigo)}` : ""}`}
          </li>
        ))}
      </ul>
    </>
  );
}

function Oferta({
  oferta,
  titulo,
}: {
  oferta: OfertaDaAnalise;
  titulo: string;
}) {
  // Motivos repetidos ou desconhecidos não repetem a mesma frase.
  const motivos = [...new Set(oferta.motivos.map(fraseDoMotivo))];
  return (
    <>
      <h3>{titulo}</h3>
      <p>
        <EstadoTag rotulo={rotuloDaOferta(oferta.estado)} />
      </p>
      <ul className="exec-eventos">
        {motivos.map((frase) => (
          <li key={frase}>{frase}</li>
        ))}
      </ul>
      {oferta.codigo_da_ia && <p>{fraseDaIa(oferta.codigo_da_ia)}</p>}
    </>
  );
}

function Detalhes({ analise }: { analise: Analise }) {
  const { passos, ofertas, situacao_do_alvo, situacao_do_site } = analise;
  const alvo = situacao_do_alvo && fraseDoAlvo(situacao_do_alvo);
  return (
    <>
      <Passos passos={passos} />
      {alvo && <p>{alvo}</p>}
      {situacao_do_site && <p>{fraseDoSite(situacao_do_site)}</p>}
      {ofertas.map((oferta, i) => (
        <Oferta
          key={oferta.chave}
          oferta={oferta}
          titulo={
            ofertas.length === 1
              ? "Oportunidade"
              : `Oportunidade ${i + 1} de ${ofertas.length}`
          }
        />
      ))}
    </>
  );
}

export function BlocoDaAnalise({
  analise,
  situacao,
  aoRecarregar,
}: {
  analise: Analise | null;
  situacao: SituacaoDaAnalise;
  aoRecarregar: () => void;
}) {
  return (
    <section className="card exec-bloco" aria-labelledby="iv-analise">
      <h2 id="iv-analise" tabIndex={-1}>
        Análise
      </h2>
      <p role="status">{resumoDaAnalise(situacao, analise)}</p>
      {(situacao === "leitura_desligada" || situacao === "nao_apareceu") && (
        <RecarregarAnalise aoClicar={aoRecarregar} />
      )}
      {analise && <Detalhes analise={analise} />}
    </section>
  );
}
