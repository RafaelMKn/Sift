import { type FormEvent, useRef, useState } from "react";
import { dia } from "../empresas/rotulos";
import { useAviso } from "./Aviso";
import { BloquearDialogo } from "./BloquearDialogo";
import { Dialogo } from "./Dialogo";
import { api } from "./fonte";
import { NomeDoAlvo } from "./NomeDoAlvo";
import { Secao } from "./Secao";
import { type Bloqueio, MOTIVOS_DO_BLOQUEIO, TIPOS_DE_BLOQUEIO } from "./tipos";
import { juntarItens, usePaginado } from "./usePaginado";

const CONTATOS = {
  dominio: { modo: "url", exemplo: "loja.example.com" },
  telefone: { modo: "tel", exemplo: "DDD e número" },
  email: { modo: "email", exemplo: "nome@example.com" },
} as const;

type TipoDeContato = keyof typeof CONTATOS;

const valorExibido = (b: Bloqueio) =>
  b.tipo === "company" || b.tipo === "establishment" ? (
    <NomeDoAlvo tipo={b.tipo} id={b.valor} empresa={b.empresa} />
  ) : (
    <span className="listas-nome">
      {TIPOS_DE_BLOQUEIO[b.tipo]} <span className="mono">{b.valor}</span>
    </span>
  );

function descricao(b: Bloqueio): string {
  const nome = b.empresa?.nome.valor;
  // Duas unidades da mesma empresa têm o mesmo nome: o id as separa.
  if (b.tipo === "establishment" && nome)
    return `${TIPOS_DE_BLOQUEIO[b.tipo]} ${b.valor} de ${nome}`;
  const valor = nome ?? b.valor;
  return `${TIPOS_DE_BLOQUEIO[b.tipo]} ${valor}`;
}

/** O que o banco guarda de bloqueios, um novo por contato e o desfazer. */
export function Bloqueios() {
  const bloqueios = usePaginado(api.bloqueios, juntarItens<Bloqueio>);
  const titulo = useRef<HTMLElement>(null);
  const [tipo, setTipo] = useState<TipoDeContato>("dominio");
  const [valor, setValor] = useState("");
  const [confirmando, setConfirmando] = useState(false);
  const [desfazendo, setDesfazendo] = useState<Bloqueio | null>(null);
  const { aviso, avisar } = useAviso();

  function pedir(evento: FormEvent) {
    evento.preventDefault();
    if (valor.trim()) setConfirmando(true);
  }

  function concluir(mensagem: string) {
    avisar(mensagem);
    bloqueios.recarregar();
  }

  return (
    <>
      <form className="card listas-secao listas-form" onSubmit={pedir}>
        <h2>Bloquear um contato</h2>
        <p className="muted">
          Empresa e unidade se bloqueiam na página da empresa ou dentro de uma
          lista.
        </p>
        <label className="listas-campo">
          Tipo de contato
          <select
            className="input"
            value={tipo}
            onChange={(e) => {
              setTipo(e.target.value as TipoDeContato);
              setValor("");
            }}
          >
            {(Object.keys(CONTATOS) as TipoDeContato[]).map((t) => (
              <option key={t} value={t}>
                {TIPOS_DE_BLOQUEIO[t]}
              </option>
            ))}
          </select>
        </label>
        <label className="listas-campo">
          Contato a bloquear
          <input
            className="input"
            inputMode={CONTATOS[tipo].modo}
            placeholder={CONTATOS[tipo].exemplo}
            autoComplete="off"
            maxLength={320}
            required
            value={valor}
            onChange={(e) => setValor(e.target.value)}
          />
        </label>
        <button type="submit" className="btn ghost">
          Bloquear…
        </button>
        {aviso}
      </form>
      <Secao
        id="listas-bloqueios"
        titulo="Bloqueios de contato"
        leitura={bloqueios}
        titular={titulo}
        quantos={(d) => d.itens.length}
        vazio="Nenhum bloqueio registrado."
      >
        {(d) => (
          <ul className="listas-linhas">
            {d.itens.map((b) => (
              <li key={b.bloqueio_id}>
                {valorExibido(b)}
                <span className="listas-lugar">
                  {MOTIVOS_DO_BLOQUEIO[b.motivo]} · {dia(b.criado_em)}
                </span>
                <span className={b.ativo ? "tag warn" : "tag neutral"}>
                  {b.ativo ? "Ativo" : "Desfeito"}
                </span>
                {b.ativo && (
                  <button
                    type="button"
                    className="btn ghost sm"
                    aria-label={`Desfazer o bloqueio de ${descricao(b)}`}
                    onClick={() => setDesfazendo(b)}
                  >
                    Desfazer
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Secao>
      {confirmando && (
        <BloquearDialogo
          titulo={`Bloquear ${TIPOS_DE_BLOQUEIO[tipo].toLowerCase()}`}
          tipo={tipo}
          valor={valor.trim()}
          destino={titulo}
          aoFechar={() => setConfirmando(false)}
          aoFalhar={bloqueios.recarregar}
          aoBloquear={() => {
            setValor("");
            concluir("Bloqueio registrado.");
          }}
        >
          <p>
            Bloquear <span className="mono">{valor.trim()}</span>?
          </p>
          {tipo === "dominio" && (
            <p className="muted">
              O bloqueio vale para o domínio inteiro: bloquear loja.example.com
              bloqueia example.com, com os subdomínios e os e-mails nele.
            </p>
          )}
        </BloquearDialogo>
      )}
      {desfazendo && (
        <Dialogo
          titulo="Desfazer bloqueio"
          confirmar="Desfazer bloqueio"
          destino={titulo}
          aoFechar={() => setDesfazendo(null)}
          aoFalhar={bloqueios.recarregar}
          aoConfirmar={async () => {
            await api.desfazer(desfazendo.bloqueio_id);
            concluir("Bloqueio desfeito.");
          }}
        >
          <p>
            {descricao(desfazendo)} volta a poder ser abordado. O registro do
            bloqueio continua no histórico.
          </p>
        </Dialogo>
      )}
    </>
  );
}
