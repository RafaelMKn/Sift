import {
  type FormEvent,
  type Ref,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import { flushSync } from "react-dom";
import {
  api,
  ErroImportacaoCsv,
  type NovaOferta,
  type Oferta,
} from "../../api";
import { useCarregar } from "../../hooks";
import "./GestaoPortfolio.css";

const CAMPOS = [
  {
    chave: "nome",
    rotulo: "Nome",
    limite: 120,
    obrigatorio: true,
    longo: false,
  },
  {
    chave: "categoria",
    rotulo: "Categoria (opcional)",
    limite: 2000,
    obrigatorio: false,
    longo: false,
  },
  {
    chave: "descricao",
    rotulo: "Descrição",
    limite: 2000,
    obrigatorio: true,
    longo: true,
  },
] as const;

const MAXIMO_DE_CRITERIOS = 10;
const TAMANHO_DO_CRITERIO = 2000;
// O cartão mostra os primeiros; os demais abrem em "Ver todos os critérios".
const CRITERIOS_A_MOSTRA = 3;

const AVISO_VERSAO =
  "As notas já calculadas usam os critérios antigos até uma nova análise.";
// Só o formulário fala do nome: a planilha acha o produto pelo nome, e um nome
// diferente cria outro produto.
const AVISO_DO_FORMULARIO = `${AVISO_VERSAO} Se você mudar o nome, elas saem da matriz e dos rankings até lá.`;
const carregarPortfolio = () => api.listarPortfolio(true);

type Retorno = { sucesso: string } | { erro: Error };

interface Criterio {
  id: number;
  texto: string;
}

/** O que impede salvar, por campo. Campo vazio não é erro: é descartado. */
function errosDosCriterios(itens: Criterio[]) {
  const erros = new Map<number, string>();
  const vistos = new Map<string, number>();
  for (const [indice, { id, texto }] of itens.entries()) {
    const limpo = texto.trim();
    if (!limpo) continue;
    // Repetido como no contrato da API: sem contar maiúsculas nem
    // espaços a mais. Os sinais contam: "Nota > 4" e "Nota < 4" são dois.
    const chave = limpo.toLowerCase().replace(/\s+/g, " ");
    const anterior = vistos.get(chave);
    // Conta caracteres como o servidor; `length` contaria um emoji duas vezes.
    const tamanho = [...limpo].length;
    if (tamanho > TAMANHO_DO_CRITERIO)
      erros.set(
        id,
        `Este critério tem ${tamanho} caracteres. O limite é ${TAMANHO_DO_CRITERIO}.`,
      );
    else if (anterior)
      erros.set(id, `Este critério repete o critério ${anterior}.`);
    if (!anterior) vistos.set(chave, indice + 1);
  }
  const [primeiro] = itens;
  if (!vistos.size && primeiro)
    erros.set(primeiro.id, "Escreva ao menos um critério.");
  return erros;
}

function useCriterios(iniciais: string[]) {
  const base = useId();
  const [itens, setItens] = useState<Criterio[]>(() =>
    (iniciais.length ? iniciais : [""]).map((texto, id) => ({ id, texto })),
  );
  const idDoCampo = (id: number) => `${base}criterio-${id}`;
  const focar = (id: number) => document.getElementById(idDoCampo(id))?.focus();

  function adicionar() {
    if (itens.length >= MAXIMO_DE_CRITERIOS) return;
    const id = Math.max(...itens.map((item) => item.id)) + 1;
    // O campo precisa existir antes de receber o foco.
    flushSync(() => setItens([...itens, { id, texto: "" }]));
    focar(id);
  }

  function remover(removido: number) {
    const indice = itens.findIndex((item) => item.id === removido);
    const resto = itens.filter((item) => item.id !== removido);
    flushSync(() => setItens(resto));
    // O foco vai a quem ocupou o lugar do removido; se ele era o último, ao anterior.
    const destino = resto[Math.min(indice, resto.length - 1)];
    if (destino) focar(destino.id);
  }

  function escrever(id: number, texto: string) {
    setItens((atuais) =>
      atuais.map((item) => (item.id === id ? { id, texto } : item)),
    );
  }

  return { itens, idDoCampo, focar, adicionar, remover, escrever };
}

function CampoDoCriterio({
  campo,
  numero,
  texto,
  erro,
  aoEscrever,
  aoRemover,
}: {
  campo: string;
  numero: number;
  texto: string;
  erro: string | undefined;
  aoEscrever: (texto: string) => void;
  /** Sem ela não há botão: a oferta fica com ao menos um campo. */
  aoRemover: (() => void) | null;
}) {
  const aviso = erro ? `${campo}-erro` : undefined;
  return (
    <li>
      <div className="portfolio-linha">
        <label htmlFor={campo}>Critério {numero}</label>
        {aoRemover && (
          <button
            className="btn ghost sm"
            type="button"
            aria-label={`Remover critério ${numero}`}
            onClick={aoRemover}
          >
            Remover
          </button>
        )}
      </div>
      <textarea
        id={campo}
        className="input"
        rows={3}
        value={texto}
        aria-invalid={Boolean(erro)}
        aria-describedby={aviso}
        onChange={(e) => aoEscrever(e.target.value)}
      />
      {erro && (
        <p className="portfolio-erro" id={aviso}>
          {erro}
        </p>
      )}
    </li>
  );
}

function Criterios({
  criterios,
  erros,
}: {
  criterios: ReturnType<typeof useCriterios>;
  erros: Map<number, string>;
}) {
  const { itens, idDoCampo, adicionar, remover, escrever } = criterios;
  const titulo = useId();
  const limite = useId();
  const cheio = itens.length >= MAXIMO_DE_CRITERIOS;
  return (
    <div className="portfolio-criterios">
      <div className="portfolio-linha">
        <h4 id={titulo}>Critérios</h4>
        <span className="muted num" role="status">
          {itens.length} de {MAXIMO_DE_CRITERIOS}
          <span className="sr-only"> critérios</span>
        </span>
      </div>
      <p className="muted">
        Cada critério vale o mesmo. A nota é a parte deles que o site da empresa
        comprova: 6 de 10 dá nota 6.
      </p>
      <ol aria-labelledby={titulo}>
        {itens.map(({ id, texto }, indice) => (
          <CampoDoCriterio
            key={id}
            campo={idDoCampo(id)}
            numero={indice + 1}
            texto={texto}
            erro={erros.get(id)}
            aoEscrever={(novo) => escrever(id, novo)}
            aoRemover={itens.length > 1 ? () => remover(id) : null}
          />
        ))}
      </ol>
      <button
        className="btn ghost sm"
        type="button"
        disabled={cheio}
        aria-describedby={cheio ? limite : undefined}
        onClick={adicionar}
      >
        Adicionar critério
      </button>
      {cheio && (
        <p className="muted" id={limite}>
          Limite de {MAXIMO_DE_CRITERIOS} critérios
        </p>
      )}
    </div>
  );
}

function FormularioDaOferta({
  oferta,
  indisponivel,
  recusa,
  aoSalvar,
  aoCancelar,
}: {
  oferta: Oferta | null;
  indisponivel: boolean;
  /** Mensagem do servidor ao recusar o que foi enviado. */
  recusa: string | null;
  aoSalvar: (dados: NovaOferta) => void;
  aoCancelar: () => void;
}) {
  const criterios = useCriterios(oferta?.criterios ?? []);
  // Os erros só aparecem depois da primeira tentativa, e acompanham a digitação.
  const [conferir, setConferir] = useState(false);
  const alerta = useRef<HTMLParagraphElement>(null);
  const erros = conferir
    ? errosDosCriterios(criterios.itens)
    : new Map<number, string>();

  // O formulário desabilitado durante o envio solta o foco; a recusa o recebe.
  useEffect(() => {
    if (recusa) alerta.current?.focus();
  }, [recusa]);

  function enviar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const dadosForm = new FormData(e.currentTarget);
    const texto = (campo: (typeof CAMPOS)[number]["chave"]) =>
      String(dadosForm.get(campo) ?? "").trim();
    // A mensagem precisa estar na tela quando o campo receber o foco.
    flushSync(() => setConferir(true));
    const invalidos = errosDosCriterios(criterios.itens);
    const primeiro = criterios.itens.find((item) => invalidos.has(item.id));
    if (primeiro) {
      criterios.focar(primeiro.id);
      return;
    }
    aoSalvar({
      nome: texto("nome"),
      categoria: texto("categoria"),
      descricao: texto("descricao"),
      criterios: criterios.itens
        .map((item) => item.texto.trim())
        .filter(Boolean),
    });
  }

  return (
    <form className="card portfolio-form" onSubmit={enviar}>
      <h3>{oferta ? `Editar ${oferta.nome}` : "Nova oferta"}</h3>
      {oferta && <p className="muted">{AVISO_DO_FORMULARIO}</p>}
      <fieldset disabled={indisponivel}>
        {CAMPOS.map(({ chave, rotulo, limite, obrigatorio, longo }) => {
          const props = {
            name: chave,
            className: "input",
            maxLength: limite,
            required: obrigatorio,
            defaultValue: oferta?.[chave] ?? "",
          };
          return (
            // biome-ignore lint/a11y/noLabelWithoutControl: o controle (input ou textarea) é renderizado dentro do label
            <label key={chave}>
              {rotulo}
              {longo ? (
                <textarea {...props} rows={3} />
              ) : (
                // biome-ignore lint/a11y/noAutofocus: foco inicial intencional ao abrir o painel/formulário
                <input {...props} autoFocus={chave === "nome"} />
              )}
            </label>
          );
        })}
        <Criterios criterios={criterios} erros={erros} />
        {recusa && (
          <p
            className="portfolio-retorno err"
            role="alert"
            tabIndex={-1}
            ref={alerta}
          >
            {recusa}
          </p>
        )}
        <div className="portfolio-acoes">
          <button className="btn sm" type="submit">
            Salvar oferta
          </button>
          <button className="btn ghost sm" type="button" onClick={aoCancelar}>
            Cancelar
          </button>
        </div>
      </fieldset>
    </form>
  );
}

function CriteriosDoCartao({
  nome,
  criterios,
}: {
  nome: string;
  criterios: string[];
}) {
  const lista = (textos: string[], inicio: number, rotulo: string) => (
    <ol
      className="portfolio-cartao-criterios"
      start={inicio}
      aria-label={rotulo}
    >
      {textos.map((texto) => (
        <li key={texto}>{texto}</li>
      ))}
    </ol>
  );
  const resto = criterios.slice(CRITERIOS_A_MOSTRA);
  return (
    <>
      {lista(criterios.slice(0, CRITERIOS_A_MOSTRA), 1, `Critérios de ${nome}`)}
      {resto.length > 0 && (
        <details>
          <summary aria-label={`Ver todos os critérios de ${nome}`}>
            Ver todos os critérios
          </summary>
          {lista(resto, CRITERIOS_A_MOSTRA + 1, `Demais critérios de ${nome}`)}
        </details>
      )}
    </>
  );
}

function CartaoDaOferta({
  oferta,
  bloqueado,
  aoEditar,
  aoMudarAtivo,
}: {
  oferta: Oferta;
  bloqueado: boolean;
  aoEditar: (botao: HTMLButtonElement) => void;
  aoMudarAtivo: () => void;
}) {
  return (
    <li className="card">
      <h3>{oferta.nome}</h3>
      {oferta.categoria && <p className="muted">{oferta.categoria}</p>}
      <div className="portfolio-tags">
        <span className={`tag ${oferta.ativo ? "ok" : "neutral"}`}>
          {oferta.ativo ? "Ativa" : "Arquivada"}
        </span>
        <span className="tag p">Matriz {oferta.versao_matriz}</span>
      </div>
      <p>{oferta.descricao}</p>
      {/* Servidor antigo não manda a lista; sem isto a tela fica em branco. */}
      <CriteriosDoCartao
        nome={oferta.nome}
        criterios={oferta.criterios ?? []}
      />
      <div className="portfolio-acoes portfolio-card-acoes">
        <button
          className="btn ghost sm"
          type="button"
          disabled={bloqueado}
          aria-label={`Editar ${oferta.nome}`}
          onClick={(e) => aoEditar(e.currentTarget)}
        >
          Editar
        </button>
        <button
          className="btn ghost sm"
          type="button"
          disabled={bloqueado}
          aria-label={`${oferta.ativo ? "Arquivar" : "Reativar"} ${oferta.nome}`}
          onClick={aoMudarAtivo}
        >
          {oferta.ativo ? "Arquivar" : "Reativar"}
        </button>
      </div>
    </li>
  );
}

function ListaDeOfertas({
  ofertas,
  comArquivadas,
  bloqueado,
  aoEditar,
  aoMudarAtivo,
}: {
  ofertas: Oferta[];
  comArquivadas: boolean;
  bloqueado: boolean;
  aoEditar: (oferta: Oferta, botao: HTMLButtonElement) => void;
  aoMudarAtivo: (oferta: Oferta) => void;
}) {
  if (!ofertas.length)
    return (
      <p className="muted">
        {comArquivadas ? "Nenhuma oferta cadastrada." : "Nenhuma oferta ativa."}
      </p>
    );
  return (
    <ul className="fit-portfolio">
      {ofertas.map((oferta) => (
        <CartaoDaOferta
          key={oferta.id}
          oferta={oferta}
          bloqueado={bloqueado}
          aoEditar={(botao) => aoEditar(oferta, botao)}
          aoMudarAtivo={() => aoMudarAtivo(oferta)}
        />
      ))}
    </ul>
  );
}

function Aviso({
  retorno,
  foco,
}: {
  retorno: Retorno;
  foco: Ref<HTMLParagraphElement>;
}) {
  if ("sucesso" in retorno)
    return (
      <p
        className="portfolio-retorno ok"
        role="status"
        tabIndex={-1}
        ref={foco}
      >
        {retorno.sucesso}
      </p>
    );
  const errosCsv =
    retorno.erro instanceof ErroImportacaoCsv ? retorno.erro.erros : [];
  return (
    <div className="portfolio-retorno err" role="alert">
      <p>{retorno.erro.message}</p>
      {errosCsv.length > 0 && (
        <ul>
          {errosCsv.map(({ linha, erro }, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: lista sem identificador estável, substituída por inteiro e sem reordenação
            <li key={`${linha}-${i}`}>
              Linha {linha}: {erro}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function csvInvalido(erro: string) {
  return new ErroImportacaoCsv([{ linha: 1, erro }]);
}

function lerCsv(arquivo: File): Promise<string> {
  if (arquivo.size > 1_000_000)
    return Promise.reject(csvInvalido("O CSV deve ter no máximo 1 MB."));
  return new Promise((resolve, reject) => {
    const leitor = new FileReader();
    leitor.onerror = leitor.onabort = () =>
      reject(new Error("Não foi possível ler o arquivo CSV."));
    leitor.onload = () => {
      try {
        resolve(
          new TextDecoder("utf-8", { fatal: true }).decode(
            leitor.result as ArrayBuffer,
          ),
        );
      } catch {
        reject(csvInvalido("O CSV deve ser texto UTF-8 válido."));
      }
    };
    leitor.readAsArrayBuffer(arquivo);
  });
}

export function GestaoPortfolio({ aoSalvar }: { aoSalvar: () => void }) {
  const { dados, erro, carregando, recarregar } =
    useCarregar(carregarPortfolio);
  const [incluirArquivadas, setIncluirArquivadas] = useState(false);
  const [edicao, setEdicao] = useState<Oferta | "nova" | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [retorno, setRetorno] = useState<Retorno | null>(null);
  const [arquivo, setArquivo] = useState<File | null>(null);
  const inputCsv = useRef<HTMLInputElement>(null);
  const abridor = useRef<HTMLButtonElement | null>(null);
  const aviso = useRef<HTMLParagraphElement>(null);

  const ofertas = (dados ?? []).filter((o) => incluirArquivadas || o.ativo);
  const indisponivel = ocupado || carregando || Boolean(erro);

  // Salvar, arquivar ou importar tira da tela o botão usado; o foco vai à confirmação.
  useEffect(() => {
    if (retorno && "sucesso" in retorno) aviso.current?.focus();
  }, [retorno]);

  async function executar(operacao: () => Promise<string>) {
    if (indisponivel) return;
    setOcupado(true);
    setRetorno(null);
    try {
      const sucesso = await operacao();
      setRetorno({ sucesso });
      recarregar();
      aoSalvar();
    } catch (e) {
      setRetorno({
        erro: e instanceof Error ? e : new Error("Não foi possível salvar."),
      });
    } finally {
      setOcupado(false);
    }
  }

  function abrirEdicao(oferta: Oferta | "nova", botao: HTMLButtonElement) {
    abridor.current = botao;
    setRetorno(null);
    setEdicao(oferta);
  }

  function cancelar() {
    // O botão que abriu o formulário só volta a aceitar foco depois de redesenhar.
    flushSync(() => {
      setRetorno(null);
      setEdicao(null);
    });
    abridor.current?.focus();
  }

  function salvarOferta(oferta: NovaOferta) {
    if (!edicao) return;
    void executar(async () => {
      if (edicao === "nova") await api.criarOferta(oferta);
      else await api.atualizarOferta(edicao.id, oferta);
      setEdicao(null);
      return edicao === "nova" ? "Oferta criada." : "Oferta atualizada.";
    });
  }

  function mudarAtivo(oferta: Oferta) {
    void executar(async () => {
      if (oferta.ativo) await api.arquivarOferta(oferta.id);
      else await api.atualizarOferta(oferta.id, { ativo: true });
      return oferta.ativo ? "Oferta arquivada." : "Oferta reativada.";
    });
  }

  function importar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!arquivo) return;
    void executar(async () => {
      const { criadas, atualizadas, inalteradas } =
        await api.importarPortfolioCsv(await lerCsv(arquivo));
      setArquivo(null);
      if (inputCsv.current) inputCsv.current.value = "";
      return `CSV importado. Criadas: ${criadas} · Atualizadas: ${atualizadas} · Inalteradas: ${inalteradas}.`;
    });
  }

  const ofertaEditada = edicao === "nova" ? null : edicao;

  return (
    <section className="gestao-portfolio" aria-labelledby="portfolio-titulo">
      <header className="portfolio-linha">
        <h2 id="portfolio-titulo">Portfólio</h2>
        <div className="portfolio-acoes">
          <label>
            <input
              type="checkbox"
              checked={incluirArquivadas}
              onChange={(e) => setIncluirArquivadas(e.target.checked)}
            />
            {" Incluir arquivadas"}
          </label>
          <button
            className="btn sm"
            type="button"
            disabled={indisponivel || edicao !== null}
            onClick={(e) => abrirEdicao("nova", e.currentTarget)}
          >
            Nova oferta
          </button>
        </div>
      </header>

      {retorno && !edicao && <Aviso retorno={retorno} foco={aviso} />}
      {erro && (
        <div className="portfolio-retorno err" role="alert">
          <p>Não foi possível carregar o portfólio: {erro}</p>
          <button className="btn ghost sm" type="button" onClick={recarregar}>
            Tentar de novo
          </button>
        </div>
      )}
      {carregando && (
        <p role="status" className="muted">
          Carregando ofertas…
        </p>
      )}

      {edicao && (
        <FormularioDaOferta
          key={ofertaEditada?.id ?? "nova"}
          oferta={ofertaEditada}
          indisponivel={indisponivel}
          recusa={retorno && "erro" in retorno ? retorno.erro.message : null}
          aoSalvar={salvarOferta}
          aoCancelar={cancelar}
        />
      )}

      <form className="card portfolio-form" onSubmit={importar}>
        <h3>Importar CSV</h3>
        <p className="muted">
          Use UTF-8 (até 1 MB), com vírgula ou ponto e vírgula. Colunas:{" "}
          <code>nome</code> (ou <code>produto</code>), <code>descricao</code>,
          de <code>criterio_1</code> a <code>criterio_10</code> e{" "}
          <code>categoria</code> (opcional). A planilha antiga, com{" "}
          <code>criterio_3</code> e <code>criterio_7</code>, continua valendo.
        </p>
        <p className="muted">
          A importação mescla pelo nome, troca a lista inteira de critérios do
          produto e reativa ofertas arquivadas que constam no arquivo.{" "}
          {AVISO_VERSAO}
        </p>
        <fieldset disabled={indisponivel || edicao !== null}>
          <label>
            Arquivo CSV
            <input
              className="input"
              type="file"
              accept=".csv,text/csv"
              ref={inputCsv}
              onChange={(e) => setArquivo(e.target.files?.[0] ?? null)}
            />
          </label>
          <button className="btn sm" type="submit" disabled={!arquivo}>
            Importar CSV
          </button>
        </fieldset>
      </form>
      {ocupado && (
        <p className="muted" role="status">
          Salvando alterações no portfólio…
        </p>
      )}

      {!carregando && !erro && (
        <ListaDeOfertas
          ofertas={ofertas}
          comArquivadas={incluirArquivadas}
          bloqueado={indisponivel || edicao !== null}
          aoEditar={abrirEdicao}
          aoMudarAtivo={mudarAtivo}
        />
      )}
    </section>
  );
}
