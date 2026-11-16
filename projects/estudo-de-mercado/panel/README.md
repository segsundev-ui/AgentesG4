# Painel local SegSun

Na raiz da entrega, execute `python -B projects/estudo-de-mercado/panel/launch.py --open`, ou abra `Abrir-Precificacao.cmd`. Porta padrão desta entrega: **http://127.0.0.1:50686/**. Interface em `bundle.html`; o arquivo sozinho não substitui o servidor.

## Rotina

1. Informe SKU ou identidade do produto, custo da unidade comercial e canal. Peso/frete desconhecidos permanecem pendentes ou hipóteses explícitas.
2. Calcule com ajuste direto zero e desconto previsto de 40%, editável. Compare preço final e ganho; o preço cheio é preparado separadamente para a lista.
3. Quando as integrações estiverem configuradas, solicite pesquisa por API. Catálogo exige conferência de identidade, variante e condições antes de embasar decisão.
4. Pesquisa por IA depende do executor Codex configurado e autenticado, sem subagentes por padrão. Registrar solicitação não comprova conclusão.
5. Aprove a estratégia. Para gravar na Olist, revise e aprove o plano operacional exato; após executar, releia cadastro e listas. Publicação de anúncios é separada.

## Instalação e dados

Copie `config.example.json` para `config.json` na instalação local quando precisar de configurações próprias. Nenhuma credencial está no exemplo. Leia [o guia de APIs](../../../docs/CONFIGURAR-APIS.md) e [os cálculos](../../../docs/CALCULOS.md).

`data/` contém o estado privado e não vai para o Git. O serviço exige Host/Origin de loopback, controla revisões e guarda históricos. Conflito exige releitura. Não apagar journal nem repetir escrita incerta; usar conciliação. O painel não depende do G4 nem de artefatos de outra sessão.

As travas do motor indicam que calcular ou validar estudo não executa ERP. Rotas operacionais separadas exigem conexão própria, revisão e autorização. Tarifas são premissas de simulação. Computador ligado e serviço ativo são necessários.

Contrato técnico em [API.md](API.md). Testes usam temporários e mocks, sem produtos reais ou tokens. Uma instalação nova começa sem estudos de produção.
