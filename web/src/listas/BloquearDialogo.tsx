import { type ReactNode, useState } from "react";
import { type Destino, Dialogo, Escolha } from "./Dialogo";
import { api } from "./fonte";
import {
  MOTIVOS_DO_BLOQUEIO,
  type MotivoDoBloqueio,
  type TipoDeBloqueio,
} from "./tipos";

/** Confirma um bloqueio; o valor vai só no corpo do pedido. */
export function BloquearDialogo({
  titulo,
  tipo,
  valor,
  destino,
  aoBloquear,
  aoFalhar,
  aoFechar,
  children,
}: {
  titulo: string;
  tipo: TipoDeBloqueio;
  valor: string;
  destino: Destino;
  aoBloquear: () => void;
  aoFalhar?: () => void;
  aoFechar: () => void;
  children: ReactNode;
}) {
  const [motivo, setMotivo] = useState<MotivoDoBloqueio>("pedido_do_contato");
  return (
    <Dialogo
      titulo={titulo}
      confirmar="Bloquear contato"
      perigo
      destino={destino}
      aoFalhar={aoFalhar}
      aoFechar={aoFechar}
      aoConfirmar={async () => {
        await api.bloquear(tipo, valor, motivo);
        aoBloquear();
      }}
    >
      {children}
      <Escolha
        rotulo="Motivo do bloqueio"
        opcoes={MOTIVOS_DO_BLOQUEIO}
        valor={motivo}
        aoMudar={setMotivo}
      />
    </Dialogo>
  );
}
