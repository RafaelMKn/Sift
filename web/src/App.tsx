import { Route, Routes } from "react-router-dom";
import { Shell } from "./components/Shell";
import Estrategia from "./estrategia/Estrategia";
import Exportacao from "./exportacoes/Exportacao";
import ExportarLista from "./exportacoes/ExportarLista";
import Historico from "./exportacoes/Historico";
import ConfigIA from "./pages/ConfigIA";
import Consulta from "./pages/Consulta";
import Empresa from "./pages/Empresa";
import Empresas from "./pages/Empresas";
import Execucoes from "./pages/Execucoes";
import ExecucoesDetalhe from "./pages/ExecucoesDetalhe";
import Fila from "./pages/Fila";
import Fit from "./pages/Fit";
import Investigacao from "./pages/Investigacao";
import InvestigacaoDaEmpresa from "./pages/InvestigacaoDaEmpresa";
import Lista from "./pages/Lista";
import Listas from "./pages/Listas";
import Loja from "./pages/Loja";
import Prospectar from "./pages/Prospectar";

export default function App() {
  return (
    <Shell>
      <Routes>
        <Route path="/" element={<Fila />} />
        <Route path="/consulta" element={<Consulta />} />
        <Route path="/lojas/:id" element={<Loja />} />
        <Route path="/empresas" element={<Empresas />} />
        <Route path="/empresas/:id" element={<Empresa />} />
        <Route path="/listas" element={<Listas />} />
        <Route path="/listas/:id" element={<Lista />} />
        <Route path="/listas/:id/exportar" element={<ExportarLista />} />
        <Route path="/exportacoes" element={<Historico />} />
        <Route path="/exportacoes/:id" element={<Exportacao />} />
        <Route path="/execucoes" element={<Execucoes />} />
        <Route path="/execucoes/:id" element={<ExecucoesDetalhe />} />
        <Route path="/prospectar" element={<Prospectar />} />
        <Route path="/prospectar/:id/investigacao" element={<Investigacao />} />
        <Route
          path="/prospectar/:id/investigacao/:execucao"
          element={<InvestigacaoDaEmpresa />}
        />
        <Route path="/fit" element={<Fit />} />
        <Route path="/estrategia" element={<Estrategia />} />
        <Route path="/config" element={<ConfigIA />} />
        <Route
          path="*"
          element={
            <div className="page">
              <h1>Página não encontrada</h1>
            </div>
          }
        />
      </Routes>
    </Shell>
  );
}
