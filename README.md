# SegSun | Material de apoio para a G4

**O foco atual é Elétrica e Solar.** A SegSun adiantou alguns testes para explorar o G4S. A equipe da G4 conduz a construção e a validação das entregas previstas no cronograma e pode aproveitar o que fizer sentido.

### [Comece pelo resumo dos testes no G4S](g4s/README.md)

O resumo reúne resultados, limitações e dois exemplos para análise. Para avaliar essa parte, basta ler a pasta [g4s](g4s/). Ela não depende do código do site. Nenhuma rotina é ativada ao abrir os arquivos.

## Acervo anterior | Novembro de 2026

A equipe pode consultar o material de marketplace se precisar de um exemplo de integração. Os nove plugins incluem cópias dos recursos usados por cada um. Para estudar uma skill, abra o código correspondente em [plugins](plugins/README.md). Os ZIPs são versões empacotadas para instalação.

As planilhas incluem exemplos históricos de produtos e custos. Consulte a [proveniência](references/PROVENIENCIA.md) antes de redistribuí-las.

<details>
<summary>Ver ferramentas locais, planilhas e documentação de precificação</summary>

Entrega de 16/11/2026. Consulte o [guia de uso](docs/INICIO-RAPIDO.md).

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

</details>
