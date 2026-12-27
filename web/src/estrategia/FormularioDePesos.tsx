import { useState } from "react";
import {
  ativarPesos,
  type Estrategia,
  type Pesos,
  salvarRascunhoDosPesos,
} from "./fonte";
import { Versionado } from "./Versionado";

const COMPONENTES: [keyof Pesos, string, string][] = [
  ["fit", "Fit", "Quanto a oferta combina com a empresa."],
  [
    "icp_opcional",
    "Critérios opcionais do cliente ideal",
    "Quanto a empresa atende ao que é desejável, mas não obrigatório.",
  ],
  [
    "forca_da_oportunidade",
    "Força da oportunidade",
    "Quão forte é o sinal de que há o que oferecer agora.",
  ],
  [
    "cobertura",
    "Cobertura",
    "Quanto das informações da empresa foi encontrado.",
  ],
];

/** Vazio, negativo ou quebrado não é peso. */
function lerPesos(textos: Record<keyof Pesos, string>): Pesos | null {
  const pesos = {} as Pesos;
  for (const [nome] of COMPONENTES) {
    if (!/^\d{1,3}$/.test(textos[nome].trim())) return null;
    pesos[nome] = Number(textos[nome]);
  }
  return pesos;
}

const resumo = (pesos: Pesos) =>
  `Fit ${pesos.fit}, opcionais ${pesos.icp_opcional}, oportunidade ${pesos.forca_da_oportunidade}, cobertura ${pesos.cobertura}`;

interface PropsDoFormulario {
  partida: Pesos;
  enviando: boolean;
  salvar: (pedido: () => Promise<string>) => void;
}

function NovosPesos({ partida, enviando, salvar }: PropsDoFormulario) {
  const [textos, setTextos] = useState(
    () =>
      Object.fromEntries(
        COMPONENTES.map(([nome]) => [nome, String(partida[nome])]),
      ) as Record<keyof Pesos, string>,
  );
  const [recusa, setRecusa] = useState(false);
  const pesos = lerPesos(textos);
  const soma = pesos
    ? Object.values(pesos).reduce((total, n) => total + n, 0)
    : null;

  return (
    <form
      className="est-pesos"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        if (!pesos || soma !== 100) {
          setRecusa(true);
          return;
        }
        salvar(async () => {
          const r = await salvarRascunhoDosPesos(pesos);
          return r.criada
            ? `Rascunho dos pesos salvo como versão ${r.versao}. Nada mudou ainda.`
            : `Já existe um rascunho com esses pesos: versão ${r.versao}.`;
        });
      }}
    >
      {COMPONENTES.map(([nome, rotulo, explicacao]) => (
        <div key={nome} className="est-peso">
          <label htmlFor={`peso-${nome}`}>{rotulo}</label>
          <input
            id={`peso-${nome}`}
            className="input num"
            type="number"
            inputMode="numeric"
            min={0}
            max={100}
            step={1}
            aria-describedby={`peso-${nome}-explicacao`}
            value={textos[nome]}
            onChange={(e) => {
              setTextos({ ...textos, [nome]: e.target.value });
              setRecusa(false);
            }}
          />
          <p id={`peso-${nome}-explicacao`} className="muted">
            {explicacao}
          </p>
        </div>
      ))}
      <p className="est-soma num">Soma: {soma ?? "incompleta"} de 100</p>
      <button className="btn" type="submit" aria-disabled={enviando}>
        Salvar rascunho
      </button>
      {recusa && (
        <p role="alert" className="est-erro">
          Os pesos precisam ser números inteiros e somar 100.
        </p>
      )}
    </form>
  );
}

interface Props {
  estrategia: Estrategia;
  recarregar: () => void;
}

export function FormularioDePesos({ estrategia, recarregar }: Props) {
  const { ativa, rascunhos, ativacoes } = estrategia.pesos;
  const emUso = ativa ?? estrategia.pesos_iniciais;

  return (
    <Versionado
      id="est-pesos"
      titulo="Pesos da ordem da fila"
      de="dos pesos"
      semNome
      previa={{ tipo: "pesos", ativa: ativa?.versao ?? null }}
      recarregar={recarregar}
      cabecalho={
        <>
          <p className="muted">
            Entre as empresas que passaram, a nota só decide a ordem. Ela não é
            chance de compra. Os valores iniciais são uma hipótese ainda não
            medida.
          </p>
          <p className="est-em-uso">
            Em uso: <strong>{resumo(emUso)}</strong>
            {!ativa && " (iniciais)"}
          </p>
        </>
      }
      formulario={(enviando, salvar) => (
        <NovosPesos partida={emUso} enviando={enviando} salvar={salvar} />
      )}
      rascunhos={rascunhos.map((r) => ({
        versao: r.versao,
        resumo: resumo(r),
      }))}
      ativacoes={ativacoes.map((a) => ({
        versao: a.versao,
        em: a.em,
        extra: ` (${resumo(a)})`,
      }))}
      confirmacao={(versao) => ({
        titulo: `Ativar a versão ${versao} dos pesos?`,
        texto: `Hoje valem: ${resumo(emUso)}. A ordem da fila é refeita com os novos pesos.`,
      })}
      ativar={(versao, _autor, vistas) =>
        ativarPesos(versao, ativa?.versao ?? null, vistas)
      }
      ativado={(versao) => `Pesos na versão ${versao} ativados.`}
    />
  );
}
