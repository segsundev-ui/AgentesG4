# Mapa dos procedimentos SegSun

Consolidado em 13/11/2026 a partir do roteiro operacional, código dos dois agentes e revisões da conversa. Este diretório é a base de procedimentos dos plugins desta entrega; não instala plugins, não inicia agentes e não autoriza operações no ERP.

## Módulos e navegação

| Módulo | Procedimento | Implementação atual de referência |
|---|---|---|
| Cadastro Olist | [Cadastro, kits e variações](01-cadastro.md) | `projects/estudo-de-mercado/panel/olist_organizer.py`, `olist_plan.py`, `olist_execution.py`, `olist_api.py` |
| Listas de preço | [Preço final, cheio e listas](02-precos.md) | `panel/olist_list_price.py`, `commercial_plan.py`, `engine/pricing_spreadsheet.py` |
| Pesquisa de mercado | [Referências comparáveis e ganho](03-mercado.md) | `panel/mercado_api.py`, `market_decision.py`, `strategic_assessment.py` |
| Catálogo e descrição | [Ficha, títulos e nove seções](04-catalogo.md) | `.agents/skills/segsun-catalogo-olist/references/` |
| Produção visual | [Oito fotos e identidade real](05-fotos.md) | skill de catálogo, `scripts/export_gallery.py`, ferramenta integrada image_gen |
| Otimização de kits | [Reuso opcional por família](06-otimizacao-kits.md) | `references/operacao.md`, painel do catálogo |
| Auditoria e controle | [Fila, gravação e diagnóstico](07-auditoria.md) | `queue_store.py`, `manual_resume.py`, `catalog.py`, `olist_execution.py` |
| Integrações e instalação | [Contas, autenticação e portabilidade](08-integracoes.md) | scripts OAuth, exemplos de configuração e README dos agentes |

Os caminhos da implementação são relativos à raiz do repositório; `panel/` e `engine/` pertencem a `projects/estudo-de-mercado/`. Os scripts de catálogo pertencem a `.agents/skills/segsun-catalogo-olist/`.

Leia também [contratos para plugins](CONTRATOS-PLUGINS.md), [estado e limites](ESTADO-E-LIMITES.md) e [decisões consolidadas](DECISOES.md).

## Ordem de operação

Identificar pedido e conta → consultar situação atual → pesquisar dados recuperáveis → preparar plano → obter aprovação aplicável → executar uma família por vez → reler e comparar → classificar pendências → encaminhar para revisão. Aprovação de estudo não equivale a aprovação de escrita. Uma autorização explícita de lote permite avançar suas etapas sem pedir aprovação a cada imagem.

## Fontes e precedência

Instrução atual do gestor prevalece sobre escolhas antigas. Estes documentos registram as decisões consolidadas; exemplos específicos não viram regra para todos os produtos. Documentos antigos de nuvem e equipes descrevem fases anteriores e não comprovam recursos ativos hoje. A seleção desta entrega e seus testes estão em `docs/REVISAO-DA-ENTREGA.md`, na raiz; credenciais, estados, tokens e dados privados de operação foram excluídos.

Não é necessário ler toda a conversa para retomar: escolha o módulo, leia seus critérios, confirme a capacidade disponível e mantenha evidências reais de execução. Não apresente um procedimento documentado como botão já implementado.

## Script reutilizável de GTIN

[Inserir GTINs por CSV](SCRIPT-GTIN.md): prévia, gravação V3 e conciliação sem repetir escrita incerta. Código em scripts/olist_gtin_lote.py, relativo à raiz do repositório. Nenhum código aleatório é gerado.
