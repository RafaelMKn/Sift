// Os critérios do cliente ideal em palavras (issue 560). A forma gravada é
// `campo:operador:valor`, a mesma que `criterios_icp.ler` lê no servidor. O que foge dela, ou usa
// campo, operador ou tipo de negócio que a tela não conhece, não ganha frase.
import { ROTULO_TIPO } from "../prospeccao/rotulos";
import { TIPOS_NEGOCIO, type TipoNegocio } from "../prospeccao/tipos";

const OU = new Intl.ListFormat("pt-BR", { type: "disjunction" });

interface Campo {
  rotulo: string;
  /** A frase de `presente`. */
  presente: string;
  /** O que o campo é, para a ajuda do formulário. */
  ajuda: string;
  /** Um critério que o salvar aceita. */
  exemplo: string;
}

interface Operador {
  frase: (campo: Campo, valores: string[]) => string;
  ajuda: string;
  exemplo: string;
}

// `tests/test_web_criterios_em_palavras.py` lê as duas tabelas e compara com o servidor.
export const CAMPOS: Record<string, Campo> = {
  uf: {
    rotulo: "Estado",
    presente: "Tem estado informado",
    ajuda: "estado, pela sigla",
    exemplo: "uf:um_de:RJ,SP",
  },
  municipio_codigo: {
    rotulo: "Município (código)",
    presente: "Tem município informado",
    ajuda: "município, pelo código",
    exemplo: "municipio_codigo:um_de:6001",
  },
  cnae_principal: {
    rotulo: "Atividade principal (CNAE)",
    presente: "Tem atividade principal informada",
    ajuda: "atividade principal, o CNAE sem ponto",
    exemplo: "cnae_principal:um_de:8630503",
  },
  tipo_negocio: {
    rotulo: "Tipo de negócio",
    presente: "Tem tipo de negócio informado",
    ajuda: `tipo de negócio (${OU.format(TIPOS_NEGOCIO)}); não vale nos obrigatórios`,
    exemplo: "tipo_negocio:um_de:ecommerce,saas",
  },
  perfil_social: {
    rotulo: "Rede social",
    presente: "Tem rede social",
    ajuda: "rede social, como rede/nome",
    exemplo: "perfil_social:um_de:instagram/loja",
  },
  telefone: {
    rotulo: "Telefone",
    presente: "Tem telefone",
    ajuda: "telefone; use presente ou o começo (país e DDD)",
    exemplo: "telefone:comeca_com:5521",
  },
  email: {
    rotulo: "E-mail",
    presente: "Tem e-mail",
    ajuda: "e-mail; use presente ou o começo (a parte antes do @)",
    exemplo: "email:comeca_com:contato@",
  },
};

export const OPERADORES: Record<string, Operador> = {
  um_de: {
    frase: (campo, valores) => `${campo.rotulo}: ${OU.format(valores)}`,
    ajuda: "é um destes; separe os valores com vírgula",
    exemplo: "uf:um_de:ES,RJ,SP",
  },
  comeca_com: {
    frase: (campo, [valor]) => `${campo.rotulo} começa com ${valor}`,
    ajuda: "começa com",
    exemplo: "cnae_principal:comeca_com:86",
  },
  presente: {
    frase: (campo) => campo.presente,
    ajuda: "tem o dado informado, sem valor",
    exemplo: "email:presente",
  },
};

// O `strip()` do servidor também tira separadores de controle (U+001C a U+001F e U+0085), que o
// `trim()` daqui deixa passar.
const NAS_PONTAS = /^[\s\p{Cc}]|[\s\p{Cc}]$/u;

/** Os valores como o servidor os separa; `null` quando ele recusaria o critério. */
function valoresDe(operador: string, valor: string | null) {
  // `presente` não leva valor, nem o `:` depois dele.
  if (operador === "presente") return valor === null ? [] : null;
  if (valor === null) return null;
  const valores = operador === "um_de" ? valor.split(",") : [valor];
  return valores.every((v) => v !== "" && !NAS_PONTAS.test(v)) ? valores : null;
}

/** O tipo de negócio é gravado em código: `um_de` mostra o nome; o começo fica como está. */
function comNomes(operador: string, valores: string[]) {
  if (operador !== "um_de")
    return valores.every((v) => TIPOS_NEGOCIO.some((t) => t.startsWith(v)))
      ? valores
      : null;
  return valores.every((v) => Object.hasOwn(ROTULO_TIPO, v))
    ? valores.map((v) => ROTULO_TIPO[v as TipoNegocio])
    : null;
}

/** A frase do critério, ou `null` quando a tela não sabe dizê-lo. */
export function fraseDoCriterio(criterio: string): string | null {
  // Só os dois primeiros `:` separam: o resto é o valor.
  const [nome, operador = "", ...resto] = criterio.split(":");
  if (!Object.hasOwn(CAMPOS, nome) || !Object.hasOwn(OPERADORES, operador))
    return null;
  const lidos = valoresDe(operador, resto.length > 0 ? resto.join(":") : null);
  const valores =
    lidos && nome === "tipo_negocio" ? comNomes(operador, lidos) : lidos;
  return valores && OPERADORES[operador].frase(CAMPOS[nome], valores);
}
