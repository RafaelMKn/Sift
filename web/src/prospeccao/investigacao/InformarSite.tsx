import { type FormEvent, useEffect, useRef, useState } from "react";
import { mensagemDoErro } from "../../execucoes/fonte";
import { nomeDe } from "../../execucoes/investigacaoFrases";
import { semRepeticao } from "../../execucoes/teclado";
import { useEnvioUnico } from "../../pages/ProspectarEnvio";
import { AvisoDaPagina } from "../../pages/ProspectarPrevia";
import { CamposDeSite, idDoSite } from "./CamposDeSite";
import type { EmpresaEscolhida } from "./empresas";
import { conferirSites } from "./formulario";
import type { SiteInformado } from "./tipos";

/**
 * O site que faltava, para uma empresa que ainda espera. O formulário só existe enquanto ela
 * espera: se a situação mudar com ele aberto, a lista o fecha e nenhum pedido sai.
 */
export function InformarSite({
  grupo,
  empresa,
  enviar: enviarSite,
  aoFechar,
}: {
  grupo: string;
  empresa: EmpresaEscolhida;
  /** Resolve quando o site foi salvo; quem chama fecha o formulário. */
  enviar: (site: SiteInformado) => Promise<unknown>;
  aoFechar: () => void;
}) {
  const [valores, setValores] = useState([empresa.sugestao?.dominio ?? ""]);
  const [erros, setErros] = useState<(string | null)[]>([]);
  const [falha, setFalha] = useState<string | null>(null);
  const { ocupado, enviar } = useEnvioUnico();
  const botao = useRef<HTMLButtonElement>(null);
  const devolverFoco = useRef(false);
  const focarErro = useRef(false);

  const idDoPrimeiro = idDoSite(grupo, 0);
  useEffect(
    () => document.getElementById(idDoPrimeiro)?.focus(),
    [idDoPrimeiro],
  );

  // Botão desabilitado perde o foco; se o pedido falhar, ele volta para o botão.
  useEffect(() => {
    if (ocupado || !devolverFoco.current) return;
    devolverFoco.current = false;
    botao.current?.focus();
  }, [ocupado]);

  // O foco vai para o primeiro campo com erro depois de a frase dele aparecer.
  useEffect(() => {
    if (!focarErro.current) return;
    focarErro.current = false;
    const primeiro = erros.findIndex((e) => e !== null);
    document.getElementById(idDoSite(grupo, Math.max(primeiro, 0)))?.focus();
  }, [erros, grupo]);

  function salvar(e: FormEvent) {
    e.preventDefault();
    const conferido = conferirSites(valores);
    const novos =
      conferido.dominios.length === 0 && conferido.erros.every((e) => !e)
        ? ["Escreva o site da empresa."]
        : conferido.erros;
    setFalha(null);
    setErros(novos);
    if (novos.some((e) => e !== null)) {
      focarErro.current = true;
      return;
    }
    devolverFoco.current = true;
    void enviar(
      async (concluir) => {
        await enviarSite({
          identidade: empresa.identidade,
          dominios: conferido.dominios,
        });
        concluir();
      },
      (erro) => setFalha(mensagemDoErro(erro)),
    );
  }

  return (
    <form
      className="iv-informar"
      noValidate
      onKeyDown={semRepeticao}
      onSubmit={salvar}
    >
      <CamposDeSite
        grupo={grupo}
        empresa={empresa}
        valores={valores}
        erros={erros}
        desabilitado={ocupado}
        aoMudar={(novos) => {
          setValores(novos);
          setErros([]);
        }}
      />
      {falha && (
        <AvisoDaPagina titulo="O site não foi salvo." detalhe={falha} />
      )}
      <div className="pq-acoes">
        <button
          ref={botao}
          type="submit"
          className="btn sm"
          disabled={ocupado}
          aria-busy={ocupado}
          onClick={(e) => {
            // O segundo clique de um duplo clique é do mesmo gesto (L-071).
            if (e.detail > 1) e.preventDefault();
          }}
        >
          {ocupado ? "Salvando…" : "Salvar o site"}{" "}
          <span className="sr-only">de {nomeDe(empresa.nome)}</span>
        </button>
        <button
          type="button"
          className="btn ghost sm"
          disabled={ocupado}
          onClick={aoFechar}
        >
          Fechar sem salvar
        </button>
      </div>
    </form>
  );
}
