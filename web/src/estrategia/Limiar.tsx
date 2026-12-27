import { useState } from "react";
import { ativarVersao, type Estrategia, salvarRascunho } from "./fonte";
import { Versionado } from "./Versionado";

interface Props {
  estrategia: Estrategia;
  recarregar: () => void;
}

export function Limiar({ estrategia, recarregar }: Props) {
  const { ativa, rascunhos, ativacoes } = estrategia.politica;
  const [escolhido, setEscolhido] = useState<number | null>(null);
  const limiarDa = (versao: number) =>
    rascunhos.find((r) => r.versao === versao)?.limiar_de_fit;

  return (
    <Versionado
      id="est-limiar"
      titulo="Limiar de Fit"
      de="do limiar"
      previa={{ tipo: "politica", ativa: ativa?.versao ?? null }}
      recarregar={recarregar}
      cabecalho={
        <>
          <p className="muted">
            Fit é a nota de quanto uma oferta combina com a empresa (0, 1, 3, 7
            ou 10). Só passa a empresa com nota igual ou maior que o limiar.
          </p>
          <p className="est-em-uso">
            {ativa ? (
              <>
                Em uso: <strong>{ativa.limiar_de_fit}</strong>
              </>
            ) : (
              "Nenhum limiar ativado ainda."
            )}
          </p>
        </>
      }
      formulario={(enviando, salvar) => (
        <form
          className="est-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (escolhido === null) return;
            salvar(async () => {
              const r = await salvarRascunho(escolhido);
              return r.criada
                ? `Rascunho com limiar ${r.limiar_de_fit} salvo. Nada mudou ainda.`
                : `Já existe um rascunho com limiar ${r.limiar_de_fit}.`;
            });
          }}
        >
          <fieldset className="est-opcoes">
            <legend>Novo limiar</legend>
            {estrategia.limiares.map((n) => (
              <label key={n}>
                <input
                  type="radio"
                  name="limiar"
                  checked={escolhido === n}
                  onChange={() => setEscolhido(n)}
                />
                {n}
              </label>
            ))}
          </fieldset>
          <button
            className="btn"
            type="submit"
            disabled={escolhido === null}
            aria-disabled={enviando}
          >
            Salvar rascunho
          </button>
        </form>
      )}
      rascunhos={rascunhos.map((r) => ({
        versao: r.versao,
        resumo: (
          <>
            limiar <strong>{r.limiar_de_fit}</strong>
          </>
        ),
      }))}
      ativacoes={ativacoes.map((a) => ({
        ...a,
        extra: ` (limiar ${a.limiar_de_fit})`,
      }))}
      confirmacao={(versao) => ({
        titulo: `Ativar o limiar ${limiarDa(versao)}?`,
        texto: ativa
          ? `Hoje o limiar em uso é ${ativa.limiar_de_fit}. As qualificações feitas com ele passam a ficar desatualizadas.`
          : "Este será o primeiro limiar em uso.",
      })}
      ativar={(versao, autor, vistas) =>
        ativarVersao(versao, ativa?.versao ?? null, autor, vistas)
      }
      ativado={(versao) => `Limiar ${limiarDa(versao)} ativado.`}
    />
  );
}
