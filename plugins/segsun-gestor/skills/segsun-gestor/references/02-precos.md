# Preços, ganho e listas MELI

## Valores distintos

- Custo: aquisição da unidade comercial vendida; não dividir custo de kit silenciosamente.
- Preço final: base de venda após a retirada do desconto que o gestor simulou; ganho é apurado com custos, taxas, despesas e frete pertinentes.
- Preço cheio da lista: `preço final / (1 - desconto/100)`, com desconto entre 0 e menos de 100%.

Exemplo: final R$ 310,00 e desconto 40% → cheio matemático R$ 516,6666…; lista R$ 516,66 com corte em centavos. O percentual que recompõe o preço cheio não é aumento de lucro. A afirmação antiga de subsídio foi esclarecida depois: não presumir crédito extra ou compensação do Mercado Livre. Condições reais de recebimento dependem da promoção e tarifas efetivas.

## Perfil comercial da entrega de 16/11/2026

Novos cálculos usam `commercial_default_pricing(channel)`: `adjustment_pct=0` e `promotion_discount_pct=40`, editável. Não usar −11% histórico como regra comercial nem trocar seu sinal para +40. Ganho sobre `calculated_price`; lista em `commercial_list_price`. O detalhe e exemplos estão em `docs/CALCULOS.md`, na raiz. A planilha revisada está em `planilhas/Precificacao-SegSun.xlsx`; a original foi incluída em references por autorização expressa e continua identificada como histórica.

## Calculadora e interface

Preservar motor original e planilha de referência. Usar perfil versionado do motor e seus testes de faixas, frete, arredondamento, Clássico/Premium, taxas e lucro. Não substituir as fórmulas pela conta de um exemplo comercial. Exibir preço calculado/final, preço cheio, desconto, ganho em reais, margem e equilíbrio, distinguindo simulação de preço aprovado.

300 g é um padrão autorizado de simulação, não prova de peso físico do produto. Permitir g/kg, embalagem e edição. Alterar cálculo preserva referências de mercado e data da última pesquisa; pesquisar novamente deve executar nova consulta, não só criar prompt.

## Somente lista de preço

Entrada: SKU, lista MELI CLASSICO ou MELI PREMIUM, valor exato de lista e confirmação. Essa modalidade não aplica novamente desconto a um valor já cheio.

Consultar SKU ativo/inativo e entrada atual na lista. Apresentar valor anterior e substituto antes de gravar. Produto inativo pode receber preço sem ser ativado. Ativação é escolha separada. Se produto existe, inclusão na lista não deve exigir recriar produto. Se o produto não existe e a API exigir ID de produto, informar essa limitação sem inventar cadastro ou fingir que a lista aceita linha órfã. Importação por planilha não prova que o endpoint de API permita o mesmo.

Identificar lista por nome/ID confirmado, escrever pela integração V3 quando aplicável, preservar exceções de outros SKUs, reler o valor salvo e registrar moeda, unidade e arredondamento. Não publicar anúncio.
