import { type FormEvent, type ReactNode, useState } from "react";
import { municipio, rotuloDaFonte, situacao } from "./rotulos";
import { type Filtros, type OpcoesDeFiltro, SEM_FILTROS } from "./tipos";

/** O mesmo limite da rota (`TAMANHO_MAXIMO_DO_FILTRO`). */
const TAMANHO_DO_TEXTO = 200;

function Filtro({ rotulo, children }: { rotulo: string; children: ReactNode }) {
  return (
    // biome-ignore lint/a11y/noLabelWithoutControl: o controle vem em `children`, dentro do label.
    <label className="emp-filtro">
      <span>{rotulo}</span>
      {children}
    </label>
  );
}

function Escolha({
  rotulo,
  valor,
  opcoes,
  texto = (v) => v,
  aoMudar,
}: {
  rotulo: string;
  valor: string;
  opcoes: readonly string[];
  texto?: (valor: string) => string;
  aoMudar: (valor: string) => void;
}) {
  // O filtro pode vir do endereço escrito à mão: sem caixa nem acento, como na rota.
  const conhecido = opcoes.find(
    (o) => o.localeCompare(valor, "pt-BR", { sensitivity: "base" }) === 0,
  );
  const todas = conhecido || !valor ? opcoes : [valor, ...opcoes];
  return (
    <Filtro rotulo={rotulo}>
      <select
        className="input"
        value={conhecido ?? valor}
        onChange={(e) => aoMudar(e.target.value)}
      >
        <option value="">Todas as opções</option>
        {todas.map((o) => (
          <option key={o} value={o}>
            {texto(o)}
          </option>
        ))}
      </select>
    </Filtro>
  );
}

/**
 * Os filtros só valem ao enviar ("Filtrar" ou Enter), para a lista não mudar a cada
 * tecla. `aplicados` vem do endereço da tela: voltar no navegador repõe os campos.
 */
export function FormularioDeFiltros({
  aplicados,
  opcoes,
  aoFiltrar,
}: {
  aplicados: Filtros;
  opcoes: OpcoesDeFiltro | null;
  aoFiltrar: (filtros: Filtros) => void;
}) {
  const [rascunho, setRascunho] = useState(aplicados);
  const [anteriores, setAnteriores] = useState(aplicados);
  if (anteriores !== aplicados) {
    setAnteriores(aplicados);
    setRascunho(aplicados);
  }
  const mudar = (nome: keyof Filtros) => (valor: string) =>
    setRascunho((r) => ({ ...r, [nome]: valor }));

  function enviar(e: FormEvent) {
    e.preventDefault();
    aoFiltrar(rascunho);
  }

  return (
    <form
      className="card emp-filtros"
      aria-label="Filtrar empresas"
      onSubmit={enviar}
    >
      <Filtro rotulo="Nome, apelido ou CNPJ">
        <input
          className="input"
          type="search"
          autoComplete="off"
          maxLength={TAMANHO_DO_TEXTO}
          value={rascunho.q}
          onChange={(e) => mudar("q")(e.target.value)}
        />
      </Filtro>
      <Escolha
        rotulo="UF"
        valor={rascunho.uf}
        opcoes={opcoes?.ufs ?? []}
        aoMudar={mudar("uf")}
      />
      <Escolha
        rotulo="Município"
        valor={rascunho.municipio}
        opcoes={opcoes?.municipios ?? []}
        texto={municipio}
        aoMudar={mudar("municipio")}
      />
      <Escolha
        rotulo="Situação cadastral"
        valor={rascunho.situacao}
        opcoes={opcoes?.situacoes ?? []}
        texto={situacao}
        aoMudar={mudar("situacao")}
      />
      <Escolha
        rotulo="Origem"
        valor={rascunho.origem}
        opcoes={opcoes?.origens ?? []}
        texto={rotuloDaFonte}
        aoMudar={mudar("origem")}
      />
      <div className="emp-acoes">
        <button type="submit" className="btn">
          Filtrar
        </button>
        <button
          type="button"
          className="btn ghost"
          onClick={() => {
            setRascunho(SEM_FILTROS);
            aoFiltrar(SEM_FILTROS);
          }}
        >
          Limpar filtros
        </button>
      </div>
    </form>
  );
}
