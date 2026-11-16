# SegSun — plugins, agentes e precificação

Entrega revisada e conferida novamente em 16/11/2026 para compartilhar o método de trabalho e o código. Comece pelo [guia de uso](docs/INICIO-RAPIDO.md) e pela [explicação dos cálculos](docs/CALCULOS.md).

| Conteúdo | Onde encontrar |
|---|---|
| Calculadora Excel revisada | `planilhas/Precificacao-SegSun.xlsx` |
| Fórmulas, exemplos e arredondamento | [Cálculos](docs/CALCULOS.md) |
| Nove plugins completos e ZIPs importáveis | [Plugins](plugins/README.md) |
| Papéis de pesquisa, margens e estratégia | `.codex/agents/` |
| Skill de precificação e skill de catálogo | `.agents/skills/` |
| Exemplo completo de oito fotos e artes | [Galeria comentada](docs/EXEMPLO-OITO-FOTOS.md) |
| Títulos, medidas, peso, GTIN, NCM e kits | [Padrões de trabalho](docs/PADROES-DE-TRABALHO.md) |
| Aplicativos ML e Olist V2/V3, sem segredos | [Configurar APIs](docs/CONFIGURAR-APIS.md) |
| Nossas regras de cadastro, listas, fotos, kits e auditoria | [Procedimentos](docs/procedimentos-segsun/README.md) |
| Painel local, cálculo Python e testes | `projects/estudo-de-mercado/` |
| O que foi corrigido e verificado | [Revisão da entrega](docs/REVISAO-DA-ENTREGA.md) |

O preço final cobre custo, frete, despesas e lucro desejado. O preço cheio para uma promoção de 40% é **preço final ÷ 0,60**. O desconto não é lucro nem subsídio. Os novos perfis comerciais usam desconto previsto de 40%, editável, em campo próprio; o ajuste histórico de −11% não é aplicado ao preço final nesses perfis.

Os plugins carregam procedimentos e auxiliares locais. Cada pessoa precisa de ambiente compatível e de suas próprias autorizações Olist/Mercado Livre. Importar um plugin não conecta contas nem instala automaticamente um servidor MCP.

O painel funciona neste computador com Python 3.10 ou superior. Pesquisa e operações Olist precisam das integrações indicadas nos guias. A versão antiga de nuvem foi excluída desta entrega por divergir do cálculo local. Este pacote não promete execução automática com o computador desligado.

Esta pasta contém uma cópia selecionada dos fontes, sem histórico Git anterior, estados do painel, tokens, cofres, caches ou dependências instaladas. A planilha histórica foi incluída com autorização, como referência de cálculo. A original está em `references/`, incluída com seus exemplos por autorização do gestor. A calculadora revisada para novos estudos está em `planilhas/`. Os valores de exemplo são simulações.
