// Um bloco de confirmação do site por unidade, dentro dos Gates (issue 373).
import type { GatesDaOferta } from "../dossie";
import { comBloqueioNovo } from "../Gates";
import { municipio } from "../rotulos";
import { NOMES_DOS_GATES } from "../rotulosDosGates";
import { enderecoProtegido, nomeDoAlvo } from "../Secoes";
import type { Campo, DetalheDaEmpresa, Unidade } from "../tipos";
import { ConfirmacaoSite } from "./ConfirmacaoSite";

/** Os valores lidos de um campo, sem repetir; nulo quando não há nenhum. */
function lidos(campo: Campo, texto: (valor: string) => string = String) {
  const valores = campo.leituras.flatMap(({ valor }) =>
    valor ? [texto(valor)] : [],
  );
  return [...new Set(valores)].join(" / ") || null;
}

function cadastroDa(empresa: DetalheDaEmpresa, unidade: Unidade) {
  // Com uma unidade só, o que ela não traz vem da empresa. Com várias, o valor
  // da empresa pode ser de outra unidade.
  const campo = (nome: "uf" | "municipio") =>
    unidade[nome].leituras.length > 0 || empresa.unidades.length > 1
      ? unidade[nome]
      : empresa[nome];
  return {
    nome: empresa.nome.valor,
    municipio: lidos(campo("municipio"), municipio),
    uf: lidos(campo("uf")),
    enderecoProtegido: enderecoProtegido(empresa),
  };
}

/** O que os gates gravados da unidade ainda pedem, fora a identidade. */
function pendenciasDe(ofertas: readonly GatesDaOferta[]) {
  const itens = ofertas.flatMap((o) =>
    o.gates
      .filter(
        (g) =>
          g.gate !== "identidade" &&
          (g.resultado !== "passou" || comBloqueioNovo(o, g)),
      )
      .map((g) => {
        const nome = NOMES_DOS_GATES[g.gate] ?? "Gate não reconhecido";
        return ofertas.length > 1 ? `${nome} (${o.nome ?? o.oferta_id})` : nome;
      }),
  );
  return [...new Set(itens)];
}

const identidadesDe = (ofertas: readonly GatesDaOferta[]) =>
  ofertas.flatMap((o) =>
    o.gates.filter((g) => g.gate === "identidade").map((g) => g.resultado),
  );

export function SitesDasUnidades({
  empresa,
  gates,
  leitura,
  aoMudar,
}: {
  empresa: DetalheDaEmpresa;
  gates: readonly GatesDaOferta[];
  /** A leitura de sites da instalação; nulo quando não se sabe. */
  leitura: boolean | null;
  aoMudar: () => void;
}) {
  const { unidades } = empresa;
  return unidades.map((u) => {
    const id = u.establishment_id;
    const ofertas = gates.filter((o) => o.establishment_id === id);
    return (
      <ConfirmacaoSite
        key={id}
        alvoId={id}
        cadastro={cadastroDa(empresa, u)}
        unidade={unidades.length > 1 ? nomeDoAlvo(unidades, id) : undefined}
        pendencias={pendenciasDe(ofertas)}
        identidadeNosGates={identidadesDe(ofertas)}
        leitura={leitura}
        aoMudar={aoMudar}
      />
    );
  });
}
