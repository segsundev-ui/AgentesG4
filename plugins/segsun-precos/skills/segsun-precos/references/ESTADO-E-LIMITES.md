# Estado e limites da entrega — 16/11/2026

| Capacidade | Evidência/estado | Limite |
|---|---|---|
| Consulta/escrita Olist V3 | Código e operações assistidas com releitura | Autorização e cofre são locais; não enviados ao Git |
| Lista MELI por API | Módulo `olist_list_price.py` e testes | SKU sem produto pode ser recusado; não inventar suporte |
| Cadastro/kit/variações | Organizador, plano, execução e testes versionados | Vincular simples existentes exige estratégia suportada; não garantir toda conversão |
| Fotos com image_gen | Produção assistida e referências SegSun | Ferramenta/cota variam por sessão; CLI não comprova disponibilidade |
| Reuso de kit | Implementação de opção e procedimento, lotes assistidos | Exceção escolhida; validar atributos/quantidades por destino |
| Descrição rica/nove seções | Skill e padrão atualizados | Fonte técnica precisa confirmação; conector JoomPulse não presumido |
| Mercado via API | Busca e decisão no código sincronizado | API/catalogo podem retornar preço de variante ou condição diferente |
| Categoria de canal | Consulta API de categoria/atributos | Categoria interna não grava automaticamente relacionamento do integrador |
| Painéis locais | Duas aplicações versionadas | Não equivalem a executor hospedado e conectado |
| Plugins separados | Nove pacotes v1.0.1 e fontes em plugins/ | Importação é separada de autenticação; nenhum upload/publicação nesta revisão |

Os scripts de lotes específicos com IDs reais, históricos de execução, fotos de referência privadas e aprovações ficam no estado local. O repositório preserva procedimentos reutilizáveis, código e testes sem importar toda a base operacional. Não migrar credenciais para tentar tornar o checkout pronto para produção.
