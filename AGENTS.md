# Instruções da entrega SegSun

Responda em português brasileiro. Leia `README.md`, `docs/CALCULOS.md` e `docs/procedimentos-segsun/ESTADO-E-LIMITES.md`. Instruções atuais do gestor prevalecem sobre exemplos históricos.

- Fonte atual do cálculo: `projects/estudo-de-mercado/engine/pricing_spreadsheet.py`. Novos estudos usam `commercial_default_pricing(channel)`: ajuste direto zero e `promotion_discount_pct=40`, editável.
- Preço final é a venda após o desconto, antes das taxas. Preço cheio = final/(1−desconto/100). Lucro é apurado sobre o final. Não somar 40% para compensar desconto de 40%; não presumir subsídio.
- `default_pricing` e `adjusted_price` preservam compatibilidade com estudos históricos. Não usar o ajuste legado como preço comercial automático. Perfil antigo exige revisão explícita antes de salvar como comercial.
- Preservar o original na pasta de origem e `engine/motor_original.py` na entrega. O XLSX original foi incluído com autorização explícita; veja `references/PROVENIENCIA.md`. A planilha nova em `planilhas/` é uma implementação documentada do cálculo comercial, não uma alteração do original.
- Informações reais de custo, peso, perfil e histórico pertencem ao gestor. Testes usam temporários. Não importar dados de produção ou credenciais para o Git.
- Pesquisa de produto exclusivamente pelas APIs autorizadas ML/Olist; informar limitações sem contornar por scraping. Conferir equivalência, vendedor, condição, variante, quantidade e data. Catálogo não comprova oferta válida nem demanda.
- Nenhum agente recorrente ou subagente deve começar por padrão. Usar os três especialistas apenas quando solicitado no fluxo assistido.
- Estratégia e execução são aprovações distintas. Plano exato com revisão, autorização aplicável, snapshot, escrita suportada e releitura Olist. Resultado incerto exige conciliação antes de repetir.
- Código vinculado ao SKU com origem registrada, nome, custo, peso e dimensões confirmados antes de executar cadastro. Kits exigem composição; variações exigem SKU/tipo dos filhos. Estimativas só internas. Para código ausente, seguir a instrução atual de numeração sintética interna por script, com origem não verificada, em `docs/PADROES-DE-TRABALHO.md`. Não apresentar como atribuição oficial nem publicar automaticamente.
- Preço comercial nas listas exatas MELI CLASSICO/MELI PREMIUM. Valor já cheio não recebe recomposição novamente. Publicação de anúncio é separada.
- Ferramentas e credenciais são próprias de cada instalação; não reutilizar G4 ou cofres de outro PC. O código não é prova de conexão ativa.
