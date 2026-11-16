# Plugins SegSun

Nove módulos de procedimentos, fontes e pacotes importáveis. Versão desta entrega: 1.0.1. Cada ZIP contém `plugin.json`, uma skill, referências e assets necessários. Cadastro, Preços, Mercado e Conexões incluem auxiliares Python locais.

| Plugin | Uso e procedimentos |
|---|---|
| `segsun-gestor` | Organizar lote, selecionar SKUs/famílias, acompanhar etapas e concluir por evidência |
| `segsun-cadastro` | Simples, kits, variações, plano, revisão, autorização e releitura Olist |
| `segsun-precos` | Final, cheio, ganho e listas MELI CLASSICO/PREMIUM |
| `segsun-mercado` | Equivalência, referências via API, margem e oportunidades como hipóteses |
| `segsun-descricoes` | Títulos claros, dados confirmados e nove seções de descrição |
| `segsun-fotos` | Oito fotos por IA, referência real e padrão visual Wallbox/Mobi Box |
| `segsun-kits` | Composição, filhos, quantidades e reuso de imagens quando autorizado |
| `segsun-auditoria` | GTINs, famílias, anúncios, estoques, divergências e conciliação |
| `segsun-conexoes` | Identidade de conta, Olist V2/V3 e ML, autenticações próprias e limites |

Fontes em `segsun-*/`; ZIPs em `pacotes/`. Importe um pacote pelo fluxo suportado no seu ambiente. Nenhum link privado, instalação ou conexão da conta original é necessário para receber os fontes. Executar APIs exige ambiente e autorização próprios. Scripts locais não viram ferramentas MCP só por estarem no ZIP.

Os procedimentos incluídos preservam: autorização por escopo, duas decisões humanas no fluxo de precificação/cadastro, snapshot, execução sequencial, releitura, conciliação de escrita incerta, GTIN atribuído, referência do SKU, estimativa só interna, oito imagens úteis e publicação separada. Não iniciam tarefas recorrentes ou subagentes por padrão.

Fotos novas exigem a ferramenta image_gen e referência real. Os assets Mobi Box mostram estilo, não especificações de outros produtos. Referências reutilizadas precisam corresponder à versão/quantidade real.

Para reconstruir os ZIPs a partir da raiz:

```console
python -B scripts/empacotar_plugins_segsun.py
python -B scripts/validar_plugins_segsun.py
```

O validador usa PyYAML. `manifesto-pacotes.json` registra caminhos relativos e SHA256. O empacotador desta entrega é determinístico e não inclui caches. Uma reconstrução não publica nem atualiza plugins instalados em contas externas.
